from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.domain.data_mode import is_valid_synthetic_inn
from app.main import create_app
from app.persistence.database import get_session
from app.persistence.models import Base


@pytest.fixture
def db_session() -> Iterator[Session]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def register_sql_functions(dbapi_connection, _connection_record):
        dbapi_connection.create_function("is_valid_synthetic_inn", 1, is_valid_synthetic_inn)
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with session_factory() as session:
        yield session
    engine.dispose()


@pytest.fixture
def api_client(db_session: Session) -> Iterator[TestClient]:
    session_factory = sessionmaker(
        bind=db_session.get_bind(),
        autoflush=False,
        expire_on_commit=False,
    )
    application = create_app(session_factory=session_factory)

    def override_session():
        yield db_session

    application.dependency_overrides[get_session] = override_session
    with TestClient(application) as client:
        yield client
