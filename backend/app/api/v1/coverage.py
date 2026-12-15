"""Synthetic DMS coverage graph and aggregate endpoint."""

from typing import Literal
import time
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.filters import FilterValidationError
from app.persistence.database import get_session
from app.persistence.models import DataSnapshot, Product
from app.services.event_service import record_event
from app.services.coverage_service import (
    GROUP_FIELDS,
    CoverageError,
    CoverageSelection,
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
    product_code: list[str] | None = Query(default=None),
    group_by: Literal["region", "regional_center", "segment", "city", "activity_type"] = "region",
    level: Literal["groups", "clients"] = "groups",
    group: str | None = Query(default=None, max_length=240),
    include_context: bool = False,
    q: str | None = Query(default=None, max_length=200),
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
        product_code=product_code,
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

    if q and q.strip():
        query = " ".join(q.casefold().replace("ё", "е").split())

        def matches(client: dict[str, object]) -> bool:
            haystack = " ".join(
                str(value or "") for value in (
                    client.get("display_name"), client.get("source_client_id"), client.get("inn"),
                )
            ).casefold().replace("ё", "е")
            return query in haystack

        selection = CoverageSelection(
            clients=[client for client in selection.clients if matches(client)],
            applied_filters=selection.applied_filters,
            filters_hash=selection.filters_hash,
            excluded_by_unknown=selection.excluded_by_unknown,
        )

    aggregates = aggregate_clients(selection.clients, group_by=group_by)
    selected_codes = selection.applied_filters.get("product_codes") or ["NBS-DMS"]
    selected_products = list(
        session.scalars(select(Product).where(Product.code.in_(selected_codes)).order_by(Product.product_kind, Product.name))
    )
    product_summaries = [_product_summary(product, selection.clients) for product in selected_products]
    product_nodes = [
        {
            "id": f"product:{product.code}",
            "type": "product",
            "code": product.code,
            "kind": product.product_kind,
            "category": (product.metadata_json or {}).get("category"),
            "label": product.name,
            **{key: summary[key] for key in ("total", "present", "absent", "disconnected", "unknown", "not_observed", "observed_count", "known_count", "share")},
            "data_mode": "synthetic",
        }
        for product, summary in zip(selected_products, product_summaries, strict=True)
    ]
    if level == "groups":
        group_nodes: dict[str, dict[str, object]] = {}
        group_field = GROUP_FIELDS[group_by]
        for aggregate in aggregates:
            label = str(aggregate["group"])
            group_nodes[label] = {
                "id": f"group:{_slug(label)}",
                "type": "group",
                "label": label,
                **{key: aggregate[key] for key in ("present", "absent", "disconnected", "unknown", "total", "known_count", "observed_share")},
            }
        nodes: list[dict[str, object]] = list(group_nodes.values()) + product_nodes
        edges: list[dict[str, object]] = [
            {"source": group_node["id"], "target": product_node["id"], "type": "group_summary"}
            for group_node in group_nodes.values()
            for product_node in product_nodes
        ]
    else:
        nodes = product_nodes
        edges = []
        products_by_code = {product.code: product for product in selected_products}
        ordered_clients = sorted(
            selection.clients,
            key=lambda client: (
                0 if (
                    any(state.get("state") == "present" for state in (client.get("product_states") or {}).values())
                    or client.get("is_active")
                ) else 1,
                -sum(1 for state in (client.get("product_states") or {}).values() if state.get("state") == "present"),
                0 if client.get("is_active") else 1,
                client.get("source_client_id") or "",
            ),
        )
        for client in ordered_clients:
            connected_count = sum(
                1 for state in (client.get("product_states") or {}).values() if state.get("state") == "present"
            )
            client_node_id = f"client:{client['source_client_id']}"
            selected_states: list[dict[str, object]] = []
            for code in selected_codes:
                state = client["product_states"].get(code)
                if state is None:
                    product = products_by_code[code]
                    state = {
                        "code": code,
                        "name": product.name,
                        "kind": product.product_kind,
                        "category": (product.metadata_json or {}).get("category"),
                        "state": "not_observed",
                        "connected_at": None,
                        "disconnected_at": None,
                    }
                selected_states.append(state)
                if state["state"] != "not_observed":
                    edges.append({
                        "source": client_node_id,
                        "target": f"product:{code}",
                        "type": "product_state",
                        "state": state["state"],
                    })
            nodes.append(
                {
                    "id": client_node_id,
                    "type": "client",
                    "client_id": str(client["client_id"]),
                    "source_client_id": client["source_client_id"],
                    "inn": client["inn"],
                    "label": client["display_name"],
                    "region": client["region"],
                    "segment": client["segment"],
                    "city": client["city"],
                    "activity_type": client["activity_type"],
                    "employee_count": client["employee_count"],
                    "is_active": client["is_active"],
                    "connected_product_count": connected_count,
                    "product_states": selected_states,
                    "data_mode": "synthetic",
                }
            )

    graph = {
        "snapshot_id": str(snapshot_id),
        "group_by": group_by,
        "level": level,
        "nodes": nodes,
        "edges": edges,
        "aggregates": aggregates,
        "product_summaries": product_summaries,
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
    product_code: list[str] | None = None,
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
    if product_code:
        filters["product_codes"] = product_code
    return filters


def _product_summary(product: Product, clients: list[dict[str, object]]) -> dict[str, object]:
    counts = {state: 0 for state in ("present", "absent", "disconnected", "unknown", "not_observed")}
    for client in clients:
        state = client["product_states"].get(product.code, {}).get("state", "not_observed")
        counts[state] = counts.get(state, 0) + 1
    observed = len(clients) - counts["not_observed"]
    known = counts["present"] + counts["absent"] + counts["disconnected"]
    return {
        "code": product.code,
        "label": product.name,
        "kind": product.product_kind,
        "category": (product.metadata_json or {}).get("category"),
        "total": len(clients),
        **counts,
        "observed_count": observed,
        "known_count": known,
        "share": counts["present"] / known if known else None,
    }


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
