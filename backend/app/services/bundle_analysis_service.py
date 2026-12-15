"""Reproducible aggregate co-occurrence for the synthetic DMS/NS pair."""

import hashlib
import json
import time
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import __version__
from app.domain.filters import FilterValidationError
from app.persistence.models import (
    AnalysisRun,
    BundleAnalysis,
    ClientProductState,
    DataSnapshot,
    Product,
)
from app.services.coverage_service import CoverageError, select_coverage_clients
from app.services.event_service import record_event

PRODUCT_CODES = ("NBS-DMS", "NBS-NS")
RULES_VERSION = "bundle-1"


class BundleAnalysisError(ValueError):
    """A bundle analysis request is invalid or cannot be completed."""

    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


def create_bundle_analysis(
    session: Session,
    snapshot_id: UUID | str,
    *,
    low_n: int,
    filters: dict[str, Any] | None = None,
    demo_role: str = "analysis",
) -> dict[str, Any]:
    """Persist one aggregate-only run and its safe journal event pair."""
    if isinstance(low_n, bool) or not isinstance(low_n, int) or low_n < 1:
        raise BundleAnalysisError("LOW_N_INVALID", "low_n must be an integer of at least 1")
    try:
        parsed_snapshot_id = UUID(str(snapshot_id))
    except (ValueError, TypeError, AttributeError) as exc:
        raise CoverageError("SNAPSHOT_NOT_FOUND", "Snapshot was not found", 404) from exc
    snapshot = session.get(DataSnapshot, parsed_snapshot_id)
    if snapshot is None:
        raise CoverageError("SNAPSHOT_NOT_FOUND", "Snapshot was not found", 404)
    try:
        selection = select_coverage_clients(session, parsed_snapshot_id, filters=filters)
    except FilterValidationError:
        raise

    product_by_code = {
        product.code: product
        for product in session.scalars(select(Product).where(Product.code.in_(PRODUCT_CODES)))
    }
    if set(product_by_code) != set(PRODUCT_CODES):
        raise BundleAnalysisError("PRODUCT_PAIR_UNAVAILABLE", "DMS and NS catalog products are required", 409)

    run = AnalysisRun(
        run_kind="bundle",
        input_snapshot_ids=[str(parsed_snapshot_id)],
        input_versions=[{
            "snapshot_id": str(snapshot.snapshot_id),
            "snapshot_date": snapshot.snapshot_date.isoformat(),
            "version": snapshot.version,
        }],
        filters_json=selection.applied_filters,
        filters_hash=selection.filters_hash,
        rules_version=RULES_VERSION,
        code_version=__version__,
        package_id=snapshot.package_id,
        low_n=low_n,
        demo_role=demo_role,
        status="started",
    )
    session.add(run)
    session.flush()
    operation_id = uuid4()
    started_at = time.monotonic()
    safe_parameters = {
        "snapshot_id": str(snapshot.snapshot_id),
        "snapshot_version": snapshot.version,
        "filters_hash": selection.filters_hash,
        "low_n": low_n,
        "data_mode": "synthetic",
    }
    started = record_event(
        session,
        operation_id=operation_id,
        event_type="bundle.create",
        phase="started",
        demo_role=demo_role,
        snapshot_ids=[snapshot.snapshot_id],
        snapshot_versions=run.input_versions,
        analysis_run_id=run.run_id,
        parameters=safe_parameters,
    )
    session.commit()

    try:
        metrics = _calculate_metrics(session, selection.clients, product_by_code)
        result = {
            **metrics,
            "low_n": low_n,
            "is_suppressed": metrics["joint_count"] < low_n,
        }
        result["displayed_joint_count"] = None if result["is_suppressed"] else metrics["joint_count"]
        result["reason"] = "LOW_SAMPLE_SIZE" if result["is_suppressed"] else None
        result["explanation"] = (
            f"Совместный агрегат скрыт: число совместных наблюдений ниже выбранного low_n={low_n}."
            if result["is_suppressed"]
            else "Показан агрегат совместного наличия на синтетическом наборе; это не персональная рекомендация."
        )
        result_hash = hashlib.sha256(
            json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        bundle = BundleAnalysis(
            run_id=run.run_id,
            dms_product_code="NBS-DMS",
            ns_product_code="NBS-NS",
            joint_count=metrics["joint_count"],
            dms_known_count=metrics["dms_known_count"],
            ns_known_count=metrics["ns_known_count"],
            total_count=metrics["total_count"],
            unknown_counts=metrics["unknown_counts"],
            share_of_dms_group=metrics["share_of_dms_group"],
            share_of_ns_group=metrics["share_of_ns_group"],
            low_n=low_n,
            is_suppressed=result["is_suppressed"],
            explanation=result["explanation"],
        )
        session.add(bundle)
        run.result_hash = result_hash
        run.status = "succeeded"
        run.completed_at = datetime.now(UTC)
        session.add(run)
        session.flush()
        record_event(
            session,
            operation_id=operation_id,
            previous_event_id=started.event_id,
            event_type="bundle.create",
            phase="succeeded",
            demo_role=demo_role,
            snapshot_ids=[snapshot.snapshot_id],
            snapshot_versions=run.input_versions,
            analysis_run_id=run.run_id,
            outcome_code="BUNDLE_CREATED",
            duration_ms=int((time.monotonic() - started_at) * 1000),
            parameters=safe_parameters,
        )
        session.commit()
        return _serialize_result(run, bundle, snapshot, result_hash=result_hash)
    except Exception as exc:
        session.rollback()
        failed_run = session.get(AnalysisRun, run.run_id)
        if failed_run is not None:
            failed_run.status = "failed"
            failed_run.error_code = "BUNDLE_RUN_FAILED"
            failed_run.completed_at = datetime.now(UTC)
            record_event(
                session,
                operation_id=operation_id,
                previous_event_id=started.event_id,
                event_type="bundle.create",
                phase="failed",
                demo_role=demo_role,
                snapshot_ids=[snapshot.snapshot_id],
                snapshot_versions=run.input_versions,
                analysis_run_id=run.run_id,
                outcome_code="BUNDLE_RUN_FAILED",
                duration_ms=int((time.monotonic() - started_at) * 1000),
                message_code="BUNDLE_RUN_FAILED",
                parameters={"snapshot_id": str(snapshot.snapshot_id), "low_n": low_n, "data_mode": "synthetic"},
            )
            session.commit()
        if isinstance(exc, BundleAnalysisError):
            raise
        raise BundleAnalysisError("BUNDLE_RUN_FAILED", "Bundle analysis failed", 500) from exc


def get_bundle_analysis(session: Session, run_id: UUID) -> dict[str, Any] | None:
    run = session.get(AnalysisRun, run_id)
    bundle = session.get(BundleAnalysis, run_id)
    if run is None or bundle is None or run.run_kind != "bundle":
        return None
    snapshot_id = UUID(run.input_snapshot_ids[0])
    snapshot = session.get(DataSnapshot, snapshot_id)
    if snapshot is None:
        return None
    return _serialize_result(run, bundle, snapshot, result_hash=run.result_hash)


def list_bundle_analyses(
    session: Session,
    *,
    snapshot_id: UUID | None = None,
    page: int = 1,
    limit: int = 50,
) -> dict[str, Any]:
    runs = list(session.scalars(
        select(AnalysisRun)
        .where(AnalysisRun.run_kind == "bundle", AnalysisRun.status == "succeeded")
        .order_by(AnalysisRun.created_at.desc())
    ))
    if snapshot_id is not None:
        runs = [run for run in runs if str(snapshot_id) in run.input_snapshot_ids]
    total = len(runs)
    items = []
    for run in runs[(page - 1) * limit : page * limit]:
        item = get_bundle_analysis(session, run.run_id)
        if item is not None:
            items.append(item)
    return {"items": items, "page": page, "limit": limit, "total": total}


def _calculate_metrics(session: Session, clients: list[dict[str, Any]], products: dict[str, Product]) -> dict[str, Any]:
    profile_ids = [client["profile_id"] for client in clients]
    state_by_product: dict[str, dict[UUID, str]] = {code: {} for code in PRODUCT_CODES}
    if profile_ids:
        for profile_id, code, is_present, disconnected_at in session.execute(
            select(
                ClientProductState.profile_id,
                Product.code,
                ClientProductState.is_present,
                ClientProductState.disconnected_at,
            )
            .join(Product, Product.product_id == ClientProductState.product_id)
            .where(ClientProductState.profile_id.in_(profile_ids))
            .where(ClientProductState.product_id.in_([products[code].product_id for code in PRODUCT_CODES]))
            .where(ClientProductState.data_mode == "synthetic")
        ):
            state_by_product[code][profile_id] = _state(is_present, disconnected_at)

    joint_count = dms_known_count = ns_known_count = 0
    unknown_counts = {"dms": 0, "ns": 0}
    for client in clients:
        profile_id = client["profile_id"]
        dms_state = client["dms_state"]
        ns_state = state_by_product["NBS-NS"].get(profile_id, "unknown")
        if dms_state == "unknown":
            unknown_counts["dms"] += 1
        else:
            dms_known_count += 1
        if ns_state == "unknown":
            unknown_counts["ns"] += 1
        else:
            ns_known_count += 1
        if dms_state == "present" and ns_state == "present":
            joint_count += 1
    return {
        "product_pair": list(PRODUCT_CODES),
        "joint_count": joint_count,
        "dms_known_count": dms_known_count,
        "ns_known_count": ns_known_count,
        "total_count": len(clients),
        "unknown_counts": unknown_counts,
        "share_of_dms_group": joint_count / dms_known_count if dms_known_count else None,
        "share_of_ns_group": joint_count / ns_known_count if ns_known_count else None,
        "data_mode": "synthetic",
    }


def _state(is_present: bool | None, disconnected_at: Any) -> str:
    if is_present is None:
        return "unknown"
    if disconnected_at is not None:
        return "disconnected"
    return "present" if is_present else "absent"


def _serialize_result(
    run: AnalysisRun,
    bundle: BundleAnalysis,
    snapshot: DataSnapshot,
    *,
    result_hash: str | None,
) -> dict[str, Any]:
    suppressed = bundle.is_suppressed
    return {
        "run_id": str(run.run_id),
        "run_status": run.status,
        "snapshot_id": str(snapshot.snapshot_id),
        "snapshot_versions": [{
            "snapshot_id": str(snapshot.snapshot_id),
            "snapshot_date": snapshot.snapshot_date.isoformat(),
            "version": snapshot.version,
        }],
        "applied_filters": run.filters_json,
        "filters_hash": run.filters_hash,
        "result_hash": result_hash,
        "product_pair": [bundle.dms_product_code, bundle.ns_product_code],
        "joint_count": bundle.joint_count,
        "displayed_joint_count": None if suppressed else bundle.joint_count,
        "dms_known_count": bundle.dms_known_count,
        "ns_known_count": bundle.ns_known_count,
        "total_count": bundle.total_count,
        "unknown_counts": bundle.unknown_counts,
        "share_of_dms_group": bundle.share_of_dms_group,
        "share_of_ns_group": bundle.share_of_ns_group,
        "low_n": bundle.low_n,
        "is_suppressed": suppressed,
        "reason": "LOW_SAMPLE_SIZE" if suppressed else None,
        "explanation": bundle.explanation,
        "data_mode": "synthetic",
    }
