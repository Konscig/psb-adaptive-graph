"""Paginated safe-metadata event journal endpoints."""

from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import cast, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from app.persistence.database import get_session
from app.persistence.models import SystemEvent
from app.schemas.events import EventInteractionRequest
from app.services.event_service import record_event

router = APIRouter(prefix="/api/v1/events", tags=["event journal"])


def _serialize_event(event: SystemEvent) -> dict:
    return {
        "event_id": str(event.event_id),
        "operation_id": str(event.operation_id),
        "event_type": event.event_type,
        "phase": event.phase,
        "occurred_at": (event.occurred_at or datetime.now(UTC)).isoformat(),
        "demo_role": event.demo_role,
        "snapshot_ids": event.snapshot_ids,
        "snapshot_versions": event.snapshot_versions,
        "analysis_run_id": str(event.analysis_run_id) if event.analysis_run_id else None,
        "report_id": str(event.report_id) if event.report_id else None,
        "import_report_id": str(event.import_report_id) if event.import_report_id else None,
        "previous_event_id": str(event.previous_event_id) if event.previous_event_id else None,
        "outcome_code": event.outcome_code,
        "duration_ms": event.duration_ms,
        "message_code": event.message_code,
        "parameters": event.parameters_json,
    }


@router.get("")
def list_events(
    event_type: str | None = Query(default=None, min_length=1, max_length=120, pattern=r"^[a-z0-9_.-]+$"),
    phase: str | None = Query(default=None, pattern="^(started|succeeded|failed)$"),
    demo_role: str | None = Query(default=None, pattern="^[a-z_]+$"),
    snapshot_id: UUID | None = None,
    outcome_code: str | None = Query(default=None, min_length=1, max_length=100, pattern="^[A-Z0-9_]+$"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    session: Session = Depends(get_session),
):
    query = select(SystemEvent)
    if event_type:
        query = query.where(SystemEvent.event_type == event_type)
    if phase:
        query = query.where(SystemEvent.phase == phase)
    if demo_role:
        query = query.where(SystemEvent.demo_role == demo_role)
    if snapshot_id:
        dialect = session.get_bind().dialect.name
        if dialect == "postgresql":
            query = query.where(SystemEvent.snapshot_ids.op("@>")(cast([str(snapshot_id)], JSONB)))
        else:
            snapshot_values = func.json_each(SystemEvent.snapshot_ids).table_valued("key", "value").alias("event_snapshot_ids")
            query = query.where(
                select(1)
                .select_from(snapshot_values)
                .where(snapshot_values.c.value == str(snapshot_id))
                .exists()
            )
    if outcome_code:
        query = query.where(SystemEvent.outcome_code == outcome_code)
    total = session.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = session.scalars(
        query.order_by(SystemEvent.occurred_at.desc(), SystemEvent.event_id.desc())
        .offset((page - 1) * limit)
        .limit(limit)
    )
    return {"items": [_serialize_event(item) for item in rows], "page": page, "limit": limit, "total": total}


@router.post("/interactions", status_code=201)
def create_interaction_event(request: EventInteractionRequest, session: Session = Depends(get_session)):
    snapshot_ids = [request.snapshot_id] if request.snapshot_id else []
    snapshot_versions = []
    if request.snapshot_id and request.snapshot_version:
        snapshot_versions.append({"snapshot_id": str(request.snapshot_id), "version": request.snapshot_version})
    parameters = {
        "snapshot_id": str(request.snapshot_id) if request.snapshot_id else None,
        "snapshot_version": request.snapshot_version,
        "filters_hash": request.filters_hash,
        "resource_id": str(request.resource_id) if request.resource_id else None,
        "data_mode": request.data_mode,
    }
    event = record_event(
        session,
        event_type=request.event_type,
        phase="succeeded",
        demo_role=request.demo_role,
        snapshot_ids=snapshot_ids,
        snapshot_versions=snapshot_versions,
        outcome_code=request.event_type.upper().replace(".", "_"),
        parameters=parameters,
    )
    session.commit()
    return _serialize_event(event)


@router.get("/{event_id}")
def read_event(event_id: UUID, session: Session = Depends(get_session)):
    event = session.get(SystemEvent, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail={"code": "EVENT_NOT_FOUND", "message": "Event was not found"})
    return _serialize_event(event)
