from datetime import UTC
from uuid import uuid4

from app.services.event_service import record_event


class CollectingSession:
    def __init__(self) -> None:
        self.added: list[object] = []

    def add(self, value: object) -> None:
        self.added.append(value)


def test_started_and_terminal_events_share_operation_and_link_metadata() -> None:
    session = CollectingSession()
    operation_id = uuid4()
    snapshot_id = uuid4()

    started = record_event(
        session,
        operation_id=operation_id,
        event_type="coverage.run",
        phase="started",
        demo_role="analysis",
        snapshot_ids=[snapshot_id],
        parameters={"filters_hash": "f" * 64},
    )
    terminal = record_event(
        session,
        operation_id=operation_id,
        event_type="coverage.run",
        phase="succeeded",
        demo_role="analysis",
        snapshot_ids=[snapshot_id],
        previous_event_id=started.event_id,
        duration_ms=17,
        outcome_code="OK",
        parameters={"filters_hash": "f" * 64},
    )

    assert started.operation_id == terminal.operation_id == operation_id
    assert terminal.previous_event_id == started.event_id
    assert started.occurred_at.tzinfo is UTC
    assert terminal.occurred_at.tzinfo is UTC
    assert terminal.duration_ms == 17
    assert session.added == [started, terminal]


def test_event_service_keeps_only_allowlisted_reproducibility_metadata() -> None:
    session = CollectingSession()
    snapshot_id = uuid4()

    event = record_event(
        session,
        event_type="imports.preview",
        phase="failed",
        snapshot_versions=[
            {
                "snapshot_id": str(snapshot_id),
                "version": 2,
                "snapshot_date": "2026-11-30",
                "customer_note": "private note",
            }
        ],
        parameters={
            "filters_hash": "a" * 64,
            "low_n": 5,
            "format": "csv",
            "file_name": "clients.xlsx",
            "note": "confidential note",
            "fact": "private fact",
            "exact_excerpt": "private excerpt",
            "token": "credential",
            "secret": "secret-value",
        },
    )

    assert event.parameters_json == {
        "filters_hash": "a" * 64,
        "low_n": 5,
        "format": "csv",
    }
    assert event.snapshot_versions == [
        {"snapshot_id": str(snapshot_id), "version": 2, "snapshot_date": "2026-11-30"}
    ]
    assert "customer_note" not in event.snapshot_versions[0]
    serialized = str(event.parameters_json)
    for private_value in (
        "clients.xlsx",
        "confidential note",
        "private fact",
        "private excerpt",
        "credential",
        "secret-value",
    ):
        assert private_value not in serialized
