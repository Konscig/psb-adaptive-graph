from sqlalchemy import select

from app.persistence.models import DataSnapshot


HEADERS = {"host": "127.0.0.1", "origin": "http://127.0.0.1:8000"}


def _upload(client, csv_text: str, filename: str = "portfolio.csv"):
    return client.post(
        "/api/v1/imports/preview",
        headers=HEADERS,
        files={"file": (filename, csv_text, "text/csv")},
    )


def test_delta_preview_and_confirm_create_new_version_with_changes_and_new_clients(api_client, db_session):
    base_csv = (
        "Client ID,INN,Name,DMS,NS,Region,Employee Count,Note,Snapshot date\n"
        'DEMO-001,DEMO-0000000000,"ООО Первый",present,absent,Северный,100,"Исходная заметка",2026-12-01\n'
        'DEMO-002,DEMO-0000000018,"ООО Второй",absent,present,Южный,200,"Без изменений",2026-12-01\n'
    )
    base_preview = _upload(api_client, base_csv).json()
    base = api_client.post(
        "/api/v1/snapshots",
        headers={**HEADERS, "Idempotency-Key": "delta-base"},
        json={
            "preview_id": base_preview["preview_id"],
            "column_mapping": base_preview["proposed_mapping"],
            "snapshot_date": "2026-12-01",
            "accepted_warnings": base_preview["warnings"],
            "demo_role": "administrator",
        },
    ).json()
    assert base["version"] == 1

    updated_csv = (
        "Client ID,INN,Name,DMS,NS,Region,Employee Count,Note,Snapshot date\n"
        'DEMO-001,DEMO-0000000000,"ООО Первый",absent,absent,Северный,120,"Готовы рассмотреть ДМС",2026-12-01\n'
        'DEMO-002,DEMO-0000000018,"ООО Второй",absent,present,Южный,200,"Без изменений",2026-12-01\n'
        'DEMO-003,DEMO-0000000025,"ООО Новый",present,absent,Северный,50,"Новый клиент",2026-12-01\n'
    )
    preview = _upload(api_client, updated_csv, "portfolio_updated.csv").json()
    assert preview["can_confirm"] is True
    delta_preview = api_client.post(
        f"/api/v1/snapshots/{base['snapshot_id']}/delta-preview",
        headers=HEADERS,
        json={"preview_id": preview["preview_id"]},
    )
    assert delta_preview.status_code == 200, delta_preview.text
    delta = delta_preview.json()
    assert delta["can_confirm"] is True
    assert delta["changes_count"] >= 3
    assert delta["unchanged_count"] == 1
    assert [item["source_client_id"] for item in delta["new_clients"]] == ["DEMO-003"]
    changed_client = next(item for item in delta["changed_clients"] if item["source_client_id"] == "DEMO-001")
    changed_fields = {change["field"] for change in changed_client["changes"]}
    assert {"dms_state", "employee_count", "note"} <= changed_fields
    state_change = next(change for change in changed_client["changes"] if change["field"] == "dms_state")
    assert state_change["old_value"] == "present" and state_change["new_value"] == "absent"

    confirm_payload = {
        "preview_id": preview["preview_id"],
        "expected_source_version": 1,
        "column_mapping": preview["proposed_mapping"],
        "snapshot_date": "2026-12-01",
        "accepted_warnings": preview["warnings"],
        "demo_role": "administrator",
    }
    headers = {**HEADERS, "Idempotency-Key": "delta-confirm-1"}
    created = api_client.post(f"/api/v1/snapshots/{base['snapshot_id']}/delta", headers=headers, json=confirm_payload)
    repeated = api_client.post(f"/api/v1/snapshots/{base['snapshot_id']}/delta", headers=headers, json=confirm_payload)
    assert created.status_code == repeated.status_code == 201, created.text
    child = repeated.json()
    assert created.json()["snapshot_id"] == child["snapshot_id"]
    assert child["version"] == 2
    assert child["parent_snapshot_id"] == base["snapshot_id"]
    assert child["parent_version"] == 1
    assert any(entity["source_client_id"] == "DEMO-003" for entity in child["changed_entities"])
    assert len(list(db_session.scalars(select(DataSnapshot)))) == 2

    detail = api_client.get(f"/api/v1/snapshots/{child['snapshot_id']}", headers=HEADERS).json()
    assert detail["profile_count"] == 3
    graph = api_client.get(
        f"/api/v1/coverage/graph?snapshot_id={child['snapshot_id']}&level=clients&group_by=regional_center"
        "&product_code=NBS-DMS&product_code=NBS-NS",
        headers=HEADERS,
    ).json()
    nodes = {node["source_client_id"]: node for node in graph["nodes"] if node["type"] == "client"}
    assert nodes["DEMO-001"]["product_states"][0]["state"] == "absent"
    assert nodes["DEMO-003"]["product_states"][0]["state"] == "present"
    # The original version remains immutable.
    base_detail = api_client.get(f"/api/v1/snapshots/{base['snapshot_id']}", headers=HEADERS).json()
    assert base_detail["profile_count"] == 2


def test_delta_rejects_file_without_changes_and_stale_version(api_client):
    csv_text = (
        "Client ID,INN,Name,DMS,Snapshot date\n"
        "DEMO-001,DEMO-0000000000,First,absent,2026-12-01\n"
    )
    preview = _upload(api_client, csv_text).json()
    base = api_client.post(
        "/api/v1/snapshots",
        headers={**HEADERS, "Idempotency-Key": "same-base"},
        json={
            "preview_id": preview["preview_id"],
            "column_mapping": preview["proposed_mapping"],
            "snapshot_date": "2026-12-01",
            "accepted_warnings": preview["warnings"],
            "demo_role": "administrator",
        },
    ).json()
    same_preview = _upload(api_client, csv_text).json()
    delta_preview = api_client.post(
        f"/api/v1/snapshots/{base['snapshot_id']}/delta-preview",
        headers=HEADERS,
        json={"preview_id": same_preview["preview_id"]},
    ).json()
    assert delta_preview["changes_count"] == 0 and delta_preview["new_clients"] == []
    assert delta_preview["can_confirm"] is False
    response = api_client.post(
        f"/api/v1/snapshots/{base['snapshot_id']}/delta",
        headers={**HEADERS, "Idempotency-Key": "same-confirm"},
        json={
            "preview_id": same_preview["preview_id"],
            "expected_source_version": 1,
            "column_mapping": same_preview["proposed_mapping"],
            "snapshot_date": "2026-12-01",
            "accepted_warnings": same_preview["warnings"],
            "demo_role": "administrator",
        },
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "DELTA_EMPTY"
