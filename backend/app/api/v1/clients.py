"""Search synthetic clients within a selected snapshot."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.domain.filters import FilterValidationError
from app.persistence.database import get_session
from app.services.coverage_service import CoverageError, select_coverage_clients
from app.api.v1.coverage import _query_filters

router = APIRouter(prefix="/api/v1/clients", tags=["clients"])


@router.get("")
def search_clients(
    snapshot_id: UUID,
    q: str = Query(default="", max_length=200),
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
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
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
    try:
        selection = select_coverage_clients(session, snapshot_id, filters=filters)
    except (CoverageError, FilterValidationError) as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": str(exc)}) from exc

    query = q.strip().casefold()
    matched = [
        client
        for client in selection.clients
        if not query
        or query in client["display_name"].casefold()
        or query in client["source_client_id"].casefold()
        or (client["inn"] and query in client["inn"].casefold())
    ]
    total = len(matched)
    items = [
        {
            "client_id": str(client["client_id"]),
            "source_client_id": client["source_client_id"],
            "inn": client["inn"],
            "display_name": client["display_name"],
            "region": client["region"],
            "segment": client["segment"],
            "activity_type": client["activity_type"],
            "dms_state": client["dms_state"],
            "data_mode": "synthetic",
        }
        for client in matched[(page - 1) * limit : page * limit]
    ]
    return {
        "items": items,
        "page": page,
        "limit": limit,
        "total": total,
        "applied_filters": selection.applied_filters,
        "filters_hash": selection.filters_hash,
        "excluded_by_unknown": selection.excluded_by_unknown,
    }
