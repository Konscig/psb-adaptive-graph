"""FastAPI application entry point and local-demo security boundary."""

from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import __version__
from app.api.v1.router import router as api_v1_router
from app.api.strict_route import StrictAPIRoute
from app.schemas.errors import validation_error_details
from app.settings import settings

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def create_app() -> FastAPI:
    """Create the ASGI application."""
    application = FastAPI(
        title="PSB DMS Coverage MVP",
        version=__version__,
        description="Локальный MVP для анализа покрытия ДМС на синтетических данных.",
    )
    application.router.route_class = StrictAPIRoute

    @application.middleware("http")
    async def local_demo_boundary(request: Request, call_next):
        host_header = request.headers.get("host", "")
        try:
            host = urlsplit(f"//{host_header}").hostname
            host_port = urlsplit(f"//{host_header}").port
        except ValueError:
            host = None
            host_port = None
        if host not in _LOOPBACK_HOSTS:
            return JSONResponse(
                status_code=403,
                content={"error": {"code": "LOOPBACK_ONLY", "message": "The demo is available on loopback only", "details": []}},
            )
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = request.headers.get("origin")
            expected = urlsplit(settings.allowed_origin)
            try:
                parsed_origin = urlsplit(origin or "")
                origin_port = parsed_origin.port
            except ValueError:
                parsed_origin = urlsplit("")
                origin_port = None
            same_origin = (
                origin is not None
                and parsed_origin.scheme == expected.scheme
                and parsed_origin.hostname == host
                and parsed_origin.hostname in _LOOPBACK_HOSTS
                and parsed_origin.netloc == expected.netloc
                and (host_port is None or host_port == origin_port)
            )
            if not same_origin:
                return JSONResponse(
                    status_code=403,
                    content={"error": {"code": "ORIGIN_REJECTED", "message": "Mutation requests must use the local application origin", "details": []}},
                )
        return await call_next(request)

    @application.exception_handler(RequestValidationError)
    async def request_validation_handler(request: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "VALIDATION_ERROR",
                    "message": "Request validation failed",
                    "details": validation_error_details(exc.errors()),
                }
            },
        )

    @application.exception_handler(StarletteHTTPException)
    async def http_error_handler(request: Request, exc: StarletteHTTPException):
        code = "NOT_FOUND" if exc.status_code == 404 else "HTTP_ERROR"
        message = str(exc.detail) if isinstance(exc.detail, str) else "Request could not be completed"
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": code, "message": message, "details": []}},
            headers=exc.headers,
        )

    application.include_router(api_v1_router)
    frontend_dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    if frontend_dist.is_dir():
        @application.get("/", include_in_schema=False)
        def frontend_index():
            return FileResponse(frontend_dist / "index.html")

        @application.get("/{asset_path:path}", include_in_schema=False)
        def frontend_asset(asset_path: str):
            candidate = (frontend_dist / asset_path).resolve()
            if not candidate.is_relative_to(frontend_dist.resolve()) or not candidate.is_file():
                candidate = frontend_dist / "index.html"
            return FileResponse(candidate)
    else:
        @application.get("/", include_in_schema=False)
        def root() -> dict[str, str]:
            return {"name": settings.app_name, "status": "ready"}

    return application


app = create_app()
