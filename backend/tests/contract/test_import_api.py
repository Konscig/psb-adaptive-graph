from datetime import date
from uuid import UUID

from sqlalchemy import select

from app.persistence.models import ClientSnapshotProfile, DataSnapshot, EvidenceItem, SystemEvent


def upload(client, *, dms_state="present", note=""):
    return client.post(
        "/api/v1/imports/preview",
        headers={
            "host": "127.0.0.1",
            "origin": "http://127.0.0.1:8000",
        },
        files={
            "file": (
                "clients.csv",
                "Client ID,INN,Name,DMS,Region,Notes\n"
                f"DEMO-001,DEMO-0000000000,First,{dms_state},North,{note}\n",
                "text/csv",
            )
        },
    )


def test_preview_confirm_and_idempotency_key_create_one_snapshot(api_client, db_session):
    preview_response = upload(api_client, dms_state="")
    assert preview_response.status_code == 201
    preview = preview_response.json()
    assert preview["can_confirm"] is True
    assert preview["issues_total"] == 1

    payload = {
        "preview_id": preview["preview_id"],
        "column_mapping": preview["proposed_mapping"],
        "snapshot_date": "2026-11-30",
        "accepted_warnings": ["DMS_STATE_UNKNOWN"],
        "demo_role": "administrator",
    }
    missing_key = api_client.post(
        "/api/v1/snapshots",
        headers={"host": "127.0.0.1", "origin": "http://127.0.0.1:8000"},
        json=payload,
    )
    assert missing_key.status_code == 422

    headers = {
        "host": "127.0.0.1",
        "origin": "http://127.0.0.1:8000",
        "Idempotency-Key": "confirm-001",
    }
    first = api_client.post("/api/v1/snapshots", headers=headers, json=payload)
    second = api_client.post("/api/v1/snapshots", headers=headers, json=payload)

    assert first.status_code == second.status_code == 201
    assert first.json()["snapshot_id"] == second.json()["snapshot_id"]
    assert first.json()["version"] == 1
    assert first.json()["snapshot_date"] == date(2026, 11, 30).isoformat()
    assert len(list(db_session.scalars(select(DataSnapshot)))) == 1
    events = list(db_session.scalars(select(SystemEvent).where(SystemEvent.event_type == "snapshots.confirm")))
    assert {event.phase for event in events} == {"started", "succeeded"}
    assert all("First" not in str(event.parameters_json) for event in events)
    changed_request = api_client.post(
        "/api/v1/snapshots",
        headers=headers,
        json={**payload, "snapshot_date": "2026-12-01"},
    )
    assert changed_request.status_code == 409
    assert changed_request.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"


