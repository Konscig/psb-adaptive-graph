from datetime import date

from sqlalchemy import select

from app.persistence.models import AnalysisRun, BundleAnalysis, DataSnapshot
from app.services.synthetic_seed import generate_seed_package, load_seed_package


def load_snapshot(db_session):
    load_seed_package(db_session, generate_seed_package(seed=20261130))
    return db_session.scalar(select(DataSnapshot).where(DataSnapshot.snapshot_date == date(2026, 11, 30)))


def local_headers():
    return {"host": "127.0.0.1", "origin": "http://127.0.0.1:8000"}


def test_bundle_create_detail_and_history_save_low_n_without_client_recommendations(api_client, db_session):
    snapshot = load_snapshot(db_session)
    headers = {**local_headers(), "Content-Type": "application/json"}
    responses = [
        api_client.post("/api/v1/bundle-analyses", headers=headers, json={"snapshot_id": str(snapshot.snapshot_id), "filters": {}, "low_n": 7}),
        api_client.post("/api/v1/bundle-analyses", headers=headers, json={"snapshot_id": str(snapshot.snapshot_id), "filters": {}, "low_n": 6}),
    ]

    assert [response.status_code for response in responses] == [201, 201]
    first, second = [response.json() for response in responses]
    assert first["low_n"] == 7 and first["is_suppressed"] is True
    assert second["low_n"] == 6 and second["is_suppressed"] is False
    assert "client_id" not in str(second).lower()
    assert "recommend" not in str(second).lower()

    detail = api_client.get(f"/api/v1/bundle-analyses/{second['run_id']}", headers=local_headers())
    history = api_client.get(f"/api/v1/bundle-analyses?snapshot_id={snapshot.snapshot_id}", headers=local_headers())
    assert detail.status_code == 200
    assert detail.json()["low_n"] == 6
    assert history.status_code == 200
    assert history.json()["total"] == 2
    assert {item["low_n"] for item in history.json()["items"]} == {6, 7}
    assert len(list(db_session.scalars(select(AnalysisRun).where(AnalysisRun.run_kind == "bundle")))) == 2
    assert len(list(db_session.scalars(select(BundleAnalysis)))) == 2


def test_bundle_api_rejects_missing_or_nonpositive_low_n(api_client, db_session):
    snapshot = load_snapshot(db_session)
    headers = {**local_headers(), "Content-Type": "application/json"}

    missing = api_client.post("/api/v1/bundle-analyses", headers=headers, json={"snapshot_id": str(snapshot.snapshot_id), "filters": {}})
    zero = api_client.post("/api/v1/bundle-analyses", headers=headers, json={"snapshot_id": str(snapshot.snapshot_id), "filters": {}, "low_n": 0})

    assert missing.status_code == 422
    assert zero.status_code == 422
