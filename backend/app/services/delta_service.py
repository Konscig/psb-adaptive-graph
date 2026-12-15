"""Delta upload of an updated manager file into an existing snapshot version."""

from __future__ import annotations

from datetime import UTC, date, datetime
import hashlib
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.persistence.models import (
    ClientProductState,
    ClientSnapshotProfile,
    DataSnapshot,
    DataSource,
    EvidenceItem,
    ImportPreview,
    ImportReport,
    Product,
    ProductSnapshotState,
    SourceObservation,
    SyntheticClient,
)
from app.services.event_service import record_event
from app.services.import_preview_service import (
    ImportPreviewExpired,
    ImportPreviewNotFound,
    mark_preview_confirmed,
)
from app.services.snapshot_service import (
    SnapshotOperationError,
    _as_utc,
    _bank_context_from_note,
    _create_profiles_from_rows,
    _date_value,
    _ensure_nbs_products,
    _optional_bool,
    _optional_int,
    _parse_bank_product_context,
    _safe_filename,
    idempotency_key_fingerprint,
    lookup_idempotent_event,
    request_fingerprint,
    serialize_snapshot,
    snapshot_from_idempotent_event,
)

_FIELD_LABELS = {
    "display_name": "Название организации",
    "region": "Региональный центр",
    "segment": "Сегмент",
    "city": "Город",
    "activity_type": "Вид деятельности",
    "employee_count": "Численность",
    "is_active": "Активность клиента",
    "holding_flag": "Флаг холдинга",
    "dms_state": "Состояние ДМС",
    "ns_state": "Состояние НС",
    "dms_connected_at": "ДМС: дата подключения",
    "dms_disconnected_at": "ДМС: дата отключения",
    "ns_connected_at": "НС: дата подключения",
    "ns_disconnected_at": "НС: дата отключения",
    "note": "Заметка менеджера",
    "bank_product_context": "Банковский контекст",
}
_PROFILE_FIELDS = (
    "display_name", "region", "segment", "city", "activity_type", "employee_count",
)
_STATE_PREFIXES = (("dms", "NBS-DMS"), ("ns", "NBS-NS"))


def _load_preview(session: Session, preview_id: UUID) -> ImportPreview:
    preview = session.get(ImportPreview, preview_id)
    if preview is None:
        raise ImportPreviewNotFound("Import preview was not found")
    if _as_utc(preview.expires_at) <= datetime.now(UTC):
        raise ImportPreviewExpired("Import preview has expired")
    return preview


