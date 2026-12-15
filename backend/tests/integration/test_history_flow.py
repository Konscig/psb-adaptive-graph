from uuid import UUID

from sqlalchemy import select

from app.persistence.models import ClientSnapshotProfile, DataSnapshot


HEADERS = {"host": "127.0.0.1", "origin": "http://127.0.0.1:8000"}


def _upload_csv(client, csv_text: str):
    return client.post(
        "/api/v1/imports/preview",
        headers=HEADERS,
        files={"file": ("portfolio.csv", csv_text, "text/csv")},
    )


def _create_base_snapshot(client):
    csv_text = (
        "Client ID,INN,Name,DMS,NS,Region,Employee Count,Note,Snapshot date\n"
        'DEMO-001,DEMO-0000000000,"ООО Первый",present,absent,Северный,100,"Исходная заметка",2026-12-01\n'
        'DEMO-002,DEMO-0000000018,"ООО Второй",absent,present,Южный,200,"Без изменений",2026-12-01\n'
    )
    preview = _upload_csv(client, csv_text).json()
    response = client.post(
        "/api/v1/snapshots",
        headers={**HEADERS, "Idempotency-Key": "history-base"},
        json={
            "preview_id": preview["preview_id"],
            "column_mapping": preview["proposed_mapping"],
            "snapshot_date": "2026-12-01",
            "accepted_warnings": preview["warnings"],
            "demo_role": "administrator",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_history_tree_exposes_transaction_diff_loaded_changed_and_deleted(api_client):
    base = _create_base_snapshot(api_client)
    revision = api_client.post(
        f"/api/v1/snapshots/{base['snapshot_id']}/revisions",
        headers={**HEADERS, "Idempotency-Key": "history-rev-1"},
        json={
            "expected_source_version": 1,
            "changes": [
                {"source_client_id": "DEMO-001", "field": "region", "value": "Приволжский"},
                {"source_client_id": "DEMO-001", "field": "employee_count", "value": 125},
                {"source_client_id": "DEMO-001", "field": "note", "value": ""},
                {"source_client_id": "DEMO-001", "field": "dms_state", "value": "absent"},
            ],
            "demo_role": "administrator",
            "origin": "card_edit",
        },
    )
    assert revision.status_code == 201, revision.text
    child = revision.json()

    history = api_client.get("/api/v1/snapshots/history", headers=HEADERS)
    assert history.status_code == 200, history.text
    items = history.json()["items"]
    assert {item["snapshot_id"] for item in items} == {base["snapshot_id"], child["snapshot_id"]}
    root = next(item for item in items if item["snapshot_id"] == base["snapshot_id"])
    change = next(item for item in items if item["snapshot_id"] == child["snapshot_id"])

    assert root["parent_snapshot_id"] is None
    assert root["is_head"] is False
    assert root["stats"]["loaded_clients"] == 2
    assert {item["label"] for item in root["diff"]["loaded_field_counts"]} >= {"Название организации", "ИНН", "Региональный центр"}
    assert root["diff"]["changed"] == [] and root["diff"]["deleted"] == []

    assert change["parent_snapshot_id"] == base["snapshot_id"]
    assert change["parent_version"] == 1
    assert change["transaction_type"] == "card_edit"
    assert change["transaction_label"] == "Изменение из карточки"
    assert change["is_head"] is True
    changed_fields = {(item["field"], item["label"], item["old_value"], item["new_value"]) for item in change["diff"]["changed"]}
    assert ("region", "Региональный центр", "Северный", "Приволжский") in changed_fields
    assert ("employee_count", "Численность", "100", "125") in changed_fields
    assert ("product:NBS-DMS", "Продукт: ДМС", "Подключён", "Не подключён") in changed_fields
    deleted_fields = {(item["field"], item["label"], item["old_value"]) for item in change["diff"]["deleted"]}
    assert ("note", "Заметка менеджера", "Исходная заметка") in deleted_fields
    assert not any(item["field"] == "note" for item in change["diff"]["changed"])
    assert change["stats"]["deleted_fields"] == 1


def test_rollback_creates_new_version_from_target_and_keeps_history(api_client, db_session):
    base = _create_base_snapshot(api_client)
    revision = api_client.post(
        f"/api/v1/snapshots/{base['snapshot_id']}/revisions",
        headers={**HEADERS, "Idempotency-Key": "rollback-rev-1"},
        json={
            "expected_source_version": 1,
            "changes": [
                {"source_client_id": "DEMO-001", "field": "region", "value": "Приволжский"},
                {"source_client_id": "DEMO-001", "field": "employee_count", "value": 125},
            ],
            "demo_role": "administrator",
            "origin": "card_edit",
        },
    ).json()

    forbidden = api_client.post(
        f"/api/v1/snapshots/{base['snapshot_id']}/rollback",
        headers={**HEADERS, "Idempotency-Key": "rollback-forbidden"},
        json={"expected_head_version": 2, "demo_role": "analysis"},
    )
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "ADMIN_REQUIRED"
    forbidden_revision = api_client.post(
        f"/api/v1/snapshots/{base['snapshot_id']}/revisions",
        headers={**HEADERS, "Idempotency-Key": "revision-forbidden"},
        json={
            "expected_source_version": 1,
            "changes": [{"source_client_id": "DEMO-001", "field": "region", "value": "Южный"}],
            "demo_role": "analysis",
        },
    )
    assert forbidden_revision.status_code == 403
    assert forbidden_revision.json()["error"]["code"] == "ADMIN_REQUIRED"

    rollback_headers = {**HEADERS, "Idempotency-Key": "rollback-1"}
    rollback_payload = {"expected_head_version": 2, "demo_role": "administrator"}
    rolled = api_client.post(
        f"/api/v1/snapshots/{base['snapshot_id']}/rollback",
        headers=rollback_headers,
        json=rollback_payload,
    )
    repeated = api_client.post(
        f"/api/v1/snapshots/{base['snapshot_id']}/rollback",
        headers=rollback_headers,
        json=rollback_payload,
    )
    assert rolled.status_code == repeated.status_code == 201, rolled.text
    restored = rolled.json()
    assert repeated.json()["snapshot_id"] == restored["snapshot_id"]
    assert restored["version"] == 3
    assert restored["parent_snapshot_id"] == revision["snapshot_id"]
    assert restored["parent_version"] == 2

    detail = api_client.get(f"/api/v1/snapshots/{restored['snapshot_id']}", headers=HEADERS).json()
    assert detail["profile_count"] == 2
    profiles = list(db_session.scalars(
        select(ClientSnapshotProfile).where(ClientSnapshotProfile.snapshot_id == UUID(restored["snapshot_id"]))
    ))
    first = next(profile for profile in profiles if profile.display_name == "ООО Первый")
    assert first.region == "Северный"
    assert first.employee_count == 100

    history = api_client.get("/api/v1/snapshots/history", headers=HEADERS).json()["items"]
    rollback_node = next(item for item in history if item["snapshot_id"] == restored["snapshot_id"])
    assert rollback_node["transaction_type"] == "rollback"
    assert rollback_node["transaction_label"] == "Откат версии"
    assert rollback_node["rollback_target_snapshot_id"] == base["snapshot_id"]
    assert rollback_node["rollback_target_version"] == 1
    changed = {(item["field"], item["old_value"], item["new_value"]) for item in rollback_node["diff"]["changed"]}
    assert ("region", "Приволжский", "Северный") in changed
    assert ("employee_count", "125", "100") in changed
    assert len(list(db_session.scalars(select(DataSnapshot)))) == 3

    stale = api_client.post(
        f"/api/v1/snapshots/{base['snapshot_id']}/rollback",
        headers={**HEADERS, "Idempotency-Key": "rollback-stale"},
        json={"expected_head_version": 2, "demo_role": "administrator"},
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "SNAPSHOT_VERSION_CONFLICT"
    head_rollback = api_client.post(
        f"/api/v1/snapshots/{restored['snapshot_id']}/rollback",
        headers={**HEADERS, "Idempotency-Key": "rollback-head"},
        json={"expected_head_version": 3, "demo_role": "administrator"},
    )
    assert head_rollback.status_code == 422
    assert head_rollback.json()["error"]["code"] == "ROLLBACK_TARGET_IS_HEAD"
