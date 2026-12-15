"""Synthetic snapshot listing, confirmation, and revisions."""

import time
from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.persistence.database import get_session
from app.persistence.models import ClientProductState, ClientSnapshotProfile, DataSnapshot, ImportReport, Product
from app.schemas.imports import (
    ConfirmSnapshotRequest,
    SnapshotDeltaConfirmRequest,
    SnapshotDeltaPreviewRequest,
    SnapshotRevisionRequest,
    SnapshotRollbackRequest,
)
from app.services.event_service import record_event
from app.services.import_preview_service import ImportPreviewExpired, ImportPreviewNotFound
from app.services.snapshot_service import (
    SnapshotOperationError,
    confirm_import_snapshot,
    create_snapshot_revision,
    idempotency_key_fingerprint,
    lookup_idempotent_event,
    request_fingerprint,
    serialize_snapshot,
    snapshot_from_idempotent_event,
)
from app.services.product_catalog import serialize_product
from app.services.delta_service import confirm_snapshot_delta, preview_snapshot_delta
from app.services.history_service import build_snapshot_history, rollback_snapshot

router = APIRouter(prefix="/api/v1/snapshots", tags=["snapshots"])


@router.post("", status_code=201)
def confirm_snapshot(
    payload: ConfirmSnapshotRequest,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=1, max_length=200),
    session: Session = Depends(get_session),
):
    event_type = "snapshots.confirm"
    request_data = {
        "preview_id": str(payload.preview_id),
        "column_mapping": payload.column_mapping,
        "snapshot_date": payload.snapshot_date.isoformat(),
        "accepted_warnings": sorted(set(payload.accepted_warnings)),
        "demo_role": payload.demo_role,
    }
    request_hash = request_fingerprint(request_data)
    key_hash = idempotency_key_fingerprint(idempotency_key)
    try:
        previous = lookup_idempotent_event(session, event_type=event_type, key_hash=key_hash, request_hash=request_hash)
        if previous is not None:
            return snapshot_from_idempotent_event(session, previous)
    except SnapshotOperationError as exc:
        _raise_operation_error(exc)

    operation_id = uuid4()
    started = record_event(
        session,
        operation_id=operation_id,
        event_type=event_type,
        phase="started",
        demo_role=payload.demo_role,
        parameters={"data_mode": "synthetic", "idempotency_key_hash": key_hash, "request_hash": request_hash},
    )
    session.commit()
    start_time = time.monotonic()
    try:
        return confirm_import_snapshot(
            session,
            preview_id=payload.preview_id,
            column_mapping=payload.column_mapping,
            snapshot_date=payload.snapshot_date,
            accepted_warnings=payload.accepted_warnings,
            demo_role=payload.demo_role,
            idempotency_key=idempotency_key,
            operation_id=operation_id,
            started_event_id=started.event_id,
        )
    except (ImportPreviewExpired, ImportPreviewNotFound, SnapshotOperationError) as exc:
        session.rollback()
        code = getattr(exc, "code", "PREVIEW_EXPIRED" if isinstance(exc, ImportPreviewExpired) else "PREVIEW_NOT_FOUND")
        status_code = getattr(exc, "status_code", 410 if isinstance(exc, ImportPreviewExpired) else 404)
        record_event(
            session,
            operation_id=operation_id,
            previous_event_id=started.event_id,
            event_type=event_type,
            phase="failed",
            demo_role=payload.demo_role,
            outcome_code=code,
            duration_ms=int((time.monotonic() - start_time) * 1000),
            message_code=code,
            parameters={"data_mode": "synthetic", "idempotency_key_hash": key_hash, "request_hash": request_hash},
        )
        session.commit()
        raise HTTPException(status_code=status_code, detail={"code": code, "message": str(exc)}) from exc


@router.get("")
def list_snapshots(
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    latest_only: bool = Query(default=True),
    session: Session = Depends(get_session),
):
    query = select(DataSnapshot)
    if latest_only:
        latest_versions = (
            select(func.max(DataSnapshot.version).label("version"), DataSnapshot.snapshot_date.label("snapshot_date"))
            .group_by(DataSnapshot.snapshot_date)
            .subquery()
        )
        query = query.join(
            latest_versions,
            (DataSnapshot.version == latest_versions.c.version)
            & (DataSnapshot.snapshot_date == latest_versions.c.snapshot_date),
        )
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    snapshots = session.scalars(
        query.order_by(DataSnapshot.snapshot_date.desc(), DataSnapshot.version.desc())
        .offset((page - 1) * limit)
        .limit(limit)
    )
    return {"items": [serialize_snapshot(snapshot) for snapshot in snapshots], "page": page, "limit": limit, "total": total}


