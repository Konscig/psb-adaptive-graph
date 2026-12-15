"""FastAPI route class that rejects undeclared JSON and query parameters."""

import json
from typing import Any

from fastapi import Request
from fastapi.routing import APIRoute
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.schemas.errors import validation_error_details


def _query_names(dependant: Any) -> set[str]:
    names = {field.alias for field in dependant.query_params}
    for dependency in dependant.dependencies:
        names.update(_query_names(dependency))
    return names


def _body_names(route: APIRoute) -> set[str] | None:
    fields = route.dependant.body_params
    if not fields:
        return set()
    if len(fields) > 1 or any(field.field_info.embed for field in fields):
        return {field.alias for field in fields}
    field = fields[0]
    model = field.type_
    if isinstance(model, type) and issubclass(model, BaseModel):
        return {item.alias or name for name, item in model.model_fields.items()}
    return None


class StrictAPIRoute(APIRoute):
    """Enforce the API contract before FastAPI performs typed validation."""

    def get_route_handler(self):
        original_handler = super().get_route_handler()
        allowed_query = _query_names(self.dependant)
        allowed_body = _body_names(self)

        async def strict_handler(request: Request):
            unexpected_query = sorted(set(request.query_params.keys()) - allowed_query)
            if unexpected_query:
                return _unknown_fields_response(
                    [{"loc": ("query", name), "msg": "Unknown query parameter"} for name in unexpected_query]
                )

            if allowed_body is not None and request.method not in {"GET", "HEAD"}:
                media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                if media_type == "application/json" or media_type.endswith("+json"):
                    raw_body = await request.body()
                    if raw_body:
                        try:
                            payload = json.loads(raw_body)
                        except (json.JSONDecodeError, UnicodeDecodeError):
                            payload = None
                        if isinstance(payload, dict):
                            unexpected_body = sorted(set(payload) - allowed_body)
                            if unexpected_body:
                                return _unknown_fields_response(
                                    [{"loc": ("body", name), "msg": "Unknown field"} for name in unexpected_body]
                                )
            return await original_handler(request)

        return strict_handler


def _unknown_fields_response(errors: list[dict[str, object]]) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={
            "error": {
                "code": "VALIDATION_ERROR",
                "message": "Request validation failed",
                "details": validation_error_details(errors),
            }
        },
    )
