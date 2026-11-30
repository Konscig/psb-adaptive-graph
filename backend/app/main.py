"""FastAPI application entry point."""

from fastapi import FastAPI

from app import __version__


def create_app() -> FastAPI:
    """Create the ASGI application."""
    return FastAPI(
        title="PSB DMS Coverage MVP",
        version=__version__,
        description="Локальный MVP для анализа покрытия ДМС на синтетических данных.",
    )


app = create_app()
