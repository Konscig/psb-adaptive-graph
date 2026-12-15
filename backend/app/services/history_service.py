"""Git-flow style snapshot history, field-level diffs, and rollback transactions."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.persistence.models import (
    ClientProductState,
    ClientSnapshotProfile,
    DataSnapshot,
    EvidenceItem,
    Product,
    ProductSnapshotState,
    SyntheticClient,
)
from app.services.event_service import record_event
from app.services.snapshot_service import (
    SnapshotOperationError,
    _as_utc,
    idempotency_key_fingerprint,
    lookup_idempotent_event,
    request_fingerprint,
    serialize_snapshot,
    snapshot_from_idempotent_event,
)

_FIELD_LABELS = {
    "display_name": "Название организации",
    "inn": "ИНН",
    "region": "Региональный центр",
    "segment": "Сегмент",
    "city": "Город",
    "activity_type": "Вид деятельности",
    "employee_count": "Численность",
    "is_active": "Активность клиента",
    "holding_flag": "Флаг холдинга",
    "note": "Заметка менеджера",
    "bank_product_context": "Банковский контекст",
}
_FIELD_ORDER = list(_FIELD_LABELS)
_SOURCE_KIND_LABELS = {
    "seed_package": "Демо-набор",
    "confirmed_upload": "Импорт файла",
    "correction_batch": "Транзакция изменения",
    "delta_upload": "Delta-обновление",
    "rollback": "Откат версии",
}
_STATE_LABELS = {
    "present": "Подключён",
    "absent": "Не подключён",
    "disconnected": "Отключён",
    "unknown": "Статус не указан",
}


def _transaction_type(snapshot: DataSnapshot) -> str:
    change_set = snapshot.change_set_json or {}
    if snapshot.source_kind == "correction_batch" and change_set.get("origin") == "card_edit":
        return "card_edit"
    return snapshot.source_kind


def _transaction_label(snapshot: DataSnapshot) -> str:
    transaction_type = _transaction_type(snapshot)
    if transaction_type == "card_edit":
        return "Изменение из карточки"
    return _SOURCE_KIND_LABELS.get(snapshot.source_kind, snapshot.source_kind)


def _product_token_map(products: list[Product]) -> dict[str, str]:
    tokens: dict[str, str] = {}
    for product in products:
        names = {product.code, str(product.product_id), product.name}
        aliases = (product.metadata_json or {}).get("context_aliases", [])
        if isinstance(aliases, list):
            names.update(str(alias) for alias in aliases)
        if product.code == "BANK-CONTEXT-SETTLEMENT":
            names.add("synthetic-settlement-account")
        for name in names:
            tokens[name] = product.name
            tokens[name.casefold()] = product.name
    return tokens


def _state_name(is_present: bool | None, disconnected_at: Any) -> str:
    if disconnected_at is not None:
        return "disconnected"
    if is_present is None:
        return "unknown"
    return "present" if is_present else "absent"


def _load_snapshot_maps(session: Session, snapshot_ids: list[UUID]) -> dict[UUID, dict[str, dict[str, Any]]]:
    if not snapshot_ids:
        return {}
    products = list(session.scalars(select(Product)))
    products_by_id = {product.product_id: product for product in products}
    token_map = _product_token_map(products)
    rows = session.execute(
        select(ClientSnapshotProfile, SyntheticClient)
        .join(SyntheticClient, SyntheticClient.client_id == ClientSnapshotProfile.client_id)
        .where(ClientSnapshotProfile.snapshot_id.in_(snapshot_ids))
    ).all()
    profiles_by_snapshot: dict[UUID, list[tuple[ClientSnapshotProfile, SyntheticClient]]] = defaultdict(list)
    profile_ids: list[UUID] = []
    for profile, client in rows:
        profiles_by_snapshot[profile.snapshot_id].append((profile, client))
        profile_ids.append(profile.profile_id)

    states_by_profile: dict[UUID, list[tuple[Any, ClientProductState]]] = defaultdict(list)
    if profile_ids:
        state_rows = session.execute(
            select(ClientProductState, ClientSnapshotProfile.snapshot_id)
            .join(ClientSnapshotProfile, ClientSnapshotProfile.profile_id == ClientProductState.profile_id)
            .where(ClientSnapshotProfile.snapshot_id.in_(snapshot_ids))
        ).all()
        for state, _ in state_rows:
            states_by_profile[state.profile_id].append((_, state))
        notes: dict[UUID, str] = {}
        note_rows = session.execute(
            select(EvidenceItem.profile_id, EvidenceItem.exact_excerpt)
            .where(EvidenceItem.profile_id.in_(profile_ids), EvidenceItem.evidence_kind == "note", EvidenceItem.link_status == "verified")
            .order_by(EvidenceItem.observed_at.asc(), EvidenceItem.evidence_id.asc())
        ).all()
        for profile_id, excerpt in note_rows:
            notes[profile_id] = excerpt or ""
    else:
        notes = {}

    result: dict[UUID, dict[str, dict[str, Any]]] = {}
    for snapshot_id in snapshot_ids:
        clients: dict[str, dict[str, Any]] = {}
        for profile, client in profiles_by_snapshot.get(snapshot_id, []):
            attributes = profile.attributes_json or {}
            product_states: dict[str, dict[str, Any]] = {}
            for _, state in states_by_profile.get(profile.profile_id, []):
                product = products_by_id.get(state.product_id)
                if product is None:
                    continue
                product_states[product.code] = {
                    "name": product.name,
                    "state": _state_name(state.is_present, state.disconnected_at),
                    "connected_at": state.connected_at.isoformat() if state.connected_at else None,
                    "disconnected_at": state.disconnected_at.isoformat() if state.disconnected_at else None,
                    "exists": True,
                }
            context_tokens = attributes.get("bank_product_context", [])
            if not isinstance(context_tokens, list):
                context_tokens = []
            clients[client.source_client_id] = {
                "client_id": str(client.client_id),
                "fields": {
                    "display_name": profile.display_name,
                    "inn": client.inn,
                    "region": profile.region,
                    "segment": profile.segment,
                    "city": profile.city,
                    "activity_type": profile.activity_type,
                    "employee_count": profile.employee_count,
                    "is_active": attributes.get("is_active") if isinstance(attributes.get("is_active"), bool) else None,
                    "holding_flag": attributes.get("holding_flag") if isinstance(attributes.get("holding_flag"), bool) else None,
                    "note": notes.get(profile.profile_id) or None,
                    "bank_product_context": sorted(str(token) for token in context_tokens),
                },
                "products": product_states,
            }
        result[snapshot_id] = clients
    result["_token_map"] = token_map  # type: ignore[assignment]
    return result


def _format_field(field: str, value: Any, token_map: dict[str, str]) -> str:
    if value in (None, ""):
        return ""
    if field in {"is_active", "holding_flag"}:
        return "Да" if value else "Нет"
    if field == "bank_product_context":
        if not isinstance(value, list) or not value:
            return ""
        return ", ".join(dict.fromkeys(token_map.get(str(token), str(token)) for token in value))
    if field == "employee_count":
        return str(value)
    return str(value)


def _format_product_state(state: dict[str, Any] | None) -> str:
    if not state:
        return ""
    name = _STATE_LABELS.get(state.get("state", ""), "Статус не указан")
    if state.get("state") == "present" and state.get("connected_at"):
        return f"{name} с {state['connected_at']}"
    if state.get("state") == "disconnected" and state.get("disconnected_at"):
        return f"{name} с {state['disconnected_at']}"
    return name


def _diff_clients(
    previous: dict[str, dict[str, Any]],
    current: dict[str, dict[str, Any]],
    token_map: dict[str, str],
) -> dict[str, Any]:
    loaded: list[dict[str, Any]] = []
    changed: list[dict[str, Any]] = []
    deleted: list[dict[str, Any]] = []
    title = lambda data: str(data["fields"].get("display_name") or "")
    for source_id, data in current.items():
        old = previous.get(source_id)
        if old is None:
            fields: list[str] = []
            for field in _FIELD_ORDER:
                if _format_field(field, data["fields"].get(field), token_map):
                    fields.append(_FIELD_LABELS[field])
            for code, state in data["products"].items():
                if state.get("state") in {"present", "absent", "disconnected"}:
                    fields.append(f"Продукт: {state.get('name', code)}")
            loaded.append({"source_client_id": source_id, "client_name": title(data), "fields": fields})
            continue
        for field in _FIELD_ORDER:
            old_value = old["fields"].get(field)
            new_value = data["fields"].get(field)
            if field == "bank_product_context":
                if sorted(old_value or []) == sorted(new_value or []):
                    continue
            elif old_value == new_value:
                continue
            old_text = _format_field(field, old_value, token_map)
            new_text = _format_field(field, new_value, token_map)
            if old_text == new_text:
                continue
            if old_text and not new_text:
                deleted.append({
                    "source_client_id": source_id, "client_name": title(data),
                    "field": field, "label": _FIELD_LABELS[field], "old_value": old_text,
                })
            else:
                changed.append({
                    "source_client_id": source_id, "client_name": title(data),
                    "field": field, "label": _FIELD_LABELS[field],
                    "old_value": old_text or None, "new_value": new_text or None,
                })
        for code in sorted(set(old["products"]) | set(data["products"])):
            old_state = old["products"].get(code)
            new_state = data["products"].get(code)
            old_text = _format_product_state(old_state)
            new_text = _format_product_state(new_state)
            if old_text == new_text:
                continue
            label = f"Продукт: {(old_state or new_state or {}).get('name', code)}"
            if old_state and not new_state:
                deleted.append({
                    "source_client_id": source_id, "client_name": title(data),
                    "field": f"product:{code}", "label": label, "old_value": old_text,
                })
            else:
                changed.append({
                    "source_client_id": source_id, "client_name": title(data),
                    "field": f"product:{code}", "label": label,
                    "old_value": old_text or None, "new_value": new_text or None,
                })
    for source_id, data in previous.items():
        if source_id in current:
            continue
        deleted.append({
            "source_client_id": source_id, "client_name": title(data),
            "field": "client", "label": "Компания", "old_value": f"{title(data)} ({source_id})",
        })
    loaded_counts = Counter(field for item in loaded for field in item["fields"])
    return {
        "loaded": loaded,
        "loaded_field_counts": [{"label": label, "count": count} for label, count in loaded_counts.most_common()],
        "changed": changed,
        "deleted": deleted,
        "stats": {
            "loaded_clients": len(loaded),
            "changed_fields": len(changed),
            "deleted_fields": len(deleted),
        },
    }


def build_snapshot_history(session: Session) -> dict[str, Any]:
    snapshots = list(session.scalars(select(DataSnapshot).order_by(DataSnapshot.snapshot_date.desc(), DataSnapshot.version.desc())))
    snapshot_ids = [snapshot.snapshot_id for snapshot in snapshots]
    maps = _load_snapshot_maps(session, snapshot_ids)
    token_map = maps.pop("_token_map", {})  # type: ignore[arg-type]
    by_id = {snapshot.snapshot_id: snapshot for snapshot in snapshots}
    max_version_by_date: dict[Any, int] = {}
    for snapshot in snapshots:
        max_version_by_date[snapshot.snapshot_date] = max(max_version_by_date.get(snapshot.snapshot_date, 0), snapshot.version)
    items = []
    for snapshot in snapshots:
        current = maps.get(snapshot.snapshot_id, {})
        parent = by_id.get(snapshot.parent_snapshot_id) if snapshot.parent_snapshot_id else None
        previous = maps.get(parent.snapshot_id, {}) if parent is not None else {}
        diff = _diff_clients(previous, current, token_map)
        change_set = snapshot.change_set_json or {}
        items.append({
            "snapshot_id": str(snapshot.snapshot_id),
            "transaction_id": str(snapshot.snapshot_id),
            "snapshot_date": snapshot.snapshot_date.isoformat(),
            "version": snapshot.version,
            "parent_snapshot_id": str(snapshot.parent_snapshot_id) if snapshot.parent_snapshot_id else None,
            "parent_version": parent.version if parent else change_set.get("parent_version"),
            "source_kind": snapshot.source_kind,
            "transaction_type": _transaction_type(snapshot),
            "transaction_label": _transaction_label(snapshot),
            "source_filename": snapshot.source_filename,
            "confirmed_by_demo_role": snapshot.confirmed_by_demo_role,
            "confirmed_at": _as_utc(snapshot.confirmed_at).isoformat() if snapshot.confirmed_at else None,
            "is_head": snapshot.version == max_version_by_date[snapshot.snapshot_date],
            "is_root": snapshot.parent_snapshot_id is None,
            "profile_count": len(current),
            "stats": {
                **diff["stats"],
                "profiles": len(current),
            },
            "diff": {
                "loaded": diff["loaded"],
                "loaded_field_counts": diff["loaded_field_counts"],
                "changed": diff["changed"],
                "deleted": diff["deleted"],
            },
            "rollback_target_snapshot_id": change_set.get("rollback_target_snapshot_id"),
            "rollback_target_version": change_set.get("rollback_target_version"),
        })
    return {"items": items, "total": len(items)}


def rollback_snapshot(
    session: Session,
    *,
    target_snapshot_id: UUID,
    expected_head_version: int,
    demo_role: str,
    idempotency_key: str,
    operation_id: UUID,
    started_event_id: UUID,
) -> dict[str, object]:
    event_type = "snapshots.rollback"
    request_data = {
        "target_snapshot_id": str(target_snapshot_id),
        "expected_head_version": expected_head_version,
        "demo_role": demo_role,
    }
    request_hash = request_fingerprint(request_data)
    key_hash = idempotency_key_fingerprint(idempotency_key)
    previous = lookup_idempotent_event(session, event_type=event_type, key_hash=key_hash, request_hash=request_hash)
    if previous is not None:
        return snapshot_from_idempotent_event(session, previous, child=True)
    if demo_role != "administrator":
        raise SnapshotOperationError("ADMIN_REQUIRED", "Откат версии доступен только администратору", 403)
    target = session.get(DataSnapshot, target_snapshot_id)
    if target is None:
        raise SnapshotOperationError("SNAPSHOT_NOT_FOUND", "Целевая версия не найдена", 404)
    head = session.scalar(
        select(DataSnapshot)
        .where(DataSnapshot.snapshot_date == target.snapshot_date)
        .order_by(DataSnapshot.version.desc())
        .limit(1)
    )
    if head is None:
        raise SnapshotOperationError("SNAPSHOT_NOT_FOUND", "Версия для отката не найдена", 404)
    if head.version != expected_head_version:
        raise SnapshotOperationError("SNAPSHOT_VERSION_CONFLICT", "Текущая версия среза уже изменилась; обновите историю", 409)
    if target.snapshot_id == head.snapshot_id:
        raise SnapshotOperationError("ROLLBACK_TARGET_IS_HEAD", "Эта версия уже является текущей", 422)

    now = datetime.now(UTC)
    new_version = head.version + 1
    content_hash = request_fingerprint({
        "rollback_target": str(target.snapshot_id),
        "parent": str(head.snapshot_id),
        "parent_hash": head.content_sha256,
    })
    maps = _load_snapshot_maps(session, [head.snapshot_id, target.snapshot_id])
    token_map = maps.pop("_token_map", {})  # type: ignore[arg-type]
    diff = _diff_clients(maps.get(head.snapshot_id, {}), maps.get(target.snapshot_id, {}), token_map)
    fields_by_client: dict[str, list[str]] = defaultdict(list)
    for item in [*diff["changed"], *diff["deleted"]]:
        fields_by_client[item["source_client_id"]].append(item["field"])
    for item in diff["loaded"]:
        fields_by_client[item["source_client_id"]].append("new_client")
    changed_entities = [
        {"source_client_id": client_id, "fields": sorted(set(fields))}
        for client_id, fields in sorted(fields_by_client.items())
    ]
    child = DataSnapshot(
        snapshot_date=target.snapshot_date,
        version=new_version,
        parent_snapshot_id=head.snapshot_id,
        package_id=target.package_id,
        source_kind="rollback",
        source_filename=target.source_filename,
        content_sha256=content_hash,
        confirmed_by_demo_role=demo_role,
        confirmed_at=now,
        change_set_json={
            "parent_version": head.version,
            "origin": "rollback",
            "rollback_target_snapshot_id": str(target.snapshot_id),
            "rollback_target_version": target.version,
            "changed_entities": changed_entities,
        },
    )
    session.add(child)
    session.flush()

    profiles_rows = session.execute(
        select(ClientSnapshotProfile)
        .where(ClientSnapshotProfile.snapshot_id == target.snapshot_id)
        .order_by(ClientSnapshotProfile.profile_id)
    ).scalars().all()
    profile_map: dict[UUID, UUID] = {}
    for profile in profiles_rows:
        new_profile = ClientSnapshotProfile(
            snapshot_id=child.snapshot_id,
            client_id=profile.client_id,
            display_name=profile.display_name,
            region=profile.region,
            segment=profile.segment,
            city=profile.city,
            activity_type=profile.activity_type,
            employee_count=profile.employee_count,
            attributes_json=dict(profile.attributes_json or {}),
        )
        session.add(new_profile)
        session.flush()
        profile_map[profile.profile_id] = new_profile.profile_id
    target_profile_ids = list(profile_map)
    if target_profile_ids:
        for state in session.scalars(select(ClientProductState).where(ClientProductState.profile_id.in_(target_profile_ids))):
            new_state = ClientProductState(
                profile_id=profile_map[state.profile_id],
                product_id=state.product_id,
                is_present=state.is_present,
                connected_at=state.connected_at,
                disconnected_at=state.disconnected_at,
                source_observation_id=state.source_observation_id,
                data_mode=state.data_mode,
            )
            session.add(new_state)
        for evidence in session.scalars(select(EvidenceItem).where(EvidenceItem.profile_id.in_(target_profile_ids))):
            session.add(EvidenceItem(
                profile_id=profile_map[evidence.profile_id],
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
                metadata_json=dict(evidence.metadata_json or {}),
            ))
    product_states = list(session.scalars(select(ProductSnapshotState).where(ProductSnapshotState.snapshot_id == target.snapshot_id)))
    if product_states:
        for state in product_states:
            session.add(ProductSnapshotState(snapshot_id=child.snapshot_id, product_id=state.product_id, source_status=state.source_status))
    else:
        for product in session.scalars(select(Product)):
            session.add(ProductSnapshotState(snapshot_id=child.snapshot_id, product_id=product.product_id, source_status="catalogued"))
    session.flush()
    record_event(
        session,
        operation_id=operation_id,
        previous_event_id=started_event_id,
        event_type=event_type,
        phase="succeeded",
        demo_role=demo_role,
        snapshot_ids=[head.snapshot_id, child.snapshot_id],
        snapshot_versions=[
            {"snapshot_id": str(head.snapshot_id), "version": head.version, "snapshot_date": target.snapshot_date.isoformat()},
            {"snapshot_id": str(child.snapshot_id), "version": new_version, "snapshot_date": target.snapshot_date.isoformat()},
        ],
        outcome_code="SNAPSHOT_ROLLBACK_CREATED",
        parameters={
            "data_mode": "synthetic",
            "snapshot_id": child.snapshot_id,
            "snapshot_version": new_version,
            "rollback_target_snapshot_id": str(target.snapshot_id),
            "rollback_target_version": target.version,
            "idempotency_key_hash": key_hash,
            "request_hash": request_hash,
        },
    )
    session.commit()
    return serialize_snapshot(child)
