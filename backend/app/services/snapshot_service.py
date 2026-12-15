"""Immutable snapshot confirmation, revision, and request idempotency."""

import hashlib
import json
import re
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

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
    SystemEvent,
)
from app.services.event_service import record_event
from app.services.product_catalog import ensure_product_catalog, load_product_catalog, resolve_catalog_product
from app.services.import_preview_service import (
    ImportPreviewExpired,
    ImportPreviewNotFound,
    mark_preview_confirmed,
)


class SnapshotOperationError(ValueError):
    """A confirmation or revision cannot be applied as requested."""

    def __init__(self, code: str, message: str, status_code: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


def request_fingerprint(value: dict[str, Any]) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def idempotency_key_fingerprint(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def lookup_idempotent_event(
    session: Session,
    *,
    event_type: str,
    key_hash: str,
    request_hash: str,
) -> SystemEvent | None:
    events = session.scalars(
        select(SystemEvent)
        .where(
            SystemEvent.event_type == event_type,
            SystemEvent.phase == "succeeded",
            SystemEvent.parameters_json["idempotency_key_hash"].as_string() == key_hash,
        )
        .order_by(SystemEvent.occurred_at.desc())
    )
    for event in events:
        parameters = event.parameters_json or {}
        if parameters.get("request_hash") != request_hash:
            raise SnapshotOperationError(
                "IDEMPOTENCY_KEY_REUSED",
                "Idempotency-Key was already used with a different request",
            )
        return event
    return None


def snapshot_from_idempotent_event(session: Session, event: SystemEvent, *, child: bool = False) -> dict[str, object]:
    if not event.snapshot_ids:
        raise SnapshotOperationError("IDEMPOTENCY_RESULT_MISSING", "Saved result is unavailable", 500)
    snapshot_id = event.snapshot_ids[-1] if child else event.snapshot_ids[0]
    snapshot = session.get(DataSnapshot, UUID(str(snapshot_id)))
    if snapshot is None:
        raise SnapshotOperationError("IDEMPOTENCY_RESULT_MISSING", "Saved result is unavailable", 500)
    return serialize_snapshot(snapshot)


def confirm_import_snapshot(
    session: Session,
    *,
    preview_id: UUID,
    column_mapping: dict[str, str],
    snapshot_date: date,
    accepted_warnings: list[str],
    demo_role: str,
    idempotency_key: str,
    operation_id: UUID,
    started_event_id: UUID,
) -> dict[str, object]:
    event_type = "snapshots.confirm"
    request_data = {
        "preview_id": str(preview_id),
        "column_mapping": column_mapping,
        "snapshot_date": snapshot_date.isoformat(),
        "accepted_warnings": sorted(set(accepted_warnings)),
        "demo_role": demo_role,
    }
    request_hash = request_fingerprint(request_data)
    key_hash = idempotency_key_fingerprint(idempotency_key)
    previous = lookup_idempotent_event(session, event_type=event_type, key_hash=key_hash, request_hash=request_hash)
    if previous is not None:
        return snapshot_from_idempotent_event(session, previous)

    preview = session.scalar(select(ImportPreview).where(ImportPreview.preview_id == preview_id).with_for_update())
    if preview is None:
        raise ImportPreviewNotFound("Import preview was not found")
    now = datetime.now(UTC)
    if _as_utc(preview.expires_at) <= now:
        raise ImportPreviewExpired("Import preview has expired")
    if preview.confirmed_at is not None:
        previous = lookup_idempotent_event(session, event_type=event_type, key_hash=key_hash, request_hash=request_hash)
        if previous is not None:
            return snapshot_from_idempotent_event(session, previous)
        raise SnapshotOperationError("PREVIEW_ALREADY_CONFIRMED", "This preview has already created a snapshot")
    if preview.issue_summary.get("blocking"):
        raise SnapshotOperationError("IMPORT_HAS_BLOCKING_ERRORS", "Blocking import issues must be corrected first", 422)
    if column_mapping != preview.preview_json.get("selected_mapping"):
        raise SnapshotOperationError("COLUMN_MAPPING_MISMATCH", "Confirm the column mapping shown by this preview", 422)
    warning_codes = set(preview.issue_summary.get("warnings", []))
    if not warning_codes.issubset(set(accepted_warnings)) or set(accepted_warnings) - warning_codes:
        raise SnapshotOperationError("WARNINGS_NOT_ACCEPTED", "All import warnings must be explicitly accepted", 422)
    suggested_date = preview.preview_json.get("suggested_snapshot_date")
    if suggested_date and date.fromisoformat(suggested_date) != snapshot_date:
        raise SnapshotOperationError("SNAPSHOT_DATE_MISMATCH", "Confirmed date must match the single date in the file", 422)

    version = (session.scalar(select(func.max(DataSnapshot.version)).where(DataSnapshot.snapshot_date == snapshot_date)) or 0) + 1
    snapshot_data = preview.preview_json
    content_hash = preview.upload_sha256
    change_set = {"changed_entities": [], "accepted_warnings": sorted(warning_codes)}
    is_document = snapshot_data.get("extraction_method") == "document"
    if is_document:
        change_set["document_extraction"] = {
            "provenance": snapshot_data["extraction_provenance"],
            "snapshot_date_sources": snapshot_data["snapshot_date_sources"],
        }
    report = ImportReport(
        preview_id=preview.preview_id,
        counts={"rows": snapshot_data["row_count"], "warnings": len(warning_codes)},
        accepted_warnings=sorted(warning_codes),
        issues=preview.issue_summary.get("issues", []),
        completed_at=now,
    )
    session.add(report)
    session.flush()
    snapshot = DataSnapshot(
        snapshot_date=snapshot_date,
        version=version,
        package_id=None,
        import_report_id=report.import_report_id,
        source_kind="confirmed_upload",
        source_filename=_safe_filename(snapshot_data.get("filename")),
        content_sha256=content_hash,
        confirmed_by_demo_role=demo_role,
        confirmed_at=now,
        change_set_json=change_set,
    )
    session.add(snapshot)
    session.flush()
    report.snapshot_id = snapshot.snapshot_id
    source = DataSource(
        data_mode="upload" if is_document else "synthetic",
        source_name="Confirmed document upload" if is_document else "Confirmed synthetic upload",
        source_sha256=content_hash,
        metadata_json={"snapshot_id": str(snapshot.snapshot_id)},
    )
    session.add(source)
    session.flush()
    products = _ensure_nbs_products(session)
    profiles = _create_profiles_from_rows(
        session,
        snapshot=snapshot,
        source=source,
        rows=snapshot_data.get("rows", []),
        row_numbers=snapshot_data.get("row_numbers", []),
        field_sources=snapshot_data.get("field_sources"),
        column_mapping=column_mapping,
        products=products,
        snapshot_date=snapshot_date,
    )
    for product in products.values():
        session.add(ProductSnapshotState(snapshot_id=snapshot.snapshot_id, product_id=product.product_id, source_status="catalogued"))
    report.counts = {**report.counts, "profiles": profiles}
    mark_preview_confirmed(session, preview, now=now)
    session.flush()
    record_event(
        session,
        operation_id=operation_id,
        previous_event_id=started_event_id,
        event_type=event_type,
        phase="succeeded",
        demo_role=demo_role,
        snapshot_ids=[snapshot.snapshot_id],
        snapshot_versions=[{"snapshot_id": str(snapshot.snapshot_id), "version": version, "snapshot_date": snapshot_date.isoformat()}],
        import_report_id=report.import_report_id,
        outcome_code="SNAPSHOT_CREATED",
        parameters={
            "data_mode": "synthetic",
            "snapshot_id": snapshot.snapshot_id,
            "snapshot_version": version,
            "idempotency_key_hash": key_hash,
            "request_hash": request_hash,
        },
    )
    session.commit()
    return serialize_snapshot(snapshot)


def create_snapshot_revision(
    session: Session,
    *,
    source_snapshot_id: UUID,
    expected_source_version: int,
    changes: list[dict[str, Any]],
    demo_role: str,
    idempotency_key: str,
    operation_id: UUID,
    started_event_id: UUID,
    origin: str = "manual",
) -> dict[str, object]:
    event_type = "snapshots.revision"
    request_data = {
        "snapshot_id": str(source_snapshot_id),
        "expected_source_version": expected_source_version,
        "changes": changes,
        "demo_role": demo_role,
        "origin": origin,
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
        raise SnapshotOperationError("SNAPSHOT_VERSION_CONFLICT", "Source snapshot version has changed")
    if not changes:
        raise SnapshotOperationError("REVISION_EMPTY", "At least one correction is required", 422)
    profiles = list(session.scalars(select(ClientSnapshotProfile).where(ClientSnapshotProfile.snapshot_id == original.snapshot_id)))
    by_source_id = {
        client.source_client_id: profile
        for profile in profiles
        if (client := session.get(SyntheticClient, profile.client_id)) is not None
    }
    normalized_changes: dict[tuple[str, str], Any] = {}
    for change in changes:
        source_client_id = change.get("source_client_id")
        field = change.get("field")
        if source_client_id not in by_source_id:
            raise SnapshotOperationError("CLIENT_NOT_IN_SNAPSHOT", "A corrected client is not in the source snapshot", 422)
        if field not in {
            "display_name", "region", "segment", "city", "activity_type", "employee_count",
            "dms_state", "ns_state", "dms_connected_at", "dms_disconnected_at",
            "ns_connected_at", "ns_disconnected_at", "note",
        }:
            raise SnapshotOperationError("REVISION_FIELD_NOT_ALLOWED", "This field cannot be corrected", 422)
        key = (source_client_id, field)
        if key in normalized_changes:
            raise SnapshotOperationError("REVISION_FIELD_DUPLICATED", "A field can appear once in a correction batch", 422)
        value = change.get("value")
        if field == "display_name" and not value:
            raise SnapshotOperationError("CLIENT_NAME_REQUIRED", "Client name cannot be empty", 422)
        if field == "employee_count" and value is not None:
            try:
                if int(value) < 0:
                    raise ValueError
            except (ValueError, TypeError) as exc:
                raise SnapshotOperationError("EMPLOYEE_COUNT_INVALID", "Employee count must be a non-negative integer", 422) from exc
        if field.endswith("_at") and value not in {None, ""}:
            try:
                date.fromisoformat(str(value)[:10])
            except ValueError as exc:
                raise SnapshotOperationError("PRODUCT_STATE_DATE_INVALID", "Product state date must be an ISO date", 422) from exc
        if field in {"dms_state", "ns_state"}:
            _state_value(value)
        if field == "note" and value is not None and len(str(value)) > 4_000:
            raise SnapshotOperationError("NOTE_TOO_LONG", "Note must not exceed 4,000 characters", 422)
        normalized_changes[key] = change.get("value")

    date_value = original.snapshot_date
    version = (session.scalar(select(func.max(DataSnapshot.version)).where(DataSnapshot.snapshot_date == date_value)) or 0) + 1
    now = datetime.now(UTC)
    child_hash = request_fingerprint({"parent": original.content_sha256, "changes": changes})
    child = DataSnapshot(
        snapshot_date=date_value,
        version=version,
        parent_snapshot_id=original.snapshot_id,
        package_id=original.package_id,
        source_kind="correction_batch",
        source_filename=None,
        content_sha256=child_hash,
        confirmed_by_demo_role=demo_role,
        confirmed_at=now,
        change_set_json={
            "changed_entities": _changed_entities(normalized_changes),
            "parent_version": original.version,
            "origin": origin,
        },
    )
    session.add(child)
    session.flush()
    product_by_code = {product.code: product for product in session.scalars(select(Product))}
    product_dms = product_by_code.get("NBS-DMS")
    product_ns = product_by_code.get("NBS-NS")

    source = DataSource(
        data_mode="synthetic",
        source_name=f"Correction batch for snapshot {original.snapshot_id}",
        source_sha256=child_hash,
        metadata_json={"parent_snapshot_id": str(original.snapshot_id)},
    )
    session.add(source)
    session.flush()
    changed_client_ids = sorted({source_client_id for source_client_id, _ in normalized_changes})
    observation_by_client: dict[str, SourceObservation] = {}
    for source_client_id in changed_client_ids:
        observation = SourceObservation(
            source_id=source.source_id,
            data_mode="synthetic",
            locator=f"correction:{source_client_id}",
            observed_at=now,
            as_of_date=date_value,
            source_sha256=child_hash,
            metadata_json={"source_client_id": source_client_id},
        )
        session.add(observation)
        session.flush()
        observation_by_client[source_client_id] = observation
    profiles_by_source: dict[str, ClientSnapshotProfile] = {}
    for profile in profiles:
        client = session.get(SyntheticClient, profile.client_id)
        old_evidence = list(session.scalars(select(EvidenceItem).where(EvidenceItem.profile_id == profile.profile_id)))
        old_note_text = next((item.exact_excerpt for item in old_evidence if item.evidence_kind == "note"), "")
        attributes = dict(profile.attributes_json or {})
        if (client.source_client_id, "note") in normalized_changes:
            old_note_tokens = set(_bank_context_from_note(old_note_text))
            new_note_tokens = _bank_context_from_note(normalized_changes[(client.source_client_id, "note")])
            current_tokens = list(attributes.get("bank_product_context", []))
            updated_tokens = [token for token in current_tokens if token not in old_note_tokens]
            for token in new_note_tokens:
                if token not in updated_tokens:
                    updated_tokens.append(token)
            if updated_tokens:
                attributes["bank_product_context"] = updated_tokens
            else:
                attributes.pop("bank_product_context", None)
        new_profile = ClientSnapshotProfile(
            snapshot_id=child.snapshot_id,
            client_id=profile.client_id,
            display_name=profile.display_name,
            region=profile.region,
            segment=profile.segment,
            city=profile.city,
            activity_type=profile.activity_type,
            employee_count=profile.employee_count,
            attributes_json=attributes,
        )
        session.add(new_profile)
        session.flush()
        profiles_by_source[client.source_client_id] = new_profile
        for field in ("display_name", "region", "segment", "city", "activity_type", "employee_count"):
            if (client.source_client_id, field) in normalized_changes:
                setattr(new_profile, field, _coerce_profile_value(field, normalized_changes[(client.source_client_id, field)]))
        old_states = list(session.scalars(select(ClientProductState).where(ClientProductState.profile_id == profile.profile_id)))
        state_by_product = {}
        for old_state in old_states:
            new_state = ClientProductState(
                profile_id=new_profile.profile_id,
                product_id=old_state.product_id,
                is_present=old_state.is_present,
                connected_at=old_state.connected_at,
                disconnected_at=old_state.disconnected_at,
                source_observation_id=old_state.source_observation_id,
                data_mode=old_state.data_mode,
            )
            session.add(new_state)
            state_by_product[old_state.product_id] = new_state
        for state_field, product in (("dms_state", product_dms), ("ns_state", product_ns)):
            if product is None or (client.source_client_id, state_field) not in normalized_changes:
                continue
            raw_state = str(normalized_changes[(client.source_client_id, state_field)])
            state_value = _state_value(raw_state)
            state = state_by_product.get(product.product_id)
            if state is None:
                state = ClientProductState(profile_id=new_profile.profile_id, product_id=product.product_id, data_mode="synthetic")
                session.add(state)
                state_by_product[product.product_id] = state
            state.is_present = state_value
            prefix = state_field.removesuffix("_state")
            connected_field = (client.source_client_id, f"{prefix}_connected_at")
            disconnected_field = (client.source_client_id, f"{prefix}_disconnected_at")
            new_connected = _date_value(normalized_changes[connected_field]) if connected_field in normalized_changes else state.connected_at
            new_disconnected = _date_value(normalized_changes[disconnected_field]) if disconnected_field in normalized_changes else state.disconnected_at
            if raw_state == "disconnected" and new_disconnected is None:
                raise SnapshotOperationError(
                    "DISCONNECTION_DATE_REQUIRED",
                    "A disconnected product state requires its disconnection date",
                    422,
                )
            if new_connected and new_disconnected and new_disconnected < new_connected:
                raise SnapshotOperationError(
                    "DISCONNECTION_BEFORE_CONNECTION",
                    "Disconnection date cannot precede connection date",
                    422,
                )
            if raw_state == "present":
                state.connected_at = new_connected
                state.disconnected_at = None
            elif raw_state == "disconnected":
                state.connected_at = new_connected
                state.disconnected_at = new_disconnected
            else:
                state.connected_at = None
                state.disconnected_at = None
            state.source_observation_id = observation_by_client[client.source_client_id].observation_id
            state.data_mode = "synthetic"
        for state_field, product in (("dms_connected_at", product_dms), ("dms_disconnected_at", product_dms), ("ns_connected_at", product_ns), ("ns_disconnected_at", product_ns)):
            if product is None or (client.source_client_id, state_field) not in normalized_changes:
                continue
            state = state_by_product.get(product.product_id)
            if state is None:
                state = ClientProductState(profile_id=new_profile.profile_id, product_id=product.product_id, data_mode="synthetic")
                session.add(state)
                state_by_product[product.product_id] = state
            prefix, date_field = state_field.split("_", 1)
            date_value_change = _date_value(normalized_changes[(client.source_client_id, state_field)])
            if date_field == "connected_at":
                state.connected_at = date_value_change
            else:
                state.disconnected_at = date_value_change
            if state.disconnected_at and state.connected_at and state.disconnected_at < state.connected_at:
                raise SnapshotOperationError("DISCONNECTION_BEFORE_CONNECTION", "Disconnection date cannot precede connection date", 422)
            if state.disconnected_at:
                state.is_present = False
            state.source_observation_id = observation_by_client[client.source_client_id].observation_id
            state.data_mode = "synthetic"
        for evidence in old_evidence:
            field = "display_name" if evidence.evidence_kind == "client_name" else evidence.evidence_kind
            if (client.source_client_id, field) in normalized_changes:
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
    old_product_states = session.scalars(select(ProductSnapshotState).where(ProductSnapshotState.snapshot_id == original.snapshot_id))
    for state in old_product_states:
        session.add(ProductSnapshotState(snapshot_id=child.snapshot_id, product_id=state.product_id, source_status=state.source_status))

    for (source_client_id, field), value in normalized_changes.items():
        if value is None or value == "":
            continue
        observation = observation_by_client[source_client_id]
        evidence_kind = "client_name" if field == "display_name" else field
        fact_value: Any = _optional_int(value) if field == "employee_count" else str(value)
        excerpt = str(fact_value)
        session.add(
            EvidenceItem(
                profile_id=profiles_by_source[source_client_id].profile_id,
                source_observation_id=observation.observation_id,
                data_mode="synthetic",
                evidence_kind=evidence_kind,
                exact_excerpt=excerpt,
                locator=f"correction:{source_client_id}:{field}",
                as_of_date=date_value,
                observed_at=now,
                link_status="verified",
                link_basis="confirmed synthetic correction",
                excerpt_sha256=hashlib.sha256(excerpt.encode("utf-8")).hexdigest(),
                metadata_json={"fact_value": fact_value},
            )
        )
    child.change_set_json["changed_entities"] = _changed_entities(normalized_changes)
    session.add(child)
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
            {"snapshot_id": str(original.snapshot_id), "version": original.version, "snapshot_date": date_value.isoformat()},
            {"snapshot_id": str(child.snapshot_id), "version": version, "snapshot_date": date_value.isoformat()},
        ],
        outcome_code="SNAPSHOT_REVISION_CREATED",
        parameters={
            "data_mode": "synthetic",
            "snapshot_id": child.snapshot_id,
            "snapshot_version": version,
            "selected_fields": sorted({field for _, field in normalized_changes}),
            "idempotency_key_hash": key_hash,
            "request_hash": request_hash,
        },
    )
    session.commit()
    return serialize_snapshot(child)


def serialize_snapshot(snapshot: DataSnapshot) -> dict[str, object]:
    return {
        "snapshot_id": str(snapshot.snapshot_id),
        "snapshot_date": snapshot.snapshot_date.isoformat(),
        "version": snapshot.version,
        "parent_snapshot_id": str(snapshot.parent_snapshot_id) if snapshot.parent_snapshot_id else None,
        "parent_version": (snapshot.change_set_json or {}).get("parent_version"),
        "confirmed_by_demo_role": snapshot.confirmed_by_demo_role,
        "confirmed_at": _as_utc(snapshot.confirmed_at).isoformat() if snapshot.confirmed_at else None,
        "content_sha256": snapshot.content_sha256,
        "import_report_id": str(snapshot.import_report_id) if snapshot.import_report_id else None,
        "changed_entities": (snapshot.change_set_json or {}).get("changed_entities", []),
    }


def _create_profiles_from_rows(
    session: Session,
    *,
    snapshot: DataSnapshot,
    source: DataSource,
    rows: list[dict[str, Any]],
    row_numbers: list[int],
    products: dict[str, Product],
    snapshot_date: date,
    field_sources: list[dict[str, Any]] | None = None,
    column_mapping: dict[str, str] | None = None,
) -> int:
    for index, row in enumerate(rows):
        source_client_id = row["source_client_id"]
        client = session.scalar(select(SyntheticClient).where(SyntheticClient.source_client_id == source_client_id))
        inn = row.get("inn")
        if client is None:
            client = SyntheticClient(source_client_id=source_client_id, inn=inn)
            session.add(client)
            session.flush()
        elif inn and client.inn and client.inn != inn:
            raise SnapshotOperationError("CLIENT_INN_MISMATCH", "Client INN cannot change across snapshots", 422)
        elif inn and not client.inn:
            client.inn = inn
        attributes: dict[str, Any] = {
            key: value
            for key, value in {
                "is_active": _optional_bool(row.get("is_active")),
                "holding_flag": _optional_bool(row.get("holding_flag")),
            }.items()
            if value is not None
        }
        context_tokens = _parse_bank_product_context(row.get("bank_product_context"))
        for token in _bank_context_from_note(row.get("note")):
            if token not in context_tokens:
                context_tokens.append(token)
        if context_tokens:
            attributes["bank_product_context"] = context_tokens
        profile = ClientSnapshotProfile(
            snapshot_id=snapshot.snapshot_id,
            client_id=client.client_id,
            display_name=row["client_name"],
            region=row.get("region"),
            segment=row.get("segment"),
            city=row.get("city"),
            activity_type=row.get("activity_type"),
            employee_count=_optional_int(row.get("employee_count")),
            attributes_json=attributes,
        )
        session.add(profile)
        session.flush()
        row_locator = f"row:{row_numbers[index] if index < len(row_numbers) else index + 2}"
        row_sources = field_sources[index] if field_sources is not None else {}
        identity_source = row_sources.get("source_client_id", {})
        observation_metadata = {"source_client_id": source_client_id}
        if row_sources:
            observation_metadata["field_sources"] = row_sources
        observation = SourceObservation(
            source_id=source.source_id,
            data_mode=source.data_mode,
            locator=identity_source.get("locator", row_locator),
            observed_at=datetime.now(UTC),
            as_of_date=snapshot_date,
            source_sha256=source.source_sha256,
            excerpt_sha256=identity_source.get("excerpt_sha256"),
            metadata_json=observation_metadata,
        )
        session.add(observation)
        session.flush()
        legacy_products = (("dms_state", "NBS-DMS", "dms"), ("ns_state", "NBS-NS", "ns"))
        persisted_product_codes: set[str] = set()
        for target, code, prefix in legacy_products:
            if target not in row:
                continue
            generic_nbs = resolve_catalog_product("nbs", row.get("nbs_product"), row.get("nbs_subtype"))
            if generic_nbs is not None and generic_nbs["code"] == code:
                continue
            product = products[code]
            raw_state = row.get(target, "unknown") or "unknown"
            is_present = _state_value(raw_state)
            session.add(
                ClientProductState(
                    profile_id=profile.profile_id,
                    product_id=product.product_id,
                    is_present=is_present,
                    connected_at=_date_value(row.get(f"{prefix}_connected_at")),
                    disconnected_at=_date_value(row.get(f"{prefix}_disconnected_at")),
                    source_observation_id=observation.observation_id,
                    data_mode=source.data_mode,
                )
            )
            persisted_product_codes.add(code)
        generic_products = (
            ("nbs_product", "nbs", "nbs_subtype", "nbs_state", None),
            ("bank_product", "bank", None, "bank_product_state", "bank_product_present"),
        )
        for name_field, kind, subtype_field, state_field, fallback_state_field in generic_products:
            raw_name = row.get(name_field)
            if not raw_name:
                continue
            product_data = resolve_catalog_product(
                kind,
                str(raw_name),
                str(row.get(subtype_field) or "") if subtype_field else None,
            )
            if product_data is None:
                raise SnapshotOperationError("PRODUCT_NOT_IN_CATALOG", "Imported product is not in the schema catalog", 422)
            product = products.get(product_data["code"])
            if product is None:
                raise SnapshotOperationError("PRODUCT_NOT_AVAILABLE", "Imported product is unavailable", 422)
            if product.code in persisted_product_codes:
                continue
            raw_state = row.get(state_field)
            if not raw_state and fallback_state_field:
                raw_state = row.get(fallback_state_field)
            if raw_state is None:
                raw_state = "unknown"
            prefix = "nbs" if kind == "nbs" else "bank_product"
            session.add(
                ClientProductState(
                    profile_id=profile.profile_id,
                    product_id=product.product_id,
                    is_present=_state_value(raw_state),
                    connected_at=_date_value(row.get(f"{prefix}_connected_at")) or _date_value(row.get("connected_at")),
                    disconnected_at=_date_value(row.get(f"{prefix}_disconnected_at")) or _date_value(row.get("disconnected_at")),
                    source_observation_id=observation.observation_id,
                    data_mode=source.data_mode,
                )
            )
            persisted_product_codes.add(product.code)
        for field, excerpt in row_sources.items():
            session.add(
                EvidenceItem(
                    profile_id=profile.profile_id,
                    source_observation_id=observation.observation_id,
                    data_mode=source.data_mode,
                    evidence_kind=field,
                    exact_excerpt=excerpt["quote"],
                    locator=excerpt["locator"],
                    as_of_date=snapshot_date,
                    observed_at=observation.observed_at,
                    link_status="verified",
                    link_basis="confirmed document extraction",
                    excerpt_sha256=excerpt["excerpt_sha256"],
                    metadata_json={**excerpt, "value": row[field]},
                )
            )
        evidence_fields = (
            "client_name", "inn", "region", "segment", "city", "activity_type", "employee_count",
            "dms_state", "ns_state", "dms_connected_at", "dms_disconnected_at",
            "ns_connected_at", "ns_disconnected_at", "bank_product_context", "note",
        )
        for field in evidence_fields:
            if field in row_sources:
                continue
            raw_value = row.get(field)
            if raw_value is None or raw_value == "":
                continue
            value: Any = _optional_int(raw_value) if field == "employee_count" else str(raw_value)
            header = (column_mapping or {}).get(field, field)
            quote = str(raw_value) if field == "note" else f"{header}: {raw_value}"
            session.add(
                EvidenceItem(
                    profile_id=profile.profile_id,
                    source_observation_id=observation.observation_id,
                    data_mode=source.data_mode,
                    evidence_kind=field,
                    exact_excerpt=quote,
                    locator=f"{row_locator}:{field}",
                    as_of_date=snapshot_date,
                    observed_at=observation.observed_at,
                    link_status="verified",
                    link_basis="confirmed synthetic row mapping",
                    excerpt_sha256=hashlib.sha256(quote.encode("utf-8")).hexdigest(),
                    metadata_json={"fact_value": value},
                )
            )
    return len(rows)


def _parse_bank_product_context(value: Any) -> list[str]:
    if not value:
        return []
    text = " ".join(str(value).casefold().replace("ё", "е").split())
    matches: list[tuple[int, int, dict[str, Any]]] = []
    catalog = [item for item in load_product_catalog() if item.get("kind") == "bank"]
    for item in catalog:
        labels = (item.get("name", ""), item.get("source_label", ""), *item.get("aliases", []))
        for label in labels:
            key = " ".join(str(label).casefold().replace("ё", "е").split())
            if not key:
                continue
            for match in re.finditer(r"(?<!\w)" + re.escape(key) + r"(?!\w)", text):
                matches.append((match.start(), match.end(), item))
    matches.sort(key=lambda entry: (-(entry[1] - entry[0]), entry[0]))
    selected_spans: list[tuple[int, int]] = []
    tokens: list[str] = []
    for start, end, item in matches:
        if any(start < existing_end and existing_start < end for existing_start, existing_end in selected_spans):
            continue
        selected_spans.append((start, end))
        if item["code"] not in tokens:
            tokens.append(item["code"])
        if item["code"] == "BANK-CONTEXT-SETTLEMENT" and "synthetic-settlement-account" not in tokens:
            tokens.append("synthetic-settlement-account")
    return tokens


_PSB_NAME = re.compile(r"(?<!\w)псб(?!\w)")
_OTHER_BANK_NAME = re.compile(
    r"(?<!\w)(?:сбербанк\w*|сбер\w*|альфа-?банк\w*|альфа\w*|втб|тинькофф\w*|т-?банк\w*|газпромбанк\w*"
    r"|райффайзен\w*|росбанк\w*|совкомбанк\w*|мкб|открыти\w*)(?!\w)"
)


def _bank_context_from_note(value: Any) -> list[str]:
    if not value:
        return []
    normalized = " ".join(str(value).casefold().replace("ё", "е").split())
    patterns = {
        "BANK-PAYROLL": r"(?<!\w)(?:зп|зарплатн\w*\s+проект\w*)(?!\w)",
        "BANK-LEASING": r"(?<!\w)лизинг\w*(?!\w)",
        "BANK-CONTEXT-SETTLEMENT": r"(?<!\w)(?:расч[её]тн\w*\s+сч[её]т\w*|рко|р/с)(?!\w)",
    }
    in_progress = re.compile(r"перевод\w*|планир\w*|открыва\w*|заключа\w*|намерен\w*|хотят")
    negative = re.compile(r"не\s+(?:нужен|нужна|нужно|требуется|планир\w*|использует\w*|перевод\w*)|отказ\w*")
    needs_psb = {"BANK-PAYROLL", "BANK-LEASING"}
    tokens: list[str] = []
    for sentence in re.split(r"(?<=[.!?])\s+|;\s+|\n+", normalized):
        for clause in re.split(r",\s+|\s+[—–]\s+", sentence):
            clause = clause.strip()
            if not clause or negative.search(clause) or in_progress.search(clause):
                continue
            banks = [(match.start(), match.end(), "psb") for match in _PSB_NAME.finditer(clause)]
            banks.extend((match.start(), match.end(), "other") for match in _OTHER_BANK_NAME.finditer(clause))
            for code, pattern in patterns.items():
                for match in re.finditer(pattern, clause):
                    if code in tokens:
                        break
                    center = (match.start() + match.end()) / 2
                    nearest = min(banks, key=lambda bank: abs((bank[0] + bank[1]) / 2 - center), default=None)
                    if nearest is not None and nearest[2] != "psb":
                        continue
                    if code in needs_psb and nearest is None:
                        continue
                    tokens.append(code)
                    break
    return tokens


def _ensure_nbs_products(session: Session) -> dict[str, Product]:
    return ensure_product_catalog(session)


def _state_value(value: Any) -> bool | None:
    if value in {"present", True}:
        return True
    if value in {"absent", "disconnected", False}:
        return False
    if value in {"unknown", None}:
        return None
    raise SnapshotOperationError("PRODUCT_STATE_INVALID", "Product state must be present, absent, disconnected, or unknown", 422)


def _optional_int(value: Any) -> int | None:
    if value in {None, ""}:
        return None
    return int(value)


def _optional_bool(value: Any) -> bool | None:
    if value in {None, ""}:
        return None
    if isinstance(value, bool):
        return value
    normalized = str(value).strip().casefold().replace("ё", "е")
    if normalized in {"true", "1", "да", "yes", "active", "активный", "активна"}:
        return True
    if normalized in {"false", "0", "нет", "no", "inactive", "неактивный", "не активный", "не активна"}:
        return False
    return None


def _date_value(value: Any) -> date | None:
    if value in {None, ""}:
        return None
    return date.fromisoformat(str(value)[:10])


def _coerce_profile_value(field: str, value: Any) -> Any:
    if field == "employee_count":
        return _optional_int(value)
    if value is None:
        return None
    return str(value)


def _changed_entities(changes: dict[tuple[str, str], Any]) -> list[dict[str, object]]:
    grouped: dict[str, list[str]] = {}
    for (client_id, field) in changes:
        grouped.setdefault(client_id, []).append(field)
    return [{"source_client_id": client_id, "fields": sorted(fields)} for client_id, fields in sorted(grouped.items())]


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _safe_filename(value: Any) -> str | None:
    """Return a filename basename only; never persist paths supplied by a client."""
    return Path(str(value).replace("\\", "/")).name[:255] if value else None
