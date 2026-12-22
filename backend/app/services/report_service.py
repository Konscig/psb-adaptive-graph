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
from app.persistence.models import (
    AnalysisRun,
    BundleAnalysis,
    CardFeedback,
    ClientSnapshotProfile,
    DataSnapshot,
    DataSource,
    EvidenceCard,
    EvidenceItem,
    Product,
    ReportArtifact,
    SourceObservation,
)
from app.services.bundle_analysis_service import BundleAnalysisError
from app.services.coverage_service import CoverageError, select_coverage_clients
from app.services.event_service import record_event
from app.services.product_recommendations import recommend_products
from app.services.product_catalog import load_product_catalog
from app.services.company_agent import AGENT_VERSION
from app.services.recommendation_framework import expert_matrix_payload, recommendation_factors
from app.services.report_renderers import ReportRenderError, render_report
from app.settings import settings

_COVERAGE_FIELDS = frozenset({
    "snapshot", "applied_filters", "dms_counts", "dms_share", "distribution",
    "product_summary", "product_states", "product_intersections", "product_recommendations", "company_profile",
    "company_briefs", "manager_notes", "card_feedback", "recommendation_matrix",
})
_BUNDLE_FIELDS = frozenset({"snapshot", "applied_filters", "bundle_summary", "denominators", "unknown_counts", "shares", "low_n", "suppression"})
_COMPANY_FIELDS = frozenset({"source_client_id", "client_name", "inn", "region", "segment", "city", "activity_type", "employee_count", "is_active"})
_FIELD_LABELS = {
    "snapshot": "Срез и версия",
    "applied_filters": "Применённые фильтры",
    "dms_counts": "Распределение состояния ДМС",
    "dms_share": "Доля ДМС среди известных состояний",
    "distribution": "Распределение по группам",
    "product_summary": "Сводка по выбранным продуктам",
    "product_states": "Состояния продуктов по компаниям",
    "product_intersections": "Пересечения продуктовых статусов",
    "product_recommendations": "Продукты для обсуждения с клиентами",
    "recommendation_matrix": "Экспертная матрица значимости",
    "company_profile": "Выбранные поля компаний",
    "company_briefs": "Подробно по каждой компании",
    "manager_notes": "Заметки КМ из среза",
    "card_feedback": "Обратная связь по карточкам",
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
    company_fields: list[str] | None = None,
) -> dict[str, Any]:
    company_fields = company_fields or []
    allowed = _COVERAGE_FIELDS if source_kind == "coverage" else _BUNDLE_FIELDS if source_kind == "bundle" else frozenset()
    if not allowed:
        raise ReportServiceError("REPORT_SOURCE_INVALID", "Reports support synthetic coverage and bundle runs")
    if len(set(selected_fields)) != len(selected_fields) or set(selected_fields) - allowed:
        raise ReportServiceError("REPORT_FIELDS_INVALID", "Selected fields are not available for this report source")
    if len(set(company_fields)) != len(company_fields) or set(company_fields) - _COMPANY_FIELDS:
        raise ReportServiceError("REPORT_FIELDS_INVALID", "Selected company fields are not available")
    if company_fields and "company_profile" not in selected_fields:
        raise ReportServiceError("REPORT_FIELDS_INVALID", "Company fields require the company profile section")
    if "company_profile" in selected_fields and not company_fields:
        raise ReportServiceError("REPORT_FIELDS_INVALID", "Select at least one company profile field")
    if source_kind != "coverage" and company_fields:
        raise ReportServiceError("REPORT_FIELDS_INVALID", "Company fields are available only for coverage reports")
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
        totals = {
            state: sum(row["dms_state"] == state for row in selection.clients)
            for state in ("present", "absent", "disconnected", "unknown", "not_observed")
        }
        known = totals["present"] + totals["absent"] + totals["disconnected"]
        selected_codes = selection.applied_filters.get("product_codes") or ["NBS-DMS"]
        if "product_intersections" in selected_fields and len(selected_codes) < 2:
            raise ReportServiceError("REPORT_FIELDS_INVALID", "Product intersections require at least two selected products")
        products = {
            product.code: product
            for product in session.scalars(select(Product).where(Product.code.in_(selected_codes)))
        }
        aggregates = _product_distribution(selection.clients, selected_codes, products, group_by="region")
        product_summary = []
        product_states = []
        for code in selected_codes:
            product = products.get(code)
            if product is None:
                continue
            counts_by_state = {state: 0 for state in ("present", "absent", "disconnected", "unknown", "not_observed")}
            for client in selection.clients:
                state = client["product_states"].get(code, {}).get("state", "not_observed")
                counts_by_state[state] += 1
                if "product_states" in selected_fields:
                    product_states.append({
                        "source_client_id": client["source_client_id"],
                        "company": client["display_name"],
                        "region": client["region"],
                        "product_code": code,
                        "product": product.name,
                        "state": state,
                    })
            known_count = counts_by_state["present"] + counts_by_state["absent"] + counts_by_state["disconnected"]
            if "product_summary" in selected_fields:
                product_summary.append({
                    "code": code,
                    "product": product.name,
                    "kind": product.product_kind,
                    "category": (product.metadata_json or {}).get("category"),
                    "total": len(selection.clients),
                    **counts_by_state,
                    "known_count": known_count,
                    "share": counts_by_state["present"] / known_count if known_count else None,
                })
        result = {
            "counts": totals,
            "known": known,
            "total": len(selection.clients),
            "aggregates": aggregates,
        }
        if "product_summary" in selected_fields:
            result["product_summary"] = product_summary
        if "product_states" in selected_fields:
            result["product_states"] = product_states
        product_intersections = _product_intersections(selection.clients, selected_codes, products) if "product_intersections" in selected_fields else []
        if "product_intersections" in selected_fields:
            result["product_intersections"] = product_intersections
        all_codes = [item["code"] for item in load_product_catalog()]
        peer_clients = select_coverage_clients(
            session, snapshot_id,
            filters={"product_codes": []},
        ).clients if "product_recommendations" in selected_fields or "company_briefs" in selected_fields else []
        product_recommendations = [
            {
                "source_client_id": client["source_client_id"],
                "company": client["display_name"],
                "segment": client.get("segment"),
                "activity_type": client.get("activity_type"),
                **item,
            }
            for client in selection.clients
            for item in recommend_products(client, peer_clients, all_codes)
        ] if "product_recommendations" in selected_fields or "company_briefs" in selected_fields else []
        if "product_recommendations" in selected_fields:
            result["product_recommendations"] = product_recommendations
        recommendation_matrix = None
        if "recommendation_matrix" in selected_fields:
            notes_by_client: dict[str, list[str]] = {}
            for note in _snapshot_manager_notes(
                session,
                snapshot_id=snapshot.snapshot_id,
                clients=selection.clients,
            ):
                notes_by_client.setdefault(note["source_client_id"], []).append(note["note"])
            matrix_factors: dict[str, list[dict[str, Any]]] = {
                "observable_in_slice": [],
                "mentioned_in_manager_note": [],
            }
            for client in selection.clients:
                factors = recommendation_factors(
                    {
                        "activity_type": client.get("activity_type"),
                        "city": client.get("city"),
                        "region": client.get("region"),
                        "employee_count": client.get("employee_count"),
                    },
                    [],
                    notes_by_client.get(client["source_client_id"], []),
                )
                matrix_factors["observable_in_slice"].extend(factors["observable_in_slice"])
                matrix_factors["mentioned_in_manager_note"].extend(factors["mentioned_in_manager_note"])
            recommendation_matrix = expert_matrix_payload(
                matrix_factors,
                product_codes=selected_codes,
                only_signalled_parameters=True,
            )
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
        optional_values = {
            "snapshot": {"snapshot_date": snapshot.snapshot_date.isoformat(), "version": snapshot.version},
            "applied_filters": selection.applied_filters,
            "dms_counts": {**totals, "known_count": known, "total_count": len(selection.clients)},
            "dms_share": totals["present"] / known if known else None,
            "distribution": aggregates,
            "product_summary": product_summary,
            "product_states": product_states,
            "product_intersections": product_intersections,
            "product_recommendations": product_recommendations,
            "recommendation_matrix": recommendation_matrix,
        }
        field_values = {field: optional_values[field] for field in selected_fields if field in optional_values}
        if "company_profile" in selected_fields:
            field_values["company_profile"] = _company_profile(selection.clients, company_fields)
        if "manager_notes" in selected_fields:
            field_values["manager_notes"] = _snapshot_manager_notes(
                session,
                snapshot_id=snapshot.snapshot_id,
                clients=selection.clients,
            )
        if "card_feedback" in selected_fields:
            field_values["card_feedback"] = _manager_notes(
                session,
                snapshot_id=snapshot.snapshot_id,
                clients=selection.clients,
            )
        if "company_briefs" in selected_fields:
            feedback = _manager_notes(session, snapshot_id=snapshot.snapshot_id, clients=selection.clients)
            feedback_by_client: dict[str, list[dict[str, Any]]] = {}
            for item in feedback:
                feedback_by_client.setdefault(item["source_client_id"], []).append(item)
            manager_notes = _snapshot_manager_notes(
                session,
                snapshot_id=snapshot.snapshot_id,
                clients=selection.clients,
            )
            manager_notes_by_client: dict[str, list[dict[str, Any]]] = {}
            for note in manager_notes:
                manager_notes_by_client.setdefault(note["source_client_id"], []).append(note)
            saved_cards = session.scalars(select(EvidenceCard).where(EvidenceCard.snapshot_id == snapshot_id).order_by(EvidenceCard.created_at.desc())).all()
            card_by_client = {}
            for card in saved_cards:
                current_analysis = (card.card_payload or {}).get("agent_analysis") or {}
                previous_analysis = (card_by_client[card.client_id].card_payload or {}).get("agent_analysis") or {} if card.client_id in card_by_client else {}
                if card.client_id not in card_by_client or current_analysis.get("agent_version") == AGENT_VERSION and previous_analysis.get("agent_version") != AGENT_VERSION:
                    card_by_client[card.client_id] = card
            field_values["company_briefs"] = [{
                "source_client_id": client["source_client_id"], "company": client["display_name"],
                "region": client.get("region"), "segment": client.get("segment"),
                "activity_type": client.get("activity_type"), "employee_count": client.get("employee_count"),
                "products": [{"code": code, "name": products[code].name if code in products else code,
                              "state": client.get("product_states", {}).get(code, {}).get("state", "not_observed")}
                             for code in selected_codes],
                "recommendations": [item for item in product_recommendations if item["source_client_id"] == client["source_client_id"]][:5],
                "manager_notes": manager_notes_by_client.get(client["source_client_id"], []),
                "feedback": feedback_by_client.get(client["source_client_id"], []),
                "agent_analysis": ((card_by_client[client["client_id"]].card_payload or {}).get("agent_analysis")
                                   if client["client_id"] in card_by_client and ((card_by_client[client["client_id"]].card_payload or {}).get("agent_analysis") or {}).get("agent_version") == AGENT_VERSION else None),
                "facts": (card_by_client[client["client_id"]].card_payload or {}).get("facts", []) if client["client_id"] in card_by_client else [],
                "sources": (card_by_client[client["client_id"]].card_payload or {}).get("verified_sources", []) if client["client_id"] in card_by_client else [],
            } for client in selection.clients]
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
        "source_kind": source_kind,
        "title": "Отчёт по продуктам портфеля" if source_kind == "coverage" else "Отчёт по совместной встречаемости ДМС + НС",
        "conclusion": "Описательный результат по выбранным данным. Не является прогнозом, оценкой пригодности или персональной рекомендацией.",
        "synthetic_label": "SYNTHETIC DATA",
        "run_id": str(run.run_id),
        "snapshot": _snapshot_version(snapshot) if "snapshot" in selected_fields else {},
        "selected_fields": selected_fields,
        "field_labels": _FIELD_LABELS,
        "field_values": field_values,
        "product_columns": [
            {"code": code, "name": products[code].name}
            for code in selected_codes
            if code in products
        ] if source_kind == "coverage" and "product_states" in selected_fields else [],
        "company_fields": company_fields if "company_profile" in selected_fields else [],
        "display_filters": _display_filters(session, field_values.get("applied_filters", {})) if "applied_filters" in selected_fields else [],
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


