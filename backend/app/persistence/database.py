"""SQLAlchemy engine and request-scoped session helpers."""

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.settings import settings


def make_engine(database_url: str | None = None) -> Engine:
    """Create the application engine; tests may provide an isolated URL."""
    url = database_url or settings.database_url
    return create_engine(url, pool_pre_ping=True)


engine = make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_session() -> Iterator[Session]:
    """Yield a session and always close it after the request."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