@router.get("/history")
def snapshots_history(session: Session = Depends(get_session)):
    return build_snapshot_history(session)


@router.get("/{snapshot_id}")
def read_snapshot(snapshot_id: UUID, session: Session = Depends(get_session)):
    snapshot = session.get(DataSnapshot, snapshot_id)
    if snapshot is None:
        raise HTTPException(status_code=404, detail={"code": "SNAPSHOT_NOT_FOUND", "message": "Snapshot was not found"})
    profile_count = session.scalar(
        select(func.count()).select_from(ClientSnapshotProfile).where(ClientSnapshotProfile.snapshot_id == snapshot_id)
    ) or 0
    profiles = list(
        session.scalars(select(ClientSnapshotProfile).where(ClientSnapshotProfile.snapshot_id == snapshot_id))
    )
    report = session.get(ImportReport, snapshot.import_report_id) if snapshot.import_report_id else None
    facets = {
        "region": sorted({profile.region for profile in profiles if profile.region}),
        "regional_centers": sorted({profile.region for profile in profiles if profile.region}),
        "segment": sorted({profile.segment for profile in profiles if profile.segment}),
        "city": sorted({profile.city for profile in profiles if profile.city}),
        "activity_type": sorted({profile.activity_type for profile in profiles if profile.activity_type}),
    }
    context_tokens = {
        token
        for profile in profiles
        for token in (profile.attributes_json or {}).get("bank_product_context", [])
        if isinstance(token, str)
    }
    context_products = []
    for product in session.scalars(select(Product).where(Product.product_kind == "bank").order_by(Product.name)):
        aliases = (product.metadata_json or {}).get("context_aliases", [])
        if product.code == "BANK-CONTEXT-SETTLEMENT":
            aliases = [*aliases, "synthetic-settlement-account"]
        if not (context_tokens & (set(aliases) | {product.code, str(product.product_id)})):
            continue
        context_products.append({"product_id": str(product.product_id), "code": product.code, "label": product.name})
    facets["context_products"] = context_products
    products = list(
        session.scalars(select(Product).order_by(Product.product_kind, Product.name))
    )
    product_state_counts: dict[UUID, dict[str, int]] = {}
    observed_profiles_by_product: dict[UUID, set[UUID]] = {}
    for profile_id, product_id, is_present, disconnected_at in session.execute(
        select(ClientProductState.profile_id, ClientProductState.product_id, ClientProductState.is_present, ClientProductState.disconnected_at)
        .join(ClientSnapshotProfile, ClientSnapshotProfile.profile_id == ClientProductState.profile_id)
        .where(ClientSnapshotProfile.snapshot_id == snapshot_id)
    ):
        counts = product_state_counts.setdefault(
            product_id, {"present": 0, "absent": 0, "disconnected": 0, "unknown": 0}
        )
        state = "disconnected" if disconnected_at else "unknown" if is_present is None else "present" if is_present else "absent"
        counts[state] += 1
        observed_profiles_by_product.setdefault(product_id, set()).add(profile_id)
    for product in products:
        if product.product_kind != "bank":
            continue
        aliases = (product.metadata_json or {}).get("context_aliases", [])
        tokens = {str(product.product_id), product.code, *(str(alias) for alias in aliases)}
        if product.code == "BANK-CONTEXT-SETTLEMENT":
            tokens.add("synthetic-settlement-account")
        implicit_present = sum(
            bool(tokens.intersection(
                str(token) for token in ((profile.attributes_json or {}).get("bank_product_context", []) or [])
            ))
            for profile in profiles
            if profile.profile_id not in observed_profiles_by_product.get(product.product_id, set())
        )
        if implicit_present:
            product_state_counts.setdefault(
                product.product_id, {"present": 0, "absent": 0, "disconnected": 0, "unknown": 0}
            )["present"] += implicit_present
    facets["products"] = [
        {
            **serialize_product(product),
            "state_counts": product_state_counts.get(
                product.product_id, {"present": 0, "absent": 0, "disconnected": 0, "unknown": 0}
            ),
            "observed_count": sum(product_state_counts.get(product.product_id, {}).values()),
        }
        for product in products
    ]
    return {
        **serialize_snapshot(snapshot),
        "profile_count": profile_count,
        "facets": facets,
        "import_report": (
            {
                "import_report_id": str(report.import_report_id),
                "counts": report.counts,
                "accepted_warnings": report.accepted_warnings,
                "issues": report.issues,
            }
            if report
            else None
        ),
    }