def test_confirmation_requires_explicit_warning_acceptance(api_client, db_session):
    preview = upload(api_client, dms_state="").json()
    response = api_client.post(
        "/api/v1/snapshots",
        headers={
            "host": "127.0.0.1",
            "origin": "http://127.0.0.1:8000",
            "Idempotency-Key": "warning-not-accepted",
        },
        json={
            "preview_id": preview["preview_id"],
            "column_mapping": preview["proposed_mapping"],
            "snapshot_date": "2026-11-30",
            "accepted_warnings": [],
            "demo_role": "administrator",
        },
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "WARNINGS_NOT_ACCEPTED"
    assert list(db_session.scalars(select(DataSnapshot))) == []


def test_import_events_do_not_store_upload_rows_or_notes(api_client, db_session):
    upload(api_client, note="DO_NOT_LOG_SYNTHETIC_NOTE")

    events = list(db_session.scalars(select(SystemEvent).where(SystemEvent.event_type == "imports.preview")))
    serialized = str([event.parameters_json for event in events])
    assert "DO_NOT_LOG_SYNTHETIC_NOTE" not in serialized
    assert "First" not in serialized


def test_revision_key_creates_one_child_snapshot(api_client):
    preview = upload(api_client).json()
    headers = {
        "host": "127.0.0.1",
        "origin": "http://127.0.0.1:8000",
        "Idempotency-Key": "confirm-revision-test",
    }
    source = api_client.post(
        "/api/v1/snapshots",
        headers=headers,
        json={
            "preview_id": preview["preview_id"],
            "column_mapping": preview["proposed_mapping"],
            "snapshot_date": "2026-11-30",
            "accepted_warnings": [],
            "demo_role": "administrator",
        },
    ).json()
    revision_payload = {
        "expected_source_version": 1,
        "changes": [{"source_client_id": "DEMO-001", "field": "region", "value": "South"}],
        "demo_role": "administrator",
    }
    revision_headers = {**headers, "Idempotency-Key": "revision-001"}
    first = api_client.post(
        f"/api/v1/snapshots/{source['snapshot_id']}/revisions",
        headers=revision_headers,
        json=revision_payload,
    )
    second = api_client.post(
        f"/api/v1/snapshots/{source['snapshot_id']}/revisions",
        headers=revision_headers,
        json=revision_payload,
    )

    assert first.status_code == second.status_code == 201
    assert first.json()["snapshot_id"] == second.json()["snapshot_id"]
    assert first.json()["parent_snapshot_id"] == source["snapshot_id"]
    assert first.json()["version"] == 2
    assert first.json()["parent_version"] == source["version"] == 1
    assert first.json()["changed_entities"] == [
        {"source_client_id": "DEMO-001", "fields": ["region"]}
    ]

    all_snapshots = api_client.get(
        "/api/v1/snapshots?latest_only=false",
        headers={"host": "127.0.0.1"},
    ).json()["items"]
    assert len(all_snapshots) == 2
    assert {item["snapshot_id"] for item in all_snapshots} == {source["snapshot_id"], first.json()["snapshot_id"]}


def test_structured_import_creates_verified_evidence_and_reflects_bank_context(api_client, db_session):
    from app.persistence.models import EvidenceCard, EvidenceItem

    response = api_client.post(
        "/api/v1/imports/preview",
        headers={"host": "127.0.0.1", "origin": "http://127.0.0.1:8000"},
        files={"file": (
            "clients.csv",
            "Client ID,INN,Name,DMS,Region,Employee Count,Note,Bank Product Context,Snapshot date\n"
            "DEMO-001,DEMO-0000000000,First,absent,North,310,Готовы обсудить ДМС,"
            "\"Зарплатный проект ПСБ, расчётный счёт\",2026-11-30\n",
            "text/csv",
        )},
    )
    preview = response.json()
    assert response.status_code == 201 and preview["can_confirm"], preview["issues"]
    headers = {
        "host": "127.0.0.1",
        "origin": "http://127.0.0.1:8000",
        "Idempotency-Key": "structured-evidence-test",
    }
    snapshot_response = api_client.post(
        "/api/v1/snapshots",
        headers=headers,
        json={
            "preview_id": preview["preview_id"],
            "column_mapping": preview["proposed_mapping"],
            "snapshot_date": "2026-11-30",
            "accepted_warnings": preview["warnings"],
            "demo_role": "administrator",
        },
    )
    assert snapshot_response.status_code == 201, snapshot_response.json()
    snapshot_id = snapshot_response.json()["snapshot_id"]

    cards_response = api_client.post(
        "/api/v1/card-runs",
        headers={"host": "127.0.0.1", "origin": "http://127.0.0.1:8000"},
        json={"snapshot_id": snapshot_id, "filters": {"product_codes": ["NBS-DMS"]}, "rules_version": "1"},
    )
    assert cards_response.status_code == 201
    card_id = cards_response.json()["cards"][0]["card_id"]
    card = api_client.get(f"/api/v1/cards/{card_id}", headers={"host": "127.0.0.1"}).json()
    payload = card["card_payload"]
    facts = {fact["kind"]: fact for fact in payload["facts"]}
    assert facts["employee_count"]["values"] == [310]
    assert facts["region"]["values"] == ["North"]
    assert facts["note"]["values"] == ["Готовы обсудить ДМС"]
    assert all(evidence["link_status"] == "verified" for fact in payload["facts"] for evidence in fact["evidence"])
    assert facts["employee_count"]["evidence"][0]["locator"] == "row:2:employee_count"
    assert payload["profile"]["inn"] == "DEMO-0000000000"
    assert any(item["code"] == "BANK-PAYROLL" and item["state"] == "present" for item in payload["products"]) is False

    graph = api_client.get(
        f"/api/v1/coverage/graph?snapshot_id={snapshot_id}&product_code=BANK-PAYROLL",
        headers={"host": "127.0.0.1"},
    ).json()
    assert graph["product_summaries"][0]["present"] == 1
    assert len(list(db_session.scalars(select(EvidenceItem)))) > 0
    assert len(list(db_session.scalars(select(EvidenceCard)))) == 1


def test_note_bank_context_is_extracted_only_for_explicit_current_use(api_client, db_session):
    from app.persistence.models import ClientSnapshotProfile

    def preview_and_confirm(fragment, key):
        response = api_client.post(
            "/api/v1/imports/preview",
            headers={"host": "127.0.0.1", "origin": "http://127.0.0.1:8000"},
            files={"file": (
                "clients.csv",
                "Client ID,INN,Name,DMS,Note,Snapshot date\n"
                f"DEMO-001,DEMO-0000000000,First,absent,\"{fragment}\",2026-11-30\n",
                "text/csv",
            )},
        )
        preview = response.json()
        assert response.status_code == 201 and preview["can_confirm"], preview["issues"]
        snapshot = api_client.post(
            "/api/v1/snapshots",
            headers={"host": "127.0.0.1", "origin": "http://127.0.0.1:8000", "Idempotency-Key": key},
            json={
                "preview_id": preview["preview_id"],
                "column_mapping": preview["proposed_mapping"],
                "snapshot_date": "2026-11-30",
                "accepted_warnings": preview["warnings"],
                "demo_role": "administrator",
            },
        )
        assert snapshot.status_code == 201, snapshot.json()
        return db_session.query(ClientSnapshotProfile).filter_by(snapshot_id=UUID(snapshot.json()["snapshot_id"])).one()

    profile = preview_and_confirm("ЗП и лизинг в ПСБ; базовое РКО", "note-context")
    assert set(profile.attributes_json["bank_product_context"]) == {
        "BANK-PAYROLL", "BANK-LEASING", "BANK-CONTEXT-SETTLEMENT",
    }
    profile2 = preview_and_confirm("Переводят ЗП в ПСБ", "note-context-progress")
    assert "bank_product_context" not in profile2.attributes_json


def test_revision_creates_verified_evidence_for_changed_fields_and_clears_absent_dates(api_client, db_session):
    from app.persistence.models import ClientProductState, Product, ProductSnapshotState
    from sqlalchemy import select

    preview = api_client.post(
        "/api/v1/imports/preview",
        headers={"host": "127.0.0.1", "origin": "http://127.0.0.1:8000"},
        files={"file": (
            "clients.csv",
            "Client ID,INN,Name,DMS,DMS Connected At,Employee Count,Note,Snapshot date\n"
            "DEMO-001,DEMO-0000000000,First,present,2024-01-10,125,Исходная заметка,2026-11-30\n",
            "text/csv",
        )},
    ).json()
    assert preview["can_confirm"], preview["issues"]
    snapshot = api_client.post(
        "/api/v1/snapshots",
        headers={"host": "127.0.0.1", "origin": "http://127.0.0.1:8000", "Idempotency-Key": "revision-evidence-source"},
        json={
            "preview_id": preview["preview_id"],
            "column_mapping": preview["proposed_mapping"],
            "snapshot_date": "2026-11-30",
            "accepted_warnings": preview["warnings"],
            "demo_role": "administrator",
        },
    ).json()
    revision = api_client.post(
        f"/api/v1/snapshots/{snapshot['snapshot_id']}/revisions",
        headers={"host": "127.0.0.1", "origin": "http://127.0.0.1:8000", "Idempotency-Key": "revision-evidence-child"},
        json={
            "expected_source_version": snapshot["version"],
            "changes": [
                {"source_client_id": "DEMO-001", "field": "employee_count", "value": 999},
                {"source_client_id": "DEMO-001", "field": "dms_state", "value": "absent"},
            ],
            "demo_role": "administrator",
        },
    )
    assert revision.status_code == 201, revision.json()
    child_id = revision.json()["snapshot_id"]
    from uuid import UUID
    profile = db_session.query(ClientSnapshotProfile).filter_by(snapshot_id=UUID(child_id)).one()
    evidence = {
        item.evidence_kind: item for item in db_session.query(EvidenceItem).filter_by(profile_id=profile.profile_id)
    }
    assert evidence["employee_count"].metadata_json["fact_value"] == 999
    assert evidence["employee_count"].locator == "correction:DEMO-001:employee_count"
    assert evidence["employee_count"].link_status == "verified"
    assert evidence["dms_state"].metadata_json["fact_value"] == "absent"
    product = db_session.scalar(select(Product).where(Product.code == "NBS-DMS"))
    state = db_session.scalar(
        select(ClientProductState).where(
            ClientProductState.profile_id == profile.profile_id,
            ClientProductState.product_id == product.product_id,
        )
    )
    assert state.is_present is False and state.connected_at is None and state.disconnected_at is None

    cards = api_client.post(
        "/api/v1/card-runs",
        headers={"host": "127.0.0.1", "origin": "http://127.0.0.1:8000"},
        json={"snapshot_id": child_id, "filters": {"product_codes": ["NBS-DMS"]}, "rules_version": "1"},
    ).json()
    card = api_client.get(f"/api/v1/cards/{cards['cards'][0]['card_id']}", headers={"host": "127.0.0.1"}).json()
    facts = {fact["kind"]: fact for fact in card["card_payload"]["facts"]}
    assert facts["employee_count"]["values"] == [999]
    assert facts["dms_state"]["values"] == ["absent"]


def test_revision_note_recomputes_bank_product_context(api_client, db_session):
    from app.persistence.models import ClientSnapshotProfile
    from uuid import UUID

    preview = api_client.post(
        "/api/v1/imports/preview",
        headers={"host": "127.0.0.1", "origin": "http://127.0.0.1:8000"},
        files={"file": (
            "clients.csv",
            "Client ID,INN,Name,DMS,Note,Snapshot date\n"
            "DEMO-001,DEMO-0000000000,First,absent,Без банковского контекста,2026-11-30\n",
            "text/csv",
        )},
    ).json()
    assert preview["can_confirm"], preview["issues"]
    snapshot = api_client.post(
        "/api/v1/snapshots",
        headers={"host": "127.0.0.1", "origin": "http://127.0.0.1:8000", "Idempotency-Key": "revision-context-source"},
        json={
            "preview_id": preview["preview_id"],
            "column_mapping": preview["proposed_mapping"],
            "snapshot_date": "2026-11-30",
            "accepted_warnings": preview["warnings"],
            "demo_role": "administrator",
        },
    ).json()
    revision = api_client.post(
        f"/api/v1/snapshots/{snapshot['snapshot_id']}/revisions",
        headers={"host": "127.0.0.1", "origin": "http://127.0.0.1:8000", "Idempotency-Key": "revision-context-child"},
        json={
            "expected_source_version": snapshot["version"],
            "changes": [{"source_client_id": "DEMO-001", "field": "note", "value": "ЗП в ПСБ, базовое РКО"}],
            "demo_role": "administrator",
        },
    )
    assert revision.status_code == 201, revision.json()
    child_id = revision.json()["snapshot_id"]
    profile = db_session.query(ClientSnapshotProfile).filter_by(snapshot_id=UUID(child_id)).one()
    assert set(profile.attributes_json["bank_product_context"]) == {
        "BANK-PAYROLL", "BANK-CONTEXT-SETTLEMENT",
    }
    graph = api_client.get(
        f"/api/v1/coverage/graph?snapshot_id={child_id}&product_code=BANK-PAYROLL",
        headers={"host": "127.0.0.1"},
    ).json()
    assert graph["product_summaries"][0]["present"] == 1


def test_revision_requires_an_explicit_disconnection_date(api_client, db_session):
    from app.persistence.models import ClientProductState, ClientSnapshotProfile, Product
    from sqlalchemy import select

    preview = upload(api_client).json()
    headers = {
        "host": "127.0.0.1",
        "origin": "http://127.0.0.1:8000",
        "Idempotency-Key": "confirm-state-date",
    }
    source = api_client.post(
        "/api/v1/snapshots",
        headers=headers,
        json={
            "preview_id": preview["preview_id"],
            "column_mapping": preview["proposed_mapping"],
            "snapshot_date": "2026-11-30",
            "accepted_warnings": [],
            "demo_role": "administrator",
        },
    ).json()
    revision_url = f"/api/v1/snapshots/{source['snapshot_id']}/revisions"
    base_payload = {
        "expected_source_version": 1,
        "changes": [{"source_client_id": "DEMO-001", "field": "dms_state", "value": "disconnected"}],
        "demo_role": "administrator",
    }
    missing_date = api_client.post(
        revision_url,
        headers={**headers, "Idempotency-Key": "disconnect-without-date"},
        json=base_payload,
    )
    assert missing_date.status_code == 422
    assert missing_date.json()["error"]["code"] == "DISCONNECTION_DATE_REQUIRED"

    complete_payload = {
        **base_payload,
        "changes": base_payload["changes"] + [
            {"source_client_id": "DEMO-001", "field": "dms_disconnected_at", "value": "2026-11-01"}
        ],
    }
    completed = api_client.post(
        revision_url,
        headers={**headers, "Idempotency-Key": "disconnect-with-date"},
        json=complete_payload,
    )
    assert completed.status_code == 201
    child_id = UUID(completed.json()["snapshot_id"])
    child_profile = db_session.scalar(select(ClientSnapshotProfile).where(ClientSnapshotProfile.snapshot_id == child_id))
    dms = db_session.scalar(select(Product).where(Product.code == "NBS-DMS"))
    state = db_session.scalar(
        select(ClientProductState).where(
            ClientProductState.profile_id == child_profile.profile_id,
            ClientProductState.product_id == dms.product_id,
        )
    )
    assert state.is_present is False
    assert state.disconnected_at.isoformat() == "2026-11-01"
