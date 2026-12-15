"""Stable API error envelope."""

from typing import Any

from pydantic import BaseModel, ConfigDict


class ErrorDetail(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str | None = None
    reason: str


class ErrorBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    message: str
    details: list[ErrorDetail]


class ErrorEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    error: ErrorBody


def validation_error_details(errors: list[dict[str, Any]]) -> list[dict[str, str | None]]:
    """Return validation locations and reasons without echoing rejected input."""
    details: list[dict[str, str | None]] = []
    for error in errors:
        location = ".".join(str(part) for part in error.get("loc", ()) if part != "body")
        details.append(
            {
                "field": location or None,
                "reason": str(error.get("msg", "Invalid value")),
            }
        )
    return details