@router.post("/{snapshot_id}/revisions", status_code=201)
def revise_snapshot(
    snapshot_id: UUID,
    payload: SnapshotRevisionRequest,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=1, max_length=200),
    session: Session = Depends(get_session),
):
    if payload.demo_role != "administrator":
        raise HTTPException(status_code=403, detail={"code": "ADMIN_REQUIRED", "message": "Изменение данных доступно только администратору"})
    event_type = "snapshots.revision"
    changes = [item.model_dump(mode="json") for item in payload.changes]
    request_data = {
        "snapshot_id": str(snapshot_id),
        "expected_source_version": payload.expected_source_version,
        "changes": changes,
        "demo_role": payload.demo_role,
        "origin": payload.origin,
    }
    request_hash = request_fingerprint(request_data)
    key_hash = idempotency_key_fingerprint(idempotency_key)
    try:
        previous = lookup_idempotent_event(session, event_type=event_type, key_hash=key_hash, request_hash=request_hash)
        if previous is not None:
            return snapshot_from_idempotent_event(session, previous, child=True)
    except SnapshotOperationError as exc:
        _raise_operation_error(exc)

    operation_id = uuid4()
    started = record_event(
        session,
        operation_id=operation_id,
        event_type=event_type,
        phase="started",
        demo_role=payload.demo_role,
        snapshot_ids=[snapshot_id],
        parameters={"data_mode": "synthetic", "idempotency_key_hash": key_hash, "request_hash": request_hash},
    )
    session.commit()
    start_time = time.monotonic()
    try:
        return create_snapshot_revision(
            session,
            source_snapshot_id=snapshot_id,
            expected_source_version=payload.expected_source_version,
            changes=changes,
            demo_role=payload.demo_role,
            idempotency_key=idempotency_key,
            operation_id=operation_id,
            started_event_id=started.event_id,
            origin=payload.origin,
        )
    except SnapshotOperationError as exc:
        session.rollback()
        record_event(
            session,
            operation_id=operation_id,
            previous_event_id=started.event_id,
            event_type=event_type,
            phase="failed",
            demo_role=payload.demo_role,
            snapshot_ids=[snapshot_id],
            outcome_code=exc.code,
            duration_ms=int((time.monotonic() - start_time) * 1000),
            message_code=exc.code,
            parameters={"data_mode": "synthetic", "idempotency_key_hash": key_hash, "request_hash": request_hash},
        )
        session.commit()
        _raise_operation_error(exc)


@router.post("/{snapshot_id}/delta-preview")
def delta_preview(
    snapshot_id: UUID,
    payload: SnapshotDeltaPreviewRequest,
    session: Session = Depends(get_session),
):
    try:
        return preview_snapshot_delta(
            session,
            source_snapshot_id=snapshot_id,
            preview_id=payload.preview_id,
        )
    except ImportPreviewExpired as exc:
        session.rollback()
        raise HTTPException(status_code=410, detail={"code": "PREVIEW_EXPIRED", "message": str(exc)}) from exc
    except ImportPreviewNotFound as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail={"code": "PREVIEW_NOT_FOUND", "message": str(exc)}) from exc
    except SnapshotOperationError as exc:
        session.rollback()
        _raise_operation_error(exc)


