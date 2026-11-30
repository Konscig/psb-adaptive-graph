"""Create, store, and retrieve reproducible synthetic analytical reports."""

from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import time
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import __version__
from app.domain.filters import FilterValidationError
from app.persistence.models import AnalysisRun, BundleAnalysis, DataSnapshot, ReportArtifact
from app.services.bundle_analysis_service import BundleAnalysisError
from app.services.coverage_service import CoverageError, aggregate_clients, select_coverage_clients
from app.services.event_service import record_event
from app.services.report_renderers import ReportRenderError, render_report
from app.settings import settings

_COVERAGE_FIELDS = frozenset({"snapshot", "applied_filters", "dms_counts", "dms_share", "distribution"})
_BUNDLE_FIELDS = frozenset({"snapshot", "applied_filters", "bundle_summary", "denominators", "unknown_counts", "shares", "low_n", "suppression"})
_FIELD_LABELS = {
    "snapshot": "Срез и версия",
    "applied_filters": "Применённые фильтры",
    "dms_counts": "Распределение состояния ДМС",
    "dms_share": "Доля ДМС среди известных состояний",
    "distribution": "Распределение по группам",
    "bundle_summary": "Совместное наличие ДМС + НС",
    "denominators": "Известные знаменатели",
    "unknown_counts": "Неизвестные состояния",
    "shares": "Доли совместного наличия",
    "low_n": "Выбранный порог low_n",
    "suppression": "Подавление агрегата",
}


class ReportServiceError(ValueError):
    """A report request, reference, or renderer failed safely."""

    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


def create_report(
    session: Session,
    *,
    source_kind: str,
    snapshot_id: UUID,
    run_id: UUID | None,
    filters: dict[str, Any] | None,
    filters_hash: str,
    output_format: str,
    selected_fields: list[str],
    demo_role: str,
) -> dict[str, Any]:
    allowed = _COVERAGE_FIELDS if source_kind == "coverage" else _BUNDLE_FIELDS if source_kind == "bundle" else frozenset()
    if not allowed:
        raise ReportServiceError("REPORT_SOURCE_INVALID", "Reports support synthetic coverage and bundle runs")
    if len(set(selected_fields)) != len(selected_fields) or set(selected_fields) - allowed:
        raise ReportServiceError("REPORT_FIELDS_INVALID", "Selected fields are not available for this report source")
    if source_kind == "bundle" and run_id is None:
        raise ReportServiceError("BUNDLE_RUN_REQUIRED", "A saved bundle run is required")

    snapshot = session.get(DataSnapshot, snapshot_id)
    if snapshot is None:
        raise CoverageError("SNAPSHOT_NOT_FOUND", "Snapshot was not found", 404)
    run: AnalysisRun
    field_values: dict[str, Any]
    if source_kind == "coverage":
        try:
            selection = select_coverage_clients(session, snapshot_id, filters=filters)
        except FilterValidationError:
            raise
        if selection.filters_hash != filters_hash.lower():
            raise ReportServiceError("FILTERS_MISMATCH", "The report filters do not match the current result", 409)
        aggregates = aggregate_clients(selection.clients, group_by="region")
        totals = {state: sum(row["dms_state"] == state for row in selection.clients) for state in ("present", "absent", "disconnected", "unknown")}
        known = totals["present"] + totals["absent"] + totals["disconnected"]
        result = {"counts": totals, "known": known, "total": len(selection.clients), "aggregates": aggregates}
        result_hash = _hash(result)
        run = AnalysisRun(
            run_kind="coverage",
            input_snapshot_ids=[str(snapshot.snapshot_id)],
            input_versions=[_snapshot_version(snapshot)],
            filters_json=selection.applied_filters,
            filters_hash=selection.filters_hash,
            rules_version="coverage-report-1",
            code_version=__version__,
            package_id=snapshot.package_id,
            result_hash=result_hash,
            demo_role=demo_role,
            status="succeeded",
            completed_at=datetime.now(UTC),
        )
        session.add(run)
        session.flush()
        field_values = {
            "snapshot": {"snapshot_date": snapshot.snapshot_date.isoformat(), "version": snapshot.version},
            "applied_filters": selection.applied_filters,
            "dms_counts": {**totals, "known_count": known, "total_count": len(selection.clients)},
            "dms_share": totals["present"] / known if known else None,
            "distribution": aggregates,
        }
    else:
        run = session.get(AnalysisRun, run_id)
        bundle = session.get(BundleAnalysis, run_id)
        if run is None or bundle is None or run.run_kind != "bundle" or run.status != "succeeded":
            raise ReportServiceError("BUNDLE_RUN_NOT_FOUND", "A completed bundle run was not found", 404)
        if run.input_snapshot_ids != [str(snapshot_id)] or run.filters_hash != filters_hash.lower():
            raise ReportServiceError("FILTERS_MISMATCH", "The report must match the saved bundle run's snapshot and filters", 409)
        field_values = {
            "snapshot": {"snapshot_date": snapshot.snapshot_date.isoformat(), "version": snapshot.version},
            "applied_filters": run.filters_json,
            "bundle_summary": {
                "products": [bundle.dms_product_code, bundle.ns_product_code],
                "joint_count": None if bundle.is_suppressed else bundle.joint_count,
                "is_suppressed": bundle.is_suppressed,
            },
            "denominators": {"dms_known_count": bundle.dms_known_count, "ns_known_count": bundle.ns_known_count, "total_count": bundle.total_count},
            "unknown_counts": bundle.unknown_counts,
            "shares": {
                "among_known_dms": None if bundle.is_suppressed else bundle.share_of_dms_group,
                "among_known_ns": None if bundle.is_suppressed else bundle.share_of_ns_group,
            },
            "low_n": bundle.low_n,
            "suppression": {"is_suppressed": bundle.is_suppressed, "reason": "LOW_SAMPLE_SIZE" if bundle.is_suppressed else None},
        }

    report_id = uuid4()
    report_payload = {
        "title": "Отчёт по покрытию ДМС" if source_kind == "coverage" else "Отчёт по совместной встречаемости ДМС + НС",
        "conclusion": "Описательный результат по выбранным данным. Не является прогнозом, оценкой пригодности или персональной рекомендацией.",
        "synthetic_label": "SYNTHETIC DATA",
        "run_id": str(run.run_id),
        "snapshot": _snapshot_version(snapshot),
        "selected_fields": selected_fields,
        "field_labels": _FIELD_LABELS,
        "field_values": field_values,
    }
    operation_id = uuid4()
    started_at = time.monotonic()
    event_parameters = {
        "snapshot_id": str(snapshot.snapshot_id),
        "snapshot_version": snapshot.version,
        "filters_hash": run.filters_hash,
        "format": output_format,
        "selected_fields": selected_fields,
        "data_mode": "synthetic",
    }
    started = record_event(
        session,
        operation_id=operation_id,
        event_type="reports.create",
        phase="started",
        demo_role=demo_role,
        snapshot_ids=[snapshot.snapshot_id],
        snapshot_versions=run.input_versions,
        analysis_run_id=run.run_id,
        parameters=event_parameters,
    )
    session.commit()
    try:
        content = render_report(report_payload, output_format)
        report_dir = settings.storage_dir.resolve() / "reports"
        report_dir.mkdir(parents=True, exist_ok=True)
        file_path = report_dir / f"{report_id}.{output_format}"
        file_path.write_bytes(content)
    except (ReportRenderError, OSError) as exc:
        session.rollback()
        record_event(
            session,
            operation_id=operation_id,
            previous_event_id=started.event_id,
            event_type="reports.create",
            phase="failed",
            demo_role=demo_role,
            snapshot_ids=[snapshot.snapshot_id],
            snapshot_versions=run.input_versions,
            analysis_run_id=run.run_id,
            outcome_code="REPORT_RENDER_FAILED",
            duration_ms=int((time.monotonic() - started_at) * 1000),
            message_code="REPORT_RENDER_FAILED",
            parameters=event_parameters,
        )
        session.commit()
        raise ReportServiceError("REPORT_RENDER_FAILED", "Report could not be rendered or stored", 503) from exc

    content_hash = hashlib.sha256(content).hexdigest()
    artifact = ReportArtifact(
        report_id=report_id,
        run_id=run.run_id,
        snapshot_versions=run.input_versions,
        filters_hash=run.filters_hash,
        selected_fields=selected_fields,
        format=output_format,
        content_sha256=content_hash,
        storage_path=str(file_path),
        status="succeeded",
        parameters_json=report_payload,
    )
    session.add(artifact)
    session.flush()
    record_event(
        session,
        operation_id=operation_id,
        previous_event_id=started.event_id,
        event_type="reports.create",
        phase="succeeded",
        demo_role=demo_role,
        snapshot_ids=[snapshot.snapshot_id],
        snapshot_versions=run.input_versions,
        analysis_run_id=run.run_id,
        report_id=report_id,
        outcome_code="REPORT_CREATED",
        duration_ms=int((time.monotonic() - started_at) * 1000),
        parameters={**event_parameters, "resource_id": str(report_id)},
    )
    session.commit()
    return _serialize_report(artifact)