def _display_value(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return "Да" if value else "Нет"
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def _row_label(row: dict[str, Any]) -> str:
    return str(row.get("client_name") or row.get("source_client_id") or "Клиент")


def _context_tokens_from_row(row: dict[str, Any], old_tokens: list[str], old_note: str, new_note: str) -> list[str]:
    old_note_tokens = set(_bank_context_from_note(old_note))
    base_explicit = [token for token in old_tokens if token not in old_note_tokens]
    if "bank_product_context" in row:
        explicit = _parse_bank_product_context(row.get("bank_product_context"))
    else:
        explicit = base_explicit
    if "note" in row:
        note_tokens = _bank_context_from_note(new_note)
    else:
        note_tokens = list(old_note_tokens)
    result = list(dict.fromkeys([*explicit, *note_tokens]))
    return result


def _state_tuple(state: ClientProductState | None) -> tuple[str, date | None, date | None]:
    if state is None:
        return "not_observed", None, None
    if state.disconnected_at is not None:
        return "disconnected", state.connected_at, state.disconnected_at
    if state.is_present is None:
        return "unknown", None, None
    return ("present" if state.is_present else "absent"), state.connected_at, None


def _desired_state(row: dict[str, Any], prefix: str, old: tuple[str, date | None, date | None]) -> tuple[str, date | None, date | None]:
    state_key = f"{prefix}_state"
    if state_key not in row:
        return old
    raw = row.get(state_key) or "unknown"
    connected_key = f"{prefix}_connected_at"
    disconnected_key = f"{prefix}_disconnected_at"
    old_connected = old[1]
    old_disconnected = old[2]
    new_connected = _date_value(row.get(connected_key)) if connected_key in row else old_connected
    new_disconnected = _date_value(row.get(disconnected_key)) if disconnected_key in row else old_disconnected
    if raw == "present":
        return "present", new_connected, None
    if raw == "disconnected":
        if new_disconnected is None:
            raise SnapshotOperationError("DISCONNECTION_DATE_REQUIRED", "A disconnected product state requires its disconnection date", 422)
        if new_connected and new_disconnected < new_connected:
            raise SnapshotOperationError("DISCONNECTION_BEFORE_CONNECTION", "Disconnection date cannot precede connection date", 422)
        return "disconnected", new_connected, new_disconnected
    if raw == "absent":
        return "absent", None, None
    return "unknown", None, None


def _load_base(session: Session, source_snapshot_id: UUID) -> tuple[DataSnapshot, dict[str, ClientSnapshotProfile]]:
    original = session.get(DataSnapshot, source_snapshot_id)
    if original is None:
        raise SnapshotOperationError("SNAPSHOT_NOT_FOUND", "Source snapshot was not found", 404)
    profiles = list(session.scalars(
        select(ClientSnapshotProfile).where(ClientSnapshotProfile.snapshot_id == original.snapshot_id)
    ))
    by_source: dict[str, ClientSnapshotProfile] = {}
    for profile in profiles:
        client = session.get(SyntheticClient, profile.client_id)
        if client is not None:
            by_source[client.source_client_id] = profile
    return original, by_source


def _plan_for_preview(
    session: Session,
    original: DataSnapshot,
    profiles_by_source: dict[str, ClientSnapshotProfile],
    preview: ImportPreview,
) -> dict[str, Any]:
    preview_data = preview.preview_json or {}
    rows: list[dict[str, Any]] = list(preview_data.get("rows") or [])
    row_numbers: list[int] = list(preview_data.get("row_numbers") or [])
    products = {product.code: product for product in session.scalars(select(Product))}
    profile_by_source_cf = {key.casefold(): (key, profile) for key, profile in profiles_by_source.items()}
    profile_ids = [profile.profile_id for _, profile in profile_by_source_cf.values()]
    states_by_profile: dict[UUID, dict[str, ClientProductState]] = {}
    evidence_by_profile: dict[UUID, list[EvidenceItem]] = {}
    if profile_ids:
        products_by_id = {product.product_id: product for product in products.values()}
        for state in session.scalars(select(ClientProductState).where(ClientProductState.profile_id.in_(profile_ids))):
            code = products_by_id[state.product_id].code if state.product_id in products_by_id else None
            if code:
                states_by_profile.setdefault(state.profile_id, {})[code] = state
        for item in session.scalars(select(EvidenceItem).where(EvidenceItem.profile_id.in_(profile_ids))):
            evidence_by_profile.setdefault(item.profile_id, []).append(item)

    existing_plan: dict[str, dict[str, Any]] = {}
    new_rows: list[tuple[dict[str, Any], int]] = []
    unchanged = 0
    for index, row in enumerate(rows):
        source_id_raw = str(row.get("source_client_id") or "").strip()
        matched = profile_by_source_cf.get(source_id_raw.casefold())
        if matched is None:
            new_rows.append((row, row_numbers[index] if index < len(row_numbers) else index + 2))
            continue
        source_client_id, profile = matched
        profile_states = states_by_profile.get(profile.profile_id, {})
        evidence_items = evidence_by_profile.get(profile.profile_id, [])
        old_note = next((item.exact_excerpt for item in evidence_items if item.evidence_kind == "note"), "")
        attributes = dict(profile.attributes_json or {})
        changes: list[dict[str, Any]] = []
        profile_updates: dict[str, Any] = {}
        attribute_updates: dict[str, Any] = {}
        state_updates: dict[str, dict[str, Any]] = {}

        if row.get("inn") and (client := session.get(SyntheticClient, profile.client_id)) and client.inn and client.inn != row["inn"]:
            raise SnapshotOperationError("CLIENT_INN_MISMATCH", "Client INN cannot change across snapshots", 422)

        scalar_sources = {
            "display_name": "client_name",
            "region": "region",
            "segment": "segment",
            "city": "city",
            "activity_type": "activity_type",
            "employee_count": "employee_count",
        }
        for field, source_key in scalar_sources.items():
            if source_key not in row:
                continue
            new_value = row.get(source_key)
            if field == "employee_count":
                new_value = _optional_int(new_value)
            elif field == "display_name":
                new_value = str(new_value or "").strip() or None
            else:
                new_value = str(new_value).strip() if new_value not in (None, "") else None
            old_value = getattr(profile, field)
            if field == "display_name" and not new_value:
                raise SnapshotOperationError("CLIENT_NAME_REQUIRED", "Client name cannot be empty", 422)
            if new_value != old_value:
                profile_updates[field] = new_value
                changes.append({
                    "field": field, "label": _FIELD_LABELS[field],
                    "old_value": _display_value(old_value), "new_value": _display_value(new_value),
                    "raw_value": new_value,
                })

        new_note = old_note
        if "note" in row:
            raw_note = row.get("note")
            new_note = str(raw_note).strip() if raw_note not in (None, "") else ""
            if len(new_note) > 4000:
                raise SnapshotOperationError("NOTE_TOO_LONG", "Note must not exceed 4,000 characters", 422)
            if new_note != old_note:
                changes.append({
                    "field": "note", "label": _FIELD_LABELS["note"],
                    "old_value": _display_value(old_note), "new_value": _display_value(new_note),
                    "raw_value": new_note or None,
                })

        for attr_field in ("is_active", "holding_flag"):
            if attr_field not in row:
                continue
            new_value = _optional_bool(row.get(attr_field))
            old_value = attributes.get(attr_field)
            if new_value != old_value:
                attribute_updates[attr_field] = new_value
                changes.append({
                    "field": attr_field, "label": _FIELD_LABELS[attr_field],
                    "old_value": _display_value(old_value), "new_value": _display_value(new_value),
                    "raw_value": new_value,
                })

        old_tokens = [str(token) for token in (attributes.get("bank_product_context") or []) if isinstance(token, str)]
        new_tokens = _context_tokens_from_row(row, old_tokens, old_note, new_note)
        if sorted(old_tokens) != sorted(new_tokens):
            attribute_updates["bank_product_context"] = new_tokens
            names = []
            for token in new_tokens:
                product = products.get(token)
                if product is None:
                    product = next((item for item in products.values() if token in {
                        *[str(alias) for alias in (item.metadata_json or {}).get("context_aliases", [])],
                        str(item.product_id), item.code,
                    }), None)
                names.append(product.name if product else token)
            old_names = []
            for token in old_tokens:
                product = products.get(token)
                if product is None:
                    product = next((item for item in products.values() if token in {
                        *[str(alias) for alias in (item.metadata_json or {}).get("context_aliases", [])],
                        str(item.product_id), item.code,
                    }), None)
                old_names.append(product.name if product else token)
            changes.append({
                "field": "bank_product_context", "label": _FIELD_LABELS["bank_product_context"],
                "old_value": ", ".join(old_names) if old_names else None,
                "new_value": ", ".join(names) if names else None,
                "raw_value": ", ".join(names) if names else None,
            })

        for prefix, code in _STATE_PREFIXES:
            product = products.get(code)
            if product is None:
                continue
            old_state = _state_tuple(profile_states.get(code))
            new_state = _desired_state(row, prefix, old_state)
            if new_state == old_state:
                continue
            state_updates[code] = {
                "state": new_state[0], "connected_at": new_state[1], "disconnected_at": new_state[2],
            }
            if new_state[0] != old_state[0]:
                changes.append({
                    "field": f"{prefix}_state", "label": _FIELD_LABELS[f"{prefix}_state"],
                    "old_value": _display_value(old_state[0]), "new_value": _display_value(new_state[0]),
                    "raw_value": new_state[0],
                })
            if new_state[1] != old_state[1]:
                changes.append({
                    "field": f"{prefix}_connected_at", "label": _FIELD_LABELS[f"{prefix}_connected_at"],
                    "old_value": _display_value(old_state[1]), "new_value": _display_value(new_state[1]),
                    "raw_value": new_state[1].isoformat() if new_state[1] else None,
                })
            if new_state[2] != old_state[2]:
                changes.append({
                    "field": f"{prefix}_disconnected_at", "label": _FIELD_LABELS[f"{prefix}_disconnected_at"],
                    "old_value": _display_value(old_state[2]), "new_value": _display_value(new_state[2]),
                    "raw_value": new_state[2].isoformat() if new_state[2] else None,
                })

        if not changes:
            unchanged += 1
            continue
        existing_plan[source_client_id] = {
            "source_client_id": source_client_id,
            "client_name": str(row.get("client_name") or profile.display_name),
            "row_number": row_numbers[index] if index < len(row_numbers) else index + 2,
            "changes": changes,
            "profile_updates": profile_updates,
            "attribute_updates": attribute_updates,
            "state_updates": state_updates,
            "note_value": new_note,
            "note_changed": "note" in row and new_note != old_note,
        }

    new_client_summaries = [
        {
            "source_client_id": str(row.get("source_client_id") or "").strip(),
            "client_name": _row_label(row),
            "row_number": row_number,
        }
        for row, row_number in new_rows
    ]
    changes_count = sum(len(item["changes"]) for item in existing_plan.values())
    return {
        "existing": existing_plan,
        "new_rows": new_rows,
        "new_clients": new_client_summaries,
        "unchanged_count": unchanged,
        "changes_count": changes_count,
        "filename": preview_data.get("filename"),
        "selected_mapping": preview_data.get("selected_mapping") or {},
        "suggested_snapshot_date": preview_data.get("suggested_snapshot_date"),
    }


def preview_snapshot_delta(
    session: Session,
    *,
    source_snapshot_id: UUID,
    preview_id: UUID,
) -> dict[str, Any]:
    preview = _load_preview(session, preview_id)
    if preview.confirmed_at is not None:
        raise SnapshotOperationError("PREVIEW_ALREADY_CONFIRMED", "This preview has already created a snapshot", 422)
    original, profiles_by_source = _load_base(session, source_snapshot_id)
    plan = _plan_for_preview(session, original, profiles_by_source, preview)
    return {
        "snapshot_id": str(original.snapshot_id),
        "snapshot_date": original.snapshot_date.isoformat(),
        "version": original.version,
        "preview_id": str(preview.preview_id),
        "filename": plan["filename"],
        "changes_count": plan["changes_count"],
        "changed_clients": [
            {
                "source_client_id": item["source_client_id"],
                "client_name": item["client_name"],
                "row_number": item["row_number"],
                "changes": [
                    {key: change[key] for key in ("field", "label", "old_value", "new_value")}
                    for change in item["changes"]
                ],
            }
            for item in plan["existing"].values()
        ],
        "new_clients": plan["new_clients"],
        "unchanged_count": plan["unchanged_count"],
        "suggested_snapshot_date": plan["suggested_snapshot_date"],
        "can_confirm": not (preview.issue_summary or {}).get("blocking", False) and bool(plan["changes_count"] or plan["new_rows"]),
        "warnings": sorted((preview.issue_summary or {}).get("warnings", [])),
        "issues": (preview.issue_summary or {}).get("issues", []),
        "issues_total": (preview.issue_summary or {}).get("issues_total", 0),
        "expires_at": _as_utc(preview.expires_at).isoformat(),
    }


def confirm_snapshot_delta(
    session: Session,
    *,
    source_snapshot_id: UUID,
    expected_source_version: int,
    preview_id: UUID,
    column_mapping: dict[str, str],
    snapshot_date: date | None,
    accepted_warnings: list[str],
    demo_role: str,
    idempotency_key: str,
    operation_id: UUID,
    started_event_id: UUID,
) -> dict[str, object]:
    event_type = "snapshots.delta"
    request_data = {
        "snapshot_id": str(source_snapshot_id),
        "expected_source_version": expected_source_version,
        "preview_id": str(preview_id),
        "column_mapping": column_mapping,
        "snapshot_date": snapshot_date.isoformat() if snapshot_date else None,
        "accepted_warnings": sorted(set(accepted_warnings)),
        "demo_role": demo_role,
    }
    request_hash = request_fingerprint(request_data)
    key_hash = idempotency_key_fingerprint(idempotency_key)
    previous = lookup_idempotent_event(session, event_type=event_type, key_hash=key_hash, request_hash=request_hash)
    if previous is not None:
        return snapshot_from_idempotent_event(session, previous, child=True)

    original = session.get(DataSnapshot, source_snapshot_id)
    if original is None:
        raise SnapshotOperationError("SNAPSHOT_NOT_FOUND", "Source snapshot was not found", 404)
    if original.version != expected_source_version:
        raise SnapshotOperationError("SNAPSHOT_VERSION_CONFLICT", "Source snapshot version has changed", 422)
    preview = session.scalar(select(ImportPreview).where(ImportPreview.preview_id == preview_id).with_for_update())
    if preview is None:
        raise ImportPreviewNotFound("Import preview was not found")
    if _as_utc(preview.expires_at) <= datetime.now(UTC):
        raise ImportPreviewExpired("Import preview has expired")
    if preview.confirmed_at is not None:
        raise SnapshotOperationError("PREVIEW_ALREADY_CONFIRMED", "This preview has already created a snapshot", 422)
    if (preview.issue_summary or {}).get("blocking"):
        raise SnapshotOperationError("IMPORT_HAS_BLOCKING_ERRORS", "Blocking import issues must be corrected first", 422)
    if column_mapping != (preview.preview_json or {}).get("selected_mapping", {}):
        raise SnapshotOperationError("COLUMN_MAPPING_MISMATCH", "Confirm the column mapping shown by this preview", 422)
    warning_codes = set((preview.issue_summary or {}).get("warnings", []))
    if not warning_codes.issubset(set(accepted_warnings)) or set(accepted_warnings) - warning_codes:
        raise SnapshotOperationError("WARNINGS_NOT_ACCEPTED", "All import warnings must be explicitly accepted", 422)
    _, profiles_by_source = _load_base(session, source_snapshot_id)
    plan = _plan_for_preview(session, original, profiles_by_source, preview)
    if not plan["changes_count"] and not plan["new_rows"]:
        raise SnapshotOperationError("DELTA_EMPTY", "В файле нет отличий от выбранной версии среза", 422)

    target_date = snapshot_date or original.snapshot_date
    now = datetime.now(UTC)
    version = (session.scalar(select(func.max(DataSnapshot.version)).where(DataSnapshot.snapshot_date == target_date)) or 0) + 1
    filename = _safe_filename(plan["filename"])
    content_hash = preview.upload_sha256
    changed_fields_by_client = {
        source_client_id: sorted({change["field"] for change in item["changes"]})
        for source_client_id, item in plan["existing"].items()
    }
    for summary in plan["new_clients"]:
        changed_fields_by_client[summary["source_client_id"]] = ["new_client"]
    change_set = {
        "changed_entities": [
            {"source_client_id": source_client_id, "fields": fields}
            for source_client_id, fields in sorted(changed_fields_by_client.items())
        ],
        "parent_version": original.version,
        "delta": {
            "source_filename": filename,
            "changes_count": plan["changes_count"],
            "new_clients": [summary["source_client_id"] for summary in plan["new_clients"]],
            "unchanged_count": plan["unchanged_count"],
        },
        "accepted_warnings": sorted(warning_codes),
    }
    report = ImportReport(
        preview_id=preview.preview_id,
        counts={"rows": (preview.preview_json or {}).get("row_count", 0), "warnings": len(warning_codes), "changes": plan["changes_count"], "new_clients": len(plan["new_rows"])},
        accepted_warnings=sorted(warning_codes),
        issues=(preview.issue_summary or {}).get("issues", []),
        completed_at=now,
    )
    session.add(report)
    session.flush()
    child = DataSnapshot(
        snapshot_date=target_date,
        version=version,
        parent_snapshot_id=original.snapshot_id,
        package_id=original.package_id,
        source_kind="delta_upload",
        source_filename=filename,
        import_report_id=report.import_report_id,
        content_sha256=content_hash,
        confirmed_by_demo_role=demo_role,
        confirmed_at=now,
        change_set_json=change_set,
    )
    session.add(child)
    session.flush()
    report.snapshot_id = child.snapshot_id
    source = DataSource(
        data_mode="upload" if (preview.preview_json or {}).get("extraction_method") == "document" else "synthetic",
        source_name=f"Delta upload: {filename or 'upload'}",
        source_sha256=content_hash,
        metadata_json={"parent_snapshot_id": str(original.snapshot_id), "snapshot_id": str(child.snapshot_id)},
    )
    session.add(source)
    session.flush()
    products = _ensure_nbs_products(session)
    products_by_code = {product.code: product for product in products.values()}
    original_states = session.scalars(select(ProductSnapshotState).where(ProductSnapshotState.snapshot_id == original.snapshot_id)).all()
    for state in original_states:
        session.add(ProductSnapshotState(snapshot_id=child.snapshot_id, product_id=state.product_id, source_status=state.source_status))

    for source_client_id, profile in profiles_by_source.items():
        plan_item = plan["existing"].get(source_client_id)
        old_evidence = list(session.scalars(select(EvidenceItem).where(EvidenceItem.profile_id == profile.profile_id)))
        old_states = list(session.scalars(select(ClientProductState).where(ClientProductState.profile_id == profile.profile_id)))
        attributes = dict(profile.attributes_json or {})
        if plan_item:
            for key, value in plan_item["attribute_updates"].items():
                if value in (None, ""):
                    attributes.pop(key, None)
                else:
                    attributes[key] = value
        updates = plan_item["profile_updates"] if plan_item else {}
        new_profile = ClientSnapshotProfile(
            snapshot_id=child.snapshot_id,
            client_id=profile.client_id,
            display_name=updates.get("display_name", profile.display_name),
            region=updates.get("region", profile.region),
            segment=updates.get("segment", profile.segment),
            city=updates.get("city", profile.city),
            activity_type=updates.get("activity_type", profile.activity_type),
            employee_count=updates.get("employee_count", profile.employee_count),
            attributes_json=attributes,
        )
        session.add(new_profile)
        session.flush()
        observation = None
        if plan_item:
            observation = SourceObservation(
                source_id=source.source_id,
                data_mode=source.data_mode,
                locator=f"delta:{filename or 'upload'}:row:{plan_item['row_number']}",
                observed_at=now,
                as_of_date=target_date,
                source_sha256=content_hash,
                metadata_json={"source_client_id": source_client_id, "row_number": plan_item["row_number"]},
            )
            session.add(observation)
            session.flush()
        state_by_product: dict[str, ClientProductState] = {}
        for old_state in old_states:
            product = next((item for item in products.values() if item.product_id == old_state.product_id), None)
            code = product.code if product else None
            new_state = ClientProductState(
                profile_id=new_profile.profile_id,
                product_id=old_state.product_id,
                is_present=old_state.is_present,
                connected_at=old_state.connected_at,
                disconnected_at=old_state.disconnected_at,
                source_observation_id=old_state.source_observation_id,
                data_mode=old_state.data_mode,
            )
            if plan_item and code in plan_item["state_updates"]:
                update = plan_item["state_updates"][code]
                new_state.is_present = None if update["state"] == "unknown" else update["state"] == "present"
                new_state.connected_at = update["connected_at"]
                new_state.disconnected_at = update["disconnected_at"]
                new_state.source_observation_id = observation.observation_id
                new_state.data_mode = source.data_mode
            session.add(new_state)
            if code:
                state_by_product[code] = new_state
        for code, update in (plan_item["state_updates"].items() if plan_item else []):
            if code in state_by_product:
                continue
            product = products_by_code.get(code)
            if product is None:
                continue
            session.add(ClientProductState(
                profile_id=new_profile.profile_id,
                product_id=product.product_id,
                is_present=None if update["state"] == "unknown" else update["state"] == "present",
                connected_at=update["connected_at"],
                disconnected_at=update["disconnected_at"],
                source_observation_id=observation.observation_id,
                data_mode=source.data_mode,
            ))
        changed_fields = {change["field"] for change in plan_item["changes"]} if plan_item else set()
        for evidence in old_evidence:
            evidence_field = "display_name" if evidence.evidence_kind == "client_name" else evidence.evidence_kind
            if evidence_field in changed_fields:
                continue
            session.add(
                EvidenceItem(
                    profile_id=new_profile.profile_id,
                    source_observation_id=evidence.source_observation_id,
                    data_mode=evidence.data_mode,
                    evidence_kind=evidence.evidence_kind,
                    exact_excerpt=evidence.exact_excerpt,
                    locator=evidence.locator,
                    as_of_date=evidence.as_of_date,
                    observed_at=evidence.observed_at,
                    link_status=evidence.link_status,
                    link_basis=evidence.link_basis,
                    excerpt_sha256=evidence.excerpt_sha256,
                    metadata_json=evidence.metadata_json or {},
                )
            )
        if plan_item and observation:
            for change in plan_item["changes"]:
                raw_value = change.get("raw_value")
                if raw_value is None or raw_value == "":
                    continue
                field = change["field"]
                evidence_kind = "client_name" if field == "display_name" else field
                excerpt = str(raw_value)
                session.add(
                    EvidenceItem(
                        profile_id=new_profile.profile_id,
                        source_observation_id=observation.observation_id,
                        data_mode=source.data_mode,
                        evidence_kind=evidence_kind,
                        exact_excerpt=excerpt,
                        locator=f"delta:{filename or 'upload'}:row:{plan_item['row_number']}:{field}",
                        as_of_date=target_date,
                        observed_at=now,
                        link_status="verified",
                        link_basis="confirmed delta upload",
                        excerpt_sha256=hashlib.sha256(excerpt.encode("utf-8")).hexdigest(),
                        metadata_json={"fact_value": raw_value},
                    )
                )

    if plan["new_rows"]:
        new_rows = [row for row, _ in plan["new_rows"]]
        new_row_numbers = [number for _, number in plan["new_rows"]]
        _create_profiles_from_rows(
            session,
            snapshot=child,
            source=source,
            rows=new_rows,
            row_numbers=new_row_numbers,
            field_sources=(preview.preview_json or {}).get("field_sources") and [
                (preview.preview_json or {}).get("field_sources")[i]
                for i, row in enumerate((preview.preview_json or {}).get("rows") or [])
                if str(row.get("source_client_id") or "").strip().casefold() not in {key.casefold() for key in profiles_by_source}
            ] or None,
            column_mapping=column_mapping,
            products=products,
            snapshot_date=target_date,
        )

    mark_preview_confirmed(session, preview, now=now)
    session.flush()
    record_event(
        session,
        operation_id=operation_id,
        previous_event_id=started_event_id,
        event_type=event_type,
        phase="succeeded",
        demo_role=demo_role,
        snapshot_ids=[original.snapshot_id, child.snapshot_id],
        snapshot_versions=[
            {"snapshot_id": str(original.snapshot_id), "version": original.version, "snapshot_date": original.snapshot_date.isoformat()},
            {"snapshot_id": str(child.snapshot_id), "version": version, "snapshot_date": target_date.isoformat()},
        ],
        import_report_id=report.import_report_id,
        outcome_code="SNAPSHOT_DELTA_CREATED",
        parameters={
            "data_mode": "synthetic",
            "snapshot_id": child.snapshot_id,
            "snapshot_version": version,
            "changes_count": plan["changes_count"],
            "new_clients": len(plan["new_rows"]),
            "idempotency_key_hash": key_hash,
            "request_hash": request_hash,
        },
    )
    session.commit()
    return serialize_snapshot(child)
