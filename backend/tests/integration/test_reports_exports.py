from datetime import date
from hashlib import sha256
from uuid import UUID

from sqlalchemy import select

from app.persistence.models import AnalysisRun, DataSnapshot, ReportArtifact
from app.services.synthetic_seed import generate_seed_package, load_seed_package
from app.services.coverage_service import select_coverage_clients


def load_snapshot(db_session):
    load_seed_package(db_session, generate_seed_package(seed=20261130))
    return db_session.scalar(select(DataSnapshot).where(DataSnapshot.snapshot_date == date(2026, 11, 30)))


def local_headers():
    return {"host": "127.0.0.1", "origin": "http://127.0.0.1:8000"}


def test_report_preserves_selected_fields_snapshot_filter_and_prior_file(api_client, db_session, tmp_path, monkeypatch):
    from app.settings import settings
    from app.services import report_service

    monkeypatch.setattr(settings, "storage_dir", tmp_path)
    rendered_payload = {}
    def fake_render(payload, output_format):
        rendered_payload.update(payload)
        return b"%PDF-1.7\nsynthetic test report"
    monkeypatch.setattr(report_service, "render_report", fake_render)
    snapshot = load_snapshot(db_session)
    selection = select_coverage_clients(db_session, snapshot.snapshot_id, filters={})
    headers = {**local_headers(), "Content-Type": "application/json"}
    create = api_client.post(
        "/api/v1/reports",
        headers=headers,
        json={
            "source_kind": "coverage",
            "snapshot_id": str(snapshot.snapshot_id),
            "filters": {},
            "filters_hash": selection.filters_hash,
            "format": "pdf",
            "selected_fields": ["snapshot", "dms_counts", "distribution", "recommendation_matrix"],
        },
    )

    assert create.status_code == 201, create.text
    report = create.json()
    assert report["format"] == "pdf"
    assert report["synthetic_label"] == "SYNTHETIC DATA"
    assert report["selected_fields"] == ["snapshot", "dms_counts", "distribution", "recommendation_matrix"]
    matrix = rendered_payload["field_values"]["recommendation_matrix"]
    assert [family["code"] for family in matrix["families"]] == ["dms"]
    assert matrix["parameters"]
    assert all(row["signals"] for row in matrix["parameters"])
    assert report["filters_hash"] == selection.filters_hash
    assert report["snapshot_versions"][0]["snapshot_id"] == str(snapshot.snapshot_id)
    assert len(report["content_sha256"]) == 64
    assert db_session.get(ReportArtifact, UUID(report["report_id"])).run_id == UUID(report["run_id"])

    history = api_client.get("/api/v1/reports", headers=local_headers())
    detail = api_client.get(f"/api/v1/reports/{report['report_id']}", headers=local_headers())
    download = api_client.get(f"/api/v1/reports/{report['report_id']}/file", headers=local_headers())
    assert history.status_code == 200 and history.json()["total"] == 1
    assert detail.status_code == 200 and detail.json()["selected_fields"] == report["selected_fields"]
    assert download.status_code == 200 and download.content.startswith(b"%PDF-")
    assert sha256(download.content).hexdigest() == report["content_sha256"]


def test_report_rejects_filter_mismatch_and_public_organization_identifiers(api_client, db_session, tmp_path, monkeypatch):
    from app.settings import settings

    monkeypatch.setattr(settings, "storage_dir", tmp_path)
    snapshot = load_snapshot(db_session)
    headers = {**local_headers(), "Content-Type": "application/json"}
    body = {
        "source_kind": "coverage",
        "snapshot_id": str(snapshot.snapshot_id),
        "filters": {},
        "filters_hash": "0" * 64,
        "format": "pptx",
        "selected_fields": ["snapshot"],
    }

    mismatch = api_client.post("/api/v1/reports", headers=headers, json=body)
    public = api_client.post("/api/v1/reports", headers=headers, json={**body, "public_organization_id": "org-public"})
    assert mismatch.status_code == 409
    assert mismatch.json()["error"]["code"] == "FILTERS_MISMATCH"
    assert public.status_code == 422


def test_bundle_report_requires_matching_saved_run_and_exports_synthetic_graph(api_client, db_session, tmp_path, monkeypatch):
    from app.settings import settings

    monkeypatch.setattr(settings, "storage_dir", tmp_path)
    snapshot = load_snapshot(db_session)
    headers = {**local_headers(), "Content-Type": "application/json"}
    bundle = api_client.post(
        "/api/v1/bundle-analyses",
        headers=headers,
        json={"snapshot_id": str(snapshot.snapshot_id), "filters": {}, "low_n": 5},
    ).json()
    report = api_client.post(
        "/api/v1/reports",
        headers=headers,
        json={
            "source_kind": "bundle",
            "run_id": bundle["run_id"],
            "snapshot_id": str(snapshot.snapshot_id),
            "filters_hash": bundle["filters_hash"],
            "format": "pptx",
            "selected_fields": ["bundle_summary", "denominators", "unknown_counts", "low_n"],
        },
    )
    assert report.status_code == 201, report.text
    pptx = api_client.get(f"/api/v1/reports/{report.json()['report_id']}/file", headers=local_headers())
    assert pptx.status_code == 200 and pptx.content.startswith(b"PK\x03\x04")

    export = api_client.post(
        "/api/v1/exports",
        headers=headers,
        json={
            "snapshot_id": str(snapshot.snapshot_id),
            "filters": {},
            "filters_hash": bundle["filters_hash"],
            "group_by": "region",
            "format": "svg",
            "selected_fields": ["group", "present", "absent", "disconnected", "unknown", "total"],
        },
    )
    assert export.status_code == 200
    assert export.headers["content-type"].startswith("image/svg+xml")
    assert b"SYNTHETIC DATA" in export.content

    mismatch = api_client.post("/api/v1/exports", headers=headers, json={
        "snapshot_id": str(snapshot.snapshot_id),
        "filters": {},
        "filters_hash": "f" * 64,
        "group_by": "region",
        "format": "svg",
        "selected_fields": ["group"],
    })
    png = api_client.post("/api/v1/exports", headers=headers, json={
        "snapshot_id": str(snapshot.snapshot_id), "filters": {}, "filters_hash": bundle["filters_hash"],
        "group_by": "region", "format": "png", "selected_fields": ["group", "present", "unknown"],
    })
    pptx = api_client.post("/api/v1/exports", headers=headers, json={
        "snapshot_id": str(snapshot.snapshot_id), "filters": {}, "filters_hash": bundle["filters_hash"],
        "group_by": "region", "format": "pptx", "selected_fields": ["group", "client_name", "present"],
    })
    public_export = api_client.post("/api/v1/exports", headers=headers, json={
        "snapshot_id": str(snapshot.snapshot_id), "filters": {}, "filters_hash": bundle["filters_hash"],
        "group_by": "region", "format": "svg", "selected_fields": ["group"],
        "public_organization_id": "public-id",
    })
    assert mismatch.status_code == 409
    assert png.status_code == 200 and png.content.startswith(b"\x89PNG\r\n\x1a\n")
    assert pptx.status_code == 200 and pptx.content.startswith(b"PK\x03\x04")
    assert public_export.status_code == 422
    assert len(list(db_session.scalars(select(ReportArtifact)))) == 1