def _display_filters(session: Session, filters: dict[str, Any]) -> list[str]:
    labels = {
        "regional_centers": "Региональный центр",
        "cities": "Город",
        "segments": "Сегмент клиента",
        "activity_types": "Вид деятельности",
    }
    lines = [
        f"{label}: {', '.join(values)}"
        for field, label in labels.items()
        if (values := filters.get(field))
    ]
    if filters.get("is_active") is not None:
        lines.append(f"Активность клиента: {'активный' if filters['is_active'] else 'не активный'}")
    if filters.get("product_codes"):
        products = list(session.scalars(select(Product).where(Product.code.in_(filters["product_codes"]))))
        labels = {product.code: product.name for product in products}
        lines.append("Продукты: " + ", ".join(labels.get(code, code) for code in filters["product_codes"]))
    state_labels = {"present": "Есть", "absent": "Не обнаружено", "disconnected": "Отключено", "unknown": "Неизвестно"}
    if filters.get("dms_states"):
        lines.append("Состояние ДМС: " + ", ".join(state_labels.get(state, state) for state in filters["dms_states"]))
    if filters.get("context_products"):
        products = []
        for item in filters["context_products"]:
            try:
                product = session.get(Product, UUID(item["product_id"]))
            except (ValueError, TypeError, KeyError):
                product = None
            products.append(product.name if product else "Банковский продукт")
        lines.append("Банковский продукт: " + ", ".join(products))
    employee_count = filters.get("employee_count")
    if employee_count:
        minimum, maximum = employee_count.get("min"), employee_count.get("max")
        lines.append(f"Численность: {minimum if minimum is not None else 'от 0'}–{maximum if maximum is not None else 'без верхней границы'}")
    if filters.get("match_unknown_attributes"):
        lines.append("Компании с неизвестными значениями включены")
    return lines or ["Все компании выбранного среза"]


