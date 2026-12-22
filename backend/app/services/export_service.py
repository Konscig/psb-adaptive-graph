"""Generate graph exports from the selected synthetic snapshot and filters."""

import time
import hashlib
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.domain.data_mode import assert_workflow_data_mode
from app.domain.filters import FilterValidationError
from app.persistence.models import DataSnapshot
from app.services.coverage_service import GROUP_FIELDS, CoverageError, aggregate_clients, select_coverage_clients
from app.services.event_service import record_event
from app.services.report_renderers import render_graph_export


class ExportServiceError(ValueError):
    """A graph export request does not match its displayed result."""

    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


_STATE_FIELDS = {"present": "present", "absent": "absent", "disconnected": "disconnected", "unknown": "unknown"}


def export_graph(
    session: Session,
    *,
    snapshot_id: UUID,
    filters: dict[str, Any],
    filters_hash: str,
    group_by: str,
    level: str,
    include_context: bool,
    highlighted_client_id: str | None,
    output_format: str,
    selected_fields: list[str],
    demo_role: str,
) -> tuple[bytes, str, str]:
    try:
        assert_workflow_data_mode("synthetic", "export")
        selection = select_coverage_clients(session, snapshot_id, filters=filters)
    except FilterValidationError:
        raise
    snapshot = session.get(DataSnapshot, snapshot_id)
    if snapshot is None:
        raise CoverageError("SNAPSHOT_NOT_FOUND", "Snapshot was not found", 404)
    if selection.filters_hash != filters_hash.lower():
        raise ExportServiceError("FILTERS_MISMATCH", "The export filters do not match the displayed result", 409)
    if len(set(selected_fields)) != len(selected_fields):
        raise ExportServiceError("GRAPH_FIELDS_INVALID", "Selected graph fields must be unique")
    group_field = GROUP_FIELDS.get(group_by)
    if group_field is None or level not in {"groups", "clients"}:
        raise ExportServiceError("GRAPH_STATE_INVALID", "The selected graph state is invalid")

    aggregates = aggregate_clients(selection.clients, group_by=group_by)
    show_clients = level == "clients" and len(selection.clients) <= 2_000
    nodes, edges = _graph_nodes(selection.clients, aggregates, group_field, include_context, selected_fields) if show_clients else _group_nodes(aggregates)
    payload = {
        "snapshot_date": snapshot.snapshot_date.isoformat(),
        "snapshot_version": snapshot.version,
        "group_by": group_by,
        "level": "clients" if show_clients else "groups",
        "include_context": include_context,
        "highlighted_client_id": highlighted_client_id,
        "nodes": nodes,
        "edges": edges,
        "selected_fields": selected_fields,
        "aggregates": aggregates,
        "export_values": _export_values(aggregates, selected_fields),
        "applied_filters": selection.applied_filters,
        "filters_hash": selection.filters_hash,
        "data_mode": "synthetic",
    }
    operation_id = uuid4()
    started_at = time.monotonic()
    event_parameters = {
        "snapshot_id": str(snapshot.snapshot_id),
        "snapshot_version": snapshot.version,
        "filters_hash": selection.filters_hash,
        "format": output_format,
        "selected_fields": selected_fields,
        "data_mode": "synthetic",
    }
    started = record_event(
        session,
        operation_id=operation_id,
        event_type="exports.graph",
        phase="started",
        demo_role=demo_role,
        snapshot_ids=[snapshot.snapshot_id],
        snapshot_versions=[{"snapshot_id": str(snapshot.snapshot_id), "snapshot_date": snapshot.snapshot_date.isoformat(), "version": snapshot.version}],
        parameters=event_parameters,
    )
    session.commit()
    try:
        content = render_graph_export(payload, output_format)
    except Exception as exc:
        session.rollback()
        record_event(
            session,
            operation_id=operation_id,
            previous_event_id=started.event_id,
            event_type="exports.graph",
            phase="failed",
            demo_role=demo_role,
            snapshot_ids=[snapshot.snapshot_id],
            outcome_code="EXPORT_RENDER_FAILED",
            duration_ms=int((time.monotonic() - started_at) * 1000),
            message_code="EXPORT_RENDER_FAILED",
            parameters=event_parameters,
        )
        session.commit()
        raise ExportServiceError("EXPORT_RENDER_FAILED", "Graph export could not be rendered", 503) from exc

    record_event(
        session,
        operation_id=operation_id,
        previous_event_id=started.event_id,
        event_type="exports.graph",
        phase="succeeded",
        demo_role=demo_role,
        snapshot_ids=[snapshot.snapshot_id],
        snapshot_versions=[{"snapshot_id": str(snapshot.snapshot_id), "snapshot_date": snapshot.snapshot_date.isoformat(), "version": snapshot.version}],
        outcome_code="GRAPH_EXPORTED",
        duration_ms=int((time.monotonic() - started_at) * 1000),
        parameters=event_parameters,
    )
    session.commit()
    mime = {
        "svg": "image/svg+xml",
        "png": "image/png",
        "pdf": "application/pdf",
        "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    }[output_format]
    return content, mime, f"coverage-{snapshot.snapshot_date}.{output_format}"


def _export_values(rows: list[dict[str, Any]], fields: list[str]) -> list[dict[str, Any]]:
    return [{field: row.get(field) for field in fields} for row in rows]


def _group_nodes(aggregates: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    return (
        [
            {"id": f"group:{index}", "type": "group", "label": row["group"], "metrics": {key: value for key, value in row.items() if key != "group"}, "data_mode": "synthetic"}
            for index, row in enumerate(aggregates)
        ] + [{"id": "product:NBS-DMS", "type": "product", "label": "ДМС", "data_mode": "synthetic"}],
        [],
    )


def _graph_nodes(
    clients: list[dict[str, Any]],
    aggregates: list[dict[str, Any]],
    group_field: str,
    include_context: bool,
    selected_fields: list[str],
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    group_ids = {str(row["group"]): f"group:{index}" for index, row in enumerate(aggregates)}
    nodes = [
        {"id": group_ids[str(row["group"])], "type": "group", "label": str(row["group"]), "metrics": {key: value for key, value in row.items() if key != "group"}, "data_mode": "synthetic"}
        for row in aggregates
    ]
    nodes.append({"id": "product:NBS-DMS", "type": "product", "label": "ДМС", "data_mode": "synthetic"})
    edges: list[dict[str, str]] = []
    bank_tokens: set[str] = set()
    ordered_clients = sorted(
        clients,
        key=lambda client: (
            str(client.get(group_field) or "Не указано"),
            str(client.get("display_name") or ""),
            str(client.get("source_client_id") or ""),
        ),
    )
    for index, client in enumerate(ordered_clients):
        group_label = str(client[group_field]) if client[group_field] else "Не указано"
        client_node_id = f"client:{index}"
        nodes.append({
            "id": client_node_id,
            "type": "client",
            "label": client["display_name"],
            "source_client_id": client["source_client_id"],
            "dms_state": client["dms_state"],
            "group": group_label,
            "data_mode": "synthetic",
        })
        if group_label in group_ids:
            edges.append({"source": client_node_id, "target": group_ids[group_label], "type": "member_of"})
        if client["dms_state"] == "present":
            edges.append({"source": client_node_id, "target": "product:NBS-DMS", "type": "uses_product"})
        if include_context and "context_products" in selected_fields:
            for token in client.get("bank_product_context") or []:
                bank_tokens.add(token)
                edges.append({"source": client_node_id, "target": f"bank-product:{_slug(token)}", "type": "has_context_product"})
    for token in sorted(bank_tokens):
        nodes.append({"id": f"bank-product:{_slug(token)}", "type": "bank_product", "label": token, "data_mode": "synthetic"})
    return nodes, edges


def _slug(value: str) -> str:
    return hashlib.sha1(value.encode("utf-8")).hexdigest()[:12]
