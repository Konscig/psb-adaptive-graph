from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.domain.data_mode import is_valid_synthetic_inn
from app.main import create_app
from app.persistence.models import Base
from app.services.event_service import record_event


def test_event_journal_filters_details_and_persists_across_database_reopen(tmp_path: Path):
    database = tmp_path / "journal.db"

    def open_engine():
        engine = create_engine(f"sqlite+pysqlite:///{database}")

        @event.listens_for(engine, "connect")
        def register_functions(connection, _record):
            connection.create_function("is_valid_synthetic_inn", 1, is_valid_synthetic_inn)

        Base.metadata.create_all(engine)
        return engine

    engine = open_engine()
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    operation_id = uuid4()
    snapshot_id = uuid4()
    secret_note = "NEVER_COPY_THIS_NOTE"
    with factory() as session:
        started = record_event(
            session,
            event_type="imports.preview",
            phase="started",
            operation_id=operation_id,
            demo_role="administrator",
            parameters={"format": "csv", "note": secret_note, "filename": "private.csv"},
        )
        record_event(
            session,
            event_type="imports.preview",
            phase="succeeded",
            operation_id=operation_id,
            previous_event_id=started.event_id,
            demo_role="administrator",
            outcome_code="PREVIEW_CREATED",
            parameters={"format": "csv", "note": secret_note},
        )
        record_event(
            session,
            event_type="cards.generate",
            phase="succeeded",
            demo_role="analysis",
            outcome_code="CARDS_CREATED",
            parameters={"data_mode": "synthetic"},
        )
        record_event(
            session,
            event_type="coverage.run",
            phase="succeeded",
            snapshot_ids=[snapshot_id],
            outcome_code="COVERAGE_READY",
            parameters={"snapshot_id": str(snapshot_id), "data_mode": "synthetic"},
        )
        session.commit()
    engine.dispose()

    reopened_engine = open_engine()
    reopened_factory = sessionmaker(bind=reopened_engine, expire_on_commit=False)
    application = create_app(session_factory=reopened_factory)

    def override_session():
        with reopened_factory() as session:
            yield session

    from app.persistence.database import get_session

    application.dependency_overrides[get_session] = override_session
    with TestClient(application) as client:
        headers = {"host": "127.0.0.1", "origin": "http://127.0.0.1:8000"}
        filtered = client.get(
            "/api/v1/events",
            params={"event_type": "imports.preview", "demo_role": "administrator", "page": 1, "limit": 1},
            headers=headers,
        )
        assert filtered.status_code == 200
        body = filtered.json()
        assert body["total"] == 2
        assert body["page"] == 1 and body["limit"] == 1
        event_id = body["items"][0]["event_id"]

        chronological = client.get(
            "/api/v1/events",
            params={"event_type": "imports.preview", "demo_role": "administrator", "limit": 20},
            headers=headers,
        ).json()["items"]
        assert [event["phase"] for event in chronological] == ["succeeded", "started"]
        assert chronological[0]["previous_event_id"] == chronological[1]["event_id"]

        detail = client.get(f"/api/v1/events/{event_id}", headers=headers)
        assert detail.status_code == 200
        assert detail.json()["event_type"] == "imports.preview"
        all_events = client.get("/api/v1/events?limit=20", headers=headers).json()
        serialized = str(all_events)
        assert "cards.generate" in serialized
        assert secret_note not in serialized
        assert "private.csv" not in serialized
        snapshot_events = client.get(
            "/api/v1/events",
            params={"snapshot_id": str(snapshot_id)},
            headers=headers,
        )
        assert snapshot_events.status_code == 200
        assert [event["event_type"] for event in snapshot_events.json()["items"]] == ["coverage.run"]

        interaction = client.post(
            "/api/v1/events/interactions",
            headers=headers,
            json={
                "event_type": "ui.filters_changed",
                "demo_role": "analysis",
                "snapshot_id": "00000000-0000-0000-0000-000000000001",
                "filters_hash": "a" * 64,
                "data_mode": "synthetic",
            },
        )
        assert interaction.status_code == 201
        assert interaction.json()["parameters"] == {"snapshot_id": "00000000-0000-0000-0000-000000000001", "filters_hash": "a" * 64, "data_mode": "synthetic"}
        rejected = client.post(
            "/api/v1/events/interactions",
            headers=headers,
            json={"event_type": "ui.role_changed", "demo_role": "analysis", "note": secret_note},
        )
        assert rejected.status_code == 422

    reopened_engine.dispose()
