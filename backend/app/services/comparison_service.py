"""Persisted descriptive comparison between two synthetic snapshots."""

from __future__ import annotations

import hashlib
import json
import time
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app import __version__
from app.domain.filters import FilterValidationError, canonicalize_filters, filters_fingerprint
from app.persistence.models import AnalysisRun, ComparisonResult, DataSnapshot
from app.services.coverage_service import CoverageError, select_coverage_clients
from app.services.event_service import record_event

RULES_VERSION = "comparison-1"


class ComparisonError(ValueError):
    """A comparison request cannot be completed."""

    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


def create_comparison(
    session: Session,
    left_snapshot_id: UUID | str,
    right_snapshot_id: UUID | str,
    *,
    filters: dict[str, Any] | None = None,
    demo_role: str = "analysis",
) -> dict[str, Any]:
    """Compare snapshot and filter membership, then DMS states for common matches."""
    left_id = _parse_snapshot_id(left_snapshot_id)
    right_id = _parse_snapshot_id(right_snapshot_id)
    if left_id == right_id:
        raise ComparisonError("SNAPSHOTS_MUST_DIFFER", "Choose two different snapshot versions")
    left = session.get(DataSnapshot, left_id)
    right = session.get(DataSnapshot, right_id)
    if left is None or right is None:
        raise CoverageError("SNAPSHOT_NOT_FOUND", "Snapshot was not found", 404)

    applied_filters = canonicalize_filters(filters)
    filter_hash = filters_fingerprint(applied_filters)
    input_versions = [_snapshot_version(left), _snapshot_version(right)]
    run = AnalysisRun(
        run_kind="comparison",
        input_snapshot_ids=[str(left_id), str(right_id)],
        input_versions=input_versions,
        filters_json=applied_filters,
        filters_hash=filter_hash,
        rules_version=RULES_VERSION,
        code_version=__version__,
        low_n=None,
        demo_role=demo_role,
        status="started",
    )
    session.add(run)
    session.flush()

    operation_id = uuid4()
    started_at = time.monotonic()
    safe_parameters = {"filters_hash": filter_hash, "data_mode": "synthetic", "resource_id": str(run.run_id)}
    started = record_event(
        session,
        event_type="comparison.create",
        phase="started",
        operation_id=operation_id,
        demo_role=demo_role,
        snapshot_ids=[left_id, right_id],
        snapshot_versions=input_versions,
        analysis_run_id=run.run_id,
        parameters=safe_parameters,
    )
    session.commit()

    try:
        all_left = select_coverage_clients(session, left_id)
        all_right = select_coverage_clients(session, right_id)
        filtered_left = select_coverage_clients(
            session,
            left_id,
            filters=applied_filters,
            allow_unavailable_filter_values=True,
        )
        filtered_right = select_coverage_clients(
            session,
            right_id,
            filters=applied_filters,
            allow_unavailable_filter_values=True,
        )
        changes = _calculate_changes(
            all_left.clients,
            all_right.clients,
            filtered_left.clients,
            filtered_right.clients,
        )
        payload = {
            "left_snapshot_id": str(left_id),
            "right_snapshot_id": str(right_id),
            "input_snapshot_versions": input_versions,
            "applied_filters": applied_filters,
            "filters_hash": filter_hash,
            "changes": changes,
        }
        result_hash = hashlib.sha256(
            json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        counts = _change_counts(changes)
        session.add(
            ComparisonResult(
                run_id=run.run_id,
                left_snapshot_id=left_id,
                right_snapshot_id=right_id,
                counts_json=counts,
                result_json=changes,
            )
        )
        run.result_hash = result_hash
        run.status = "succeeded"
        run.completed_at = datetime.now(UTC)
        session.add(run)
        session.flush()
        record_event(
            session,
            event_type="comparison.create",
            phase="succeeded",
            operation_id=operation_id,
            demo_role=demo_role,
            snapshot_ids=[left_id, right_id],
            snapshot_versions=input_versions,
            analysis_run_id=run.run_id,
            previous_event_id=started.event_id,
            outcome_code="COMPARISON_CREATED",
            duration_ms=int((time.monotonic() - started_at) * 1000),
            parameters=safe_parameters,
        )
        session.commit()
        return {"run_id": str(run.run_id), "run_status": run.status, **payload, "result_hash": result_hash}
    except Exception as exc:
        session.rollback()
        failed_run = session.get(AnalysisRun, run.run_id)
        if failed_run is not None:
            failed_run.status = "failed"
            failed_run.error_code = "COMPARISON_RUN_FAILED"
            failed_run.completed_at = datetime.now(UTC)
            record_event(
                session,
                event_type="comparison.create",
                phase="failed",
                operation_id=operation_id,
                demo_role=demo_role,
                snapshot_ids=[left_id, right_id],
                snapshot_versions=input_versions,
                analysis_run_id=run.run_id,
                previous_event_id=started.event_id,
                outcome_code="COMPARISON_RUN_FAILED",
                duration_ms=int((time.monotonic() - started_at) * 1000),
                message_code="COMPARISON_RUN_FAILED",
                parameters=safe_parameters,
            )
            session.commit()
        if isinstance(exc, (CoverageError, FilterValidationError)):
            raise
        raise ComparisonError("COMPARISON_RUN_FAILED", "Comparison could not be completed", 500) from exc


def get_comparison(session: Session, run_id: UUID) -> dict[str, Any] | None:
    run = session.get(AnalysisRun, run_id)
    result = session.get(ComparisonResult, run_id)
    if run is None or result is None or run.run_kind != "comparison":
        return None
    left_id = UUID(run.input_snapshot_ids[0])
    right_id = UUID(run.input_snapshot_ids[1])
    left = session.get(DataSnapshot, left_id)
    right = session.get(DataSnapshot, right_id)
    if left is None or right is None:
        return None
    return {
        "run_id": str(run.run_id),
        "run_status": run.status,
        "left_snapshot_id": str(left_id),
        "right_snapshot_id": str(right_id),
        "input_snapshot_versions": [_snapshot_version(left), _snapshot_version(right)],
        "applied_filters": run.filters_json,
        "filters_hash": run.filters_hash,
        "changes": result.result_json,
        "result_hash": run.result_hash,
    }


def _parse_snapshot_id(value: UUID | str) -> UUID:
    try:
        return UUID(str(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise CoverageError("SNAPSHOT_NOT_FOUND", "Snapshot was not found", 404) from exc


def _snapshot_version(snapshot: DataSnapshot) -> dict[str, Any]:
    return {
        "snapshot_id": str(snapshot.snapshot_id),
        "snapshot_date": snapshot.snapshot_date.isoformat(),
        "version": snapshot.version,
    }


def _calculate_changes(
    all_left: list[dict[str, Any]],
    all_right: list[dict[str, Any]],
    filtered_left: list[dict[str, Any]],
    filtered_right: list[dict[str, Any]],
) -> dict[str, Any]:
    left_by_id = {row["source_client_id"]: row for row in all_left}
    right_by_id = {row["source_client_id"]: row for row in all_right}
    filtered_left_by_id = {row["source_client_id"]: row for row in filtered_left}
    filtered_right_by_id = {row["source_client_id"]: row for row in filtered_right}
    left_ids, right_ids = set(left_by_id), set(right_by_id)
    common_ids = left_ids & right_ids

    added = sorted((right_ids - left_ids) & filtered_right_by_id.keys())
    removed = sorted((left_ids - right_ids) & filtered_left_by_id.keys())
    entered = sorted((common_ids & filtered_right_by_id.keys()) - filtered_left_by_id.keys())
    exited = sorted((common_ids & filtered_left_by_id.keys()) - filtered_right_by_id.keys())

    state_changes = [
        {
            "source_client_id": source_client_id,
            "from_state": filtered_left_by_id[source_client_id]["dms_state"],
            "to_state": filtered_right_by_id[source_client_id]["dms_state"],
        }
        for source_client_id in sorted(common_ids & filtered_left_by_id.keys() & filtered_right_by_id.keys())
        if filtered_left_by_id[source_client_id]["dms_state"] != filtered_right_by_id[source_client_id]["dms_state"]
    ]
    unknown_to_known = [
        item["source_client_id"]
        for item in state_changes
        if item["from_state"] == "unknown" and item["to_state"] != "unknown"
    ]
    known_to_unknown = [
        item["source_client_id"]
        for item in state_changes
        if item["from_state"] != "unknown" and item["to_state"] == "unknown"
    ]
    return {
        "snapshot_membership": {
            "added_count": len(added),
            "added_clients": added,
            "removed_count": len(removed),
            "removed_clients": removed,
        },
        "filter_membership": {
            "entered_count": len(entered),
            "entered_clients": entered,
            "exited_count": len(exited),
            "exited_clients": exited,
        },
        "dms_state": {
            "changed_count": len(state_changes),
            "changed_clients": state_changes,
            "unknown_to_known_count": len(unknown_to_known),
            "unknown_to_known_clients": unknown_to_known,
            "known_to_unknown_count": len(known_to_unknown),
            "known_to_unknown_clients": known_to_unknown,
        },
    }


def _change_counts(changes: dict[str, Any]) -> dict[str, int]:
    return {
        "snapshot_added": changes["snapshot_membership"]["added_count"],
        "snapshot_removed": changes["snapshot_membership"]["removed_count"],
        "filter_entered": changes["filter_membership"]["entered_count"],
        "filter_exited": changes["filter_membership"]["exited_count"],
        "dms_state_changed": changes["dms_state"]["changed_count"],
        "unknown_to_known": changes["dms_state"]["unknown_to_known_count"],
        "known_to_unknown": changes["dms_state"]["known_to_unknown_count"],
    }