def _product_distribution(
    clients: list[dict[str, Any]],
    selected_codes: list[str],
    products: dict[str, Product],
    *,
    group_by: str,
) -> list[dict[str, Any]]:
    group_field = {"region": "region", "regional_center": "region", "segment": "segment", "city": "city", "activity_type": "activity_type"}.get(group_by)
    groups: dict[str, list[dict[str, Any]]] = {}
    for client in clients:
        raw_group = client.get(group_field) if group_field else None
        group = str(raw_group) if raw_group else "Не указано" if group_field else "Все компании"
        groups.setdefault(group, []).append(client)

    rows = []
    for code in selected_codes:
        product = products.get(code)
        if product is None:
            continue
        for group, group_clients in sorted(groups.items()):
            counts = {state: 0 for state in ("present", "absent", "disconnected", "unknown", "not_observed")}
            for client in group_clients:
                state = (client.get("product_states", {}).get(code) or {}).get("state", "not_observed")
                counts[state if state in counts else "unknown"] += 1
            known_count = counts["present"] + counts["absent"] + counts["disconnected"]
            rows.append({
                "product_code": code,
                "product": product.name,
                "group": group,
                **counts,
                "total": len(group_clients),
                "known_count": known_count,
                "unknown_count": counts["unknown"],
                "not_observed_count": counts["not_observed"],
                "observed_share": counts["present"] / known_count if known_count else None,
            })
    return rows


