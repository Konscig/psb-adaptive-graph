"""FastAPI application entry point and local-demo security boundary."""

import asyncio
import logging
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import __version__
from app.api.v1.router import router as api_v1_router
from app.api.strict_route import StrictAPIRoute
from app.schemas.errors import validation_error_details
from app.settings import settings
from app.persistence.database import SessionLocal
from app.services.import_preview_service import purge_expired_previews
from app.services.product_catalog import ensure_product_catalog

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_logger = logging.getLogger(__name__)


SessionFactory = Callable[[], Session]


def _purge_expired_previews_once(session_factory: SessionFactory = SessionLocal) -> None:
    try:
        with session_factory() as session:
            removed = purge_expired_previews(session)
            if removed:
                session.commit()
    except Exception:
        _logger.exception("Expired import preview cleanup failed")


def _ensure_product_catalog_once(session_factory: SessionFactory = SessionLocal) -> None:
    with session_factory() as session:
        ensure_product_catalog(session)
        session.commit()


def create_app(
    *,
    session_factory: SessionFactory = SessionLocal,
    run_startup_tasks: bool = True,
) -> FastAPI:
    """Create the ASGI application."""
    @asynccontextmanager
    async def lifespan(application: FastAPI):
        cleanup_task = None
        if run_startup_tasks:
            await asyncio.to_thread(_ensure_product_catalog_once, session_factory)

            async def cleanup_loop() -> None:
                while True:
                    await asyncio.sleep(30)
                    await asyncio.to_thread(_purge_expired_previews_once, session_factory)

            cleanup_task = asyncio.create_task(cleanup_loop())
        try:
            yield
        finally:
            if cleanup_task is not None:
                cleanup_task.cancel()
                try:
                    await cleanup_task
                except asyncio.CancelledError:
                    pass

    application = FastAPI(
        title="PSB DMS Coverage MVP",
        version=__version__,
        description="Локальный MVP для анализа покрытия ДМС на синтетических данных.",
        lifespan=lifespan,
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
        if isinstance(exc.detail, dict) and isinstance(exc.detail.get("code"), str):
            code = exc.detail["code"]
            message = str(exc.detail.get("message", "Request could not be completed"))
            details = exc.detail.get("details", [])
        else:
            code = "NOT_FOUND" if exc.status_code == 404 else "HTTP_ERROR"
            message = str(exc.detail) if isinstance(exc.detail, str) else "Request could not be completed"
            details = []
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": code, "message": message, "details": details}},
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
            if asset_path == "api/v1" or asset_path.startswith("api/v1/"):
                return JSONResponse(
                    status_code=404,
                    content={"error": {"code": "NOT_FOUND", "message": "API route was not found", "details": []}},
                )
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
