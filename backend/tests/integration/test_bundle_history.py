from datetime import date

from sqlalchemy import select

from app.persistence.models import DataSnapshot, SystemEvent
from app.services.synthetic_seed import generate_seed_package, load_seed_package


def test_bundle_run_records_linked_started_and_terminal_events(api_client, db_session):
    load_seed_package(db_session, generate_seed_package(seed=20261130))
    snapshot = db_session.scalar(select(DataSnapshot).where(DataSnapshot.snapshot_date == date(2026, 11, 30)))
    headers = {"host": "127.0.0.1", "origin": "http://127.0.0.1:8000", "Content-Type": "application/json"}

    response = api_client.post(
        "/api/v1/bundle-analyses",
        headers=headers,
        json={"snapshot_id": str(snapshot.snapshot_id), "filters": {}, "low_n": 5},
    )

    assert response.status_code == 201
    run_id = response.json()["run_id"]
    events = list(db_session.scalars(select(SystemEvent).where(SystemEvent.event_type == "bundle.create").order_by(SystemEvent.occurred_at)))
    assert [event.phase for event in events] == ["started", "succeeded"]
    assert all(str(event.analysis_run_id) == run_id for event in events)
    assert events[0].event_id == events[1].previous_event_id
    assert all(event.parameters_json["low_n"] == 5 for event in events)
    assert all(event.parameters_json["data_mode"] == "synthetic" for event in events)