def _snapshot_manager_notes(
    session: Session,
    *,
    snapshot_id: UUID,
    clients: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Return verified manager-note evidence attached to the selected snapshot."""
    client_by_profile = {client["profile_id"]: client for client in clients}
    if not client_by_profile:
        return []
    rows = session.execute(
        select(EvidenceItem, DataSource.source_name)
        .join(SourceObservation, SourceObservation.observation_id == EvidenceItem.source_observation_id)
        .join(DataSource, DataSource.source_id == SourceObservation.source_id)
        .join(ClientSnapshotProfile, ClientSnapshotProfile.profile_id == EvidenceItem.profile_id)
        .where(ClientSnapshotProfile.snapshot_id == snapshot_id)
        .where(EvidenceItem.profile_id.in_(client_by_profile))
        .where(EvidenceItem.evidence_kind == "note")
        .where(EvidenceItem.link_status == "verified")
        .where(EvidenceItem.data_mode.in_(("synthetic", "upload")))
        .where(SourceObservation.data_mode == EvidenceItem.data_mode)
        .where(DataSource.data_mode == SourceObservation.data_mode)
        .order_by(EvidenceItem.observed_at.desc(), EvidenceItem.evidence_id)
    ).all()
    return [
        {
            "source_client_id": client_by_profile[evidence.profile_id]["source_client_id"],
            "client_name": client_by_profile[evidence.profile_id]["display_name"],
            "note": evidence.exact_excerpt,
            "source_name": source_name,
            "locator": evidence.locator,
            "data_mode": evidence.data_mode,
            "as_of_date": evidence.as_of_date.isoformat() if evidence.as_of_date else None,
            "observed_at": _timestamp(evidence.observed_at),
        }
        for evidence, source_name in rows
    ]


def _company_profile(clients: list[dict[str, Any]], company_fields: list[str]) -> list[dict[str, Any]]:
    source_fields = {"client_name": "display_name"}
    return [
        {field: client.get(source_fields.get(field, field)) for field in company_fields}
        for client in clients
    ]


def _product_intersections(
    clients: list[dict[str, Any]], selected_codes: list[str], products: dict[str, Product],
) -> list[dict[str, Any]]:
    intersections = []
    for index, first_code in enumerate(selected_codes):
        for second_code in selected_codes[index + 1:]:
            first = products.get(first_code)
            second = products.get(second_code)
            counts = {
                "both_present": 0,
                "first_present_second_absent": 0,
                "first_present_second_disconnected": 0,
                "first_present_second_unknown": 0,
                "first_present_second_not_observed": 0,
                "second_present_first_absent": 0,
                "second_present_first_disconnected": 0,
                "second_present_first_unknown": 0,
                "second_present_first_not_observed": 0,
            }
            for client in clients:
                first_state = client["product_states"].get(first_code, {}).get("state", "not_observed")
                second_state = client["product_states"].get(second_code, {}).get("state", "not_observed")
                if first_state == second_state == "present":
                    counts["both_present"] += 1
                if first_state == "present":
                    key = f"first_present_second_{second_state}"
                    if key in counts:
                        counts[key] += 1
                if second_state == "present":
                    key = f"second_present_first_{first_state}"
                    if key in counts:
                        counts[key] += 1
            intersections.append({
                "first_code": first_code,
                "first_product": first.name if first else first_code,
                "second_code": second_code,
                "second_product": second.name if second else second_code,
                "total_companies": len(clients),
                **counts,
                "explicit_gap_count": counts["first_present_second_absent"]
                    + counts["first_present_second_disconnected"]
                    + counts["second_present_first_absent"]
                    + counts["second_present_first_disconnected"],
            })
    return sorted(intersections, key=lambda row: (-row["explicit_gap_count"], -row["both_present"], row["first_product"], row["second_product"]))


def _manager_notes(
    session: Session,
    *,
    snapshot_id: UUID,
    clients: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    selected_clients = {client["client_id"]: client for client in clients}
    if not selected_clients:
        return []
    feedback_rows = session.execute(
        select(CardFeedback, EvidenceCard.client_id)
        .join(EvidenceCard, EvidenceCard.card_id == CardFeedback.card_id)
        .join(AnalysisRun, AnalysisRun.run_id == EvidenceCard.run_id)
        .where(EvidenceCard.snapshot_id == snapshot_id)
        .where(EvidenceCard.client_id.in_(selected_clients))
        .where(AnalysisRun.run_kind == "card", AnalysisRun.status == "succeeded")
        .order_by(CardFeedback.created_at.desc(), CardFeedback.feedback_id.desc())
    ).all()
    return [
        {
            "source_client_id": selected_clients[client_id]["source_client_id"],
            "client_name": selected_clients[client_id]["display_name"],
            "choice": feedback.choice,
            "reason": feedback.reason,
            "demo_role": feedback.demo_role,
            "card_id": str(feedback.card_id),
            "feedback_id": str(feedback.feedback_id),
            "created_at": _timestamp(feedback.created_at),
        }
        for feedback, client_id in feedback_rows
    ]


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
