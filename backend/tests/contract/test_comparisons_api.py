from datetime import date
from uuid import UUID

from sqlalchemy import select

from app.domain.filters import filters_fingerprint
from app.persistence.models import AnalysisRun, ComparisonResult, DataSnapshot, SystemEvent
from app.services.synthetic_seed import generate_seed_package, load_seed_package


def _snapshots(session):
    load_seed_package(session, generate_seed_package(seed=20261130))
    return list(session.scalars(select(DataSnapshot).order_by(DataSnapshot.snapshot_date)))


def _headers():
    return {"host": "127.0.0.1", "origin": "http://127.0.0.1:8000", "Content-Type": "application/json"}


def test_comparison_create_and_detail_preserve_snapshot_versions_filters_and_events(api_client, db_session):
    left, right = _snapshots(db_session)
    filters = {"regional_centers": ["Сибирский"], "match_unknown_attributes": True}

    response = api_client.post(
        "/api/v1/comparisons",
        headers=_headers(),
        json={
            "left_snapshot_id": str(left.snapshot_id),
            "right_snapshot_id": str(right.snapshot_id),
            "filters": filters,
            "demo_role": "analysis",
        },
    )

    assert response.status_code == 201
    body = response.json()
    assert body["run_status"] == "succeeded"
    assert body["left_snapshot_id"] == str(left.snapshot_id)
    assert body["right_snapshot_id"] == str(right.snapshot_id)
    assert body["input_snapshot_versions"] == [
        {"snapshot_id": str(left.snapshot_id), "snapshot_date": "2026-06-30", "version": 1},
        {"snapshot_id": str(right.snapshot_id), "snapshot_date": "2026-11-30", "version": 1},
    ]
    assert body["applied_filters"] == {
        "regional_centers": ["Сибирский"],
        "match_unknown_attributes": True,
    }
    assert body["filters_hash"] == filters_fingerprint(body["applied_filters"])
    assert body["changes"]["dms_state"]["changed_count"] > 0

    detail = api_client.get(f"/api/v1/comparisons/{body['run_id']}", headers=_headers())
    assert detail.status_code == 200
    assert detail.json() == body

    run_id = UUID(body["run_id"])
    run = db_session.get(AnalysisRun, run_id)
    saved = db_session.get(ComparisonResult, run_id)
    events = list(db_session.scalars(
        select(SystemEvent)
        .where(SystemEvent.event_type == "comparison.create")
        .order_by(SystemEvent.occurred_at, SystemEvent.event_id)
    ))
    assert run is not None and run.run_kind == "comparison" and run.status == "succeeded"
    assert run.input_snapshot_ids == [str(left.snapshot_id), str(right.snapshot_id)]
    assert run.input_versions == body["input_snapshot_versions"]
    assert run.filters_json == body["applied_filters"]
    assert run.filters_hash == body["filters_hash"]
    assert saved is not None and saved.result_json == body["changes"]
    assert [event.phase for event in events] == ["started", "succeeded"]
    assert all(str(event.analysis_run_id) == body["run_id"] for event in events)
    assert events[0].operation_id == events[1].operation_id
    assert events[1].previous_event_id == events[0].event_id
    assert all(event.snapshot_versions == body["input_snapshot_versions"] for event in events)
    assert all(event.parameters_json == {
        "filters_hash": body["filters_hash"],
        "data_mode": "synthetic",
        "resource_id": body["run_id"],
    } for event in events)


def test_comparison_rejects_missing_snapshot_and_malformed_filters(api_client, db_session):
    left, right = _snapshots(db_session)
    missing = api_client.post(
        "/api/v1/comparisons",
        headers=_headers(),
        json={"left_snapshot_id": str(left.snapshot_id), "right_snapshot_id": "f20950f9-0560-4de7-b437-1edc6f8f0014", "filters": {}},
    )
    malformed = api_client.post(
        "/api/v1/comparisons",
        headers=_headers(),
        json={
            "left_snapshot_id": str(left.snapshot_id),
            "right_snapshot_id": str(right.snapshot_id),
            "filters": {"unreviewed_filter": True},
        },
    )

    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "SNAPSHOT_NOT_FOUND"
    assert malformed.status_code == 422