def list_reports(session: Session, *, page: int = 1, limit: int = 50) -> dict[str, Any]:
    query = select(ReportArtifact).where(ReportArtifact.status == "succeeded").order_by(ReportArtifact.generated_at.desc())
    artifacts = list(session.scalars(query))
    total = len(artifacts)
    return {"items": [_serialize_report(item) for item in artifacts[(page - 1) * limit : page * limit]], "page": page, "limit": limit, "total": total}


def get_report(session: Session, report_id: UUID) -> dict[str, Any] | None:
    artifact = session.get(ReportArtifact, report_id)
    if artifact is None or artifact.status != "succeeded":
        return None
    return _serialize_report(artifact, details=True)


def get_report_file(session: Session, report_id: UUID) -> tuple[Path, str] | None:
    artifact = session.get(ReportArtifact, report_id)
    if artifact is None or artifact.status != "succeeded":
        return None
    base = settings.storage_dir.resolve()
    path = Path(artifact.storage_path).resolve()
    if not path.is_relative_to(base) or not path.is_file():
        return None
    return path, artifact.format


def _serialize_report(artifact: ReportArtifact, *, details: bool = False) -> dict[str, Any]:
    result = {
        "report_id": str(artifact.report_id),
        "run_id": str(artifact.run_id),
        "snapshot_versions": artifact.snapshot_versions,
        "filters_hash": artifact.filters_hash,
        "selected_fields": artifact.selected_fields,
        "format": artifact.format,
        "generated_at": _timestamp(artifact.generated_at),
        "content_sha256": artifact.content_sha256,
        "status": artifact.status,
        "synthetic_label": "SYNTHETIC DATA",
        "download_url": f"/api/v1/reports/{artifact.report_id}/file",
    }
    if details:
        result["parameters"] = artifact.parameters_json
    return result


def _snapshot_version(snapshot: DataSnapshot) -> dict[str, Any]:
    return {"snapshot_id": str(snapshot.snapshot_id), "snapshot_date": snapshot.snapshot_date.isoformat(), "version": snapshot.version}


def _hash(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _timestamp(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat()
