"""Synthetic DMS coverage graph and aggregate endpoint."""

from typing import Literal
import time
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.domain.filters import FilterValidationError
from app.persistence.database import get_session
from app.persistence.models import DataSnapshot
from app.services.event_service import record_event
from app.services.coverage_service import (
    GROUP_FIELDS,
    CoverageError,
    aggregate_clients,
    select_coverage_clients,
)
from app.services.graph_aggregation import aggregate_large_graph

router = APIRouter(prefix="/api/v1/coverage", tags=["coverage"])

_STATE_LABELS = {
    "present": {"state": "present", "label": "Есть", "cue": "галочка"},
    "absent": {"state": "absent", "label": "Не обнаружен", "cue": "минус"},
    "disconnected": {"state": "disconnected", "label": "Отключён", "cue": "стрелка"},
    "unknown": {"state": "unknown", "label": "Неизвестно", "cue": "вопрос"},
}


@router.get("/graph")
def coverage_graph(
    snapshot_id: UUID,
    region: list[str] | None = Query(default=None),
    city: list[str] | None = Query(default=None),
    segment: list[str] | None = Query(default=None),
    activity_type: list[str] | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    dms_state: list[str] | None = Query(default=None),
    context_product: list[str] | None = Query(default=None),
    employees_min: int | None = Query(default=None, ge=0),
    employees_max: int | None = Query(default=None, ge=0),
    match_unknown_attributes: bool = Query(default=False),
    group_by: Literal["region", "regional_center", "segment", "city", "activity_type"] = "region",
    level: Literal["groups", "clients"] = "groups",
    group: str | None = Query(default=None, max_length=240),
    include_context: bool = False,
    session: Session = Depends(get_session),
):
    filters = _query_filters(
        region=region,
        city=city,
        segment=segment,
        activity_type=activity_type,
        is_active=is_active,
        dms_state=dms_state,
        context_product=context_product,
        employees_min=employees_min,
        employees_max=employees_max,
        match_unknown_attributes=match_unknown_attributes,
    )
    operation_id = uuid4()
    started_at = time.monotonic()
    started = record_event(
        session,
        operation_id=operation_id,
        event_type="coverage.run",
        phase="started",
        snapshot_ids=[snapshot_id],
        parameters={"snapshot_id": str(snapshot_id), "data_mode": "synthetic"},
    )
    session.commit()
    try:
        selection = select_coverage_clients(
            session,
            snapshot_id,
            filters=filters,
            group_by=group_by,
            group=group if level == "clients" else None,
        )
    except (CoverageError, FilterValidationError) as exc:
        session.rollback()
        record_event(
            session,
            operation_id=operation_id,
            previous_event_id=started.event_id,
            event_type="coverage.run",
            phase="failed",
            snapshot_ids=[snapshot_id],
            outcome_code=exc.code,
            duration_ms=int((time.monotonic() - started_at) * 1000),
            message_code=exc.code,
            parameters={"snapshot_id": str(snapshot_id), "data_mode": "synthetic"},
        )
        session.commit()
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": str(exc)}) from exc

    aggregates = aggregate_clients(selection.clients, group_by=group_by)
    group_nodes: dict[str, dict[str, object]] = {}
    group_field = GROUP_FIELDS[group_by]
    for aggregate in aggregates:
        label = str(aggregate["group"])
        group_nodes[label] = {
            "id": f"group:{_slug(label)}",
            "type": "group",
            "label": label,
            **{key: aggregate[key] for key in ("present", "absent", "disconnected", "unknown", "total")},
        }

    dms_node = {"id": "product:NBS-DMS", "type": "product", "label": "ДМС", "data_mode": "synthetic"}
    if level == "groups":
        nodes: list[dict[str, object]] = list(group_nodes.values()) + [dms_node]
        edges: list[dict[str, object]] = []
    else:
        nodes = list(group_nodes.values()) + [dms_node]
        edges = []
        for client in selection.clients:
            client_node_id = f"client:{client['source_client_id']}"
            nodes.append(
                {
                    "id": client_node_id,
                    "type": "client",
                    "client_id": str(client["client_id"]),
                    "source_client_id": client["source_client_id"],
                    "inn": client["inn"],
                    "label": client["display_name"],
                    "dms_state": client["dms_state"],
                    "region": client["region"],
                    "segment": client["segment"],
                    "data_mode": "synthetic",
                }
            )
            group_label = str(client[group_field]) if client[group_field] else "Не указано"
            if group_label in group_nodes:
                edges.append({"source": client_node_id, "target": group_nodes[group_label]["id"], "type": "member_of"})
            if client["dms_state"] == "present":
                edges.append({"source": client_node_id, "target": dms_node["id"], "type": "uses_product"})
            if include_context:
                for context_product in sorted(client["bank_product_context"] or []):
                    bank_node_id = f"bank-product:{_slug(context_product)}"
                    if not any(node["id"] == bank_node_id for node in nodes):
                        nodes.append({
                            "id": bank_node_id,
                            "type": "bank_product",
                            "label": _context_label(context_product),
                            "data_mode": "synthetic",
                        })
                    edges.append({"source": client_node_id, "target": bank_node_id, "type": "has_context_product"})

    graph = {
        "snapshot_id": str(snapshot_id),
        "group_by": group_by,
        "level": level,
        "nodes": nodes,
        "edges": edges,
        "aggregates": aggregates,
        "legend": list(_STATE_LABELS.values()),
        "applied_filters": selection.applied_filters,
        "filters_hash": selection.filters_hash,
        "excluded_by_unknown": selection.excluded_by_unknown,
        "truncated": False,
        "aggregated": False,
    }
    result = aggregate_large_graph(graph)
    snapshot = session.get(DataSnapshot, snapshot_id)
    record_event(
        session,
        operation_id=operation_id,
        previous_event_id=started.event_id,
        event_type="coverage.run",
        phase="succeeded",
        snapshot_ids=[snapshot_id],
        snapshot_versions=[{
            "snapshot_id": str(snapshot_id),
            "snapshot_date": snapshot.snapshot_date.isoformat(),
            "version": snapshot.version,
        }] if snapshot else [],
        outcome_code="COVERAGE_READY",
        duration_ms=int((time.monotonic() - started_at) * 1000),
        parameters={"snapshot_id": str(snapshot_id), "filters_hash": selection.filters_hash, "data_mode": "synthetic"},
    )
    session.commit()
    return result


