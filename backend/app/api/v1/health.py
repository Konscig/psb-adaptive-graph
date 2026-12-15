"""Readiness endpoint."""

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.persistence.database import SessionLocal

router = APIRouter()


@router.get("/health", tags=["health"])
def health() -> JSONResponse:
    try:
        with SessionLocal() as session:
            session.execute(text("SELECT 1"))
    except Exception:
        return JSONResponse(
            status_code=503,
            content={"error": {"code": "DATABASE_UNAVAILABLE", "message": "Database is not ready", "details": []}},
        )
    return JSONResponse(content={"status": "ready"})