@router.post("/{snapshot_id}/delta", status_code=201)
def confirm_delta(
    snapshot_id: UUID,
    payload: SnapshotDeltaConfirmRequest,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=1, max_length=200),
    session: Session = Depends(get_session),
):
    event_type = "snapshots.delta"
    request_data = {
        "snapshot_id": str(snapshot_id),
        "expected_source_version": payload.expected_source_version,
        "preview_id": str(payload.preview_id),
        "column_mapping": payload.column_mapping,
        "snapshot_date": payload.snapshot_date.isoformat() if payload.snapshot_date else None,
        "accepted_warnings": sorted(set(payload.accepted_warnings)),
        "demo_role": payload.demo_role,
    }
    request_hash = request_fingerprint(request_data)
    key_hash = idempotency_key_fingerprint(idempotency_key)
    try:
        previous = lookup_idempotent_event(session, event_type=event_type, key_hash=key_hash, request_hash=request_hash)
        if previous is not None:
            return snapshot_from_idempotent_event(session, previous, child=True)
    except SnapshotOperationError as exc:
        _raise_operation_error(exc)

    operation_id = uuid4()
    started = record_event(
        session,
        operation_id=operation_id,
        event_type=event_type,
        phase="started",
        demo_role=payload.demo_role,
        snapshot_ids=[snapshot_id],
        parameters={"data_mode": "synthetic", "idempotency_key_hash": key_hash, "request_hash": request_hash},
    )
    session.commit()
    start_time = time.monotonic()
    try:
        return confirm_snapshot_delta(
            session,
            source_snapshot_id=snapshot_id,
            expected_source_version=payload.expected_source_version,
            preview_id=payload.preview_id,
            column_mapping=payload.column_mapping,
            snapshot_date=payload.snapshot_date,
            accepted_warnings=payload.accepted_warnings,
            demo_role=payload.demo_role,
            idempotency_key=idempotency_key,
            operation_id=operation_id,
            started_event_id=started.event_id,
        )
    except (ImportPreviewExpired, ImportPreviewNotFound, SnapshotOperationError) as exc:
        session.rollback()
        code = getattr(exc, "code", "PREVIEW_EXPIRED" if isinstance(exc, ImportPreviewExpired) else "PREVIEW_NOT_FOUND")
        status_code = getattr(exc, "status_code", 410 if isinstance(exc, ImportPreviewExpired) else 404)
        record_event(
            session,
            operation_id=operation_id,
            previous_event_id=started.event_id,
            event_type=event_type,
            phase="failed",
            demo_role=payload.demo_role,
            snapshot_ids=[snapshot_id],
            outcome_code=code,
            duration_ms=int((time.monotonic() - start_time) * 1000),
            message_code=code,
            parameters={"data_mode": "synthetic", "idempotency_key_hash": key_hash, "request_hash": request_hash},
        )
        session.commit()
        raise HTTPException(status_code=status_code, detail={"code": code, "message": str(exc)}) from exc


@router.post("/{snapshot_id}/rollback", status_code=201)
def rollback_snapshot_route(
    snapshot_id: UUID,
    payload: SnapshotRollbackRequest,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=1, max_length=200),
    session: Session = Depends(get_session),
):
    if payload.demo_role != "administrator":
        raise HTTPException(status_code=403, detail={"code": "ADMIN_REQUIRED", "message": "Откат версии доступен только администратору"})
    event_type = "snapshots.rollback"
    request_data = {
        "target_snapshot_id": str(snapshot_id),
        "expected_head_version": payload.expected_head_version,
        "demo_role": payload.demo_role,
    }
    request_hash = request_fingerprint(request_data)
    key_hash = idempotency_key_fingerprint(idempotency_key)
    try:
        previous = lookup_idempotent_event(session, event_type=event_type, key_hash=key_hash, request_hash=request_hash)
        if previous is not None:
            return snapshot_from_idempotent_event(session, previous, child=True)
    except SnapshotOperationError as exc:
        _raise_operation_error(exc)
    operation_id = uuid4()
    started = record_event(
        session,
        operation_id=operation_id,
        event_type=event_type,
        phase="started",
        demo_role=payload.demo_role,
        snapshot_ids=[snapshot_id],
        parameters={"data_mode": "synthetic", "idempotency_key_hash": key_hash, "request_hash": request_hash},
    )
    session.commit()
    start_time = time.monotonic()
    try:
        return rollback_snapshot(
            session,
            target_snapshot_id=snapshot_id,
            expected_head_version=payload.expected_head_version,
            demo_role=payload.demo_role,
            idempotency_key=idempotency_key,
            operation_id=operation_id,
            started_event_id=started.event_id,
        )
    except SnapshotOperationError as exc:
        session.rollback()
        record_event(
            session,
            operation_id=operation_id,
            previous_event_id=started.event_id,
            event_type=event_type,
            phase="failed",
            demo_role=payload.demo_role,
            snapshot_ids=[snapshot_id],
            outcome_code=exc.code,
            duration_ms=int((time.monotonic() - start_time) * 1000),
            message_code=exc.code,
            parameters={"data_mode": "synthetic", "idempotency_key_hash": key_hash, "request_hash": request_hash},
        )
        session.commit()
        _raise_operation_error(exc)


def _raise_operation_error(exc: SnapshotOperationError) -> None:
    raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": str(exc)}) from exc