def _query_filters(
    *,
    region: list[str] | None,
    city: list[str] | None,
    segment: list[str] | None,
    activity_type: list[str] | None,
    is_active: bool | None,
    dms_state: list[str] | None,
    context_product: list[str] | None,
    employees_min: int | None,
    employees_max: int | None,
    match_unknown_attributes: bool,
) -> dict[str, object]:
    filters: dict[str, object] = {"match_unknown_attributes": match_unknown_attributes}
    for api_name, filter_name, values in (
        ("region", "regional_centers", region),
        ("city", "cities", city),
        ("segment", "segments", segment),
        ("activity_type", "activity_types", activity_type),
        ("dms_state", "dms_states", dms_state),
    ):
        if values:
            filters[filter_name] = values
    if is_active is not None:
        filters["is_active"] = is_active
    if context_product:
        filters["context_products"] = [_parse_context_filter(value) for value in context_product]
    if employees_min is not None or employees_max is not None:
        filters["employee_count"] = {"min": employees_min, "max": employees_max}
    return filters


def _parse_context_filter(value: str) -> dict[str, str]:
    product_id, separator, state = value.rpartition(":")
    if not separator:
        product_id, state = value, "present"
    return {"product_id": product_id, "state": state}


def _slug(value: str) -> str:
    import hashlib

    return hashlib.sha1(value.encode("utf-8")).hexdigest()[:12]


def _context_label(value: str) -> str:
    labels = {"synthetic-settlement-account": "Расчётный счёт (контекст)"}
    return labels.get(value, value)
