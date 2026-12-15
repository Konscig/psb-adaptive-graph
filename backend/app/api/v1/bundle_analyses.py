"""Synthetic-only aggregate DMS and NS co-occurrence endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.domain.filters import FilterValidationError
from app.persistence.database import get_session
from app.schemas.bundles import BundleAnalysisRequest
from app.services.bundle_analysis_service import (
    BundleAnalysisError,
    create_bundle_analysis,
    get_bundle_analysis,
    list_bundle_analyses,
)
from app.services.coverage_service import CoverageError

router = APIRouter(prefix="/api/v1/bundle-analyses", tags=["bundle analyses"])


@router.post("", status_code=201)
def create_bundle(request: BundleAnalysisRequest, session: Session = Depends(get_session)):
    try:
        return create_bundle_analysis(
            session,
            request.snapshot_id,
            low_n=request.low_n,
            filters=request.filters,
            demo_role=request.demo_role,
        )
    except (BundleAnalysisError, CoverageError, FilterValidationError) as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": str(exc)}) from exc


@router.get("")
def bundle_history(
    snapshot_id: UUID | None = None,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    session: Session = Depends(get_session),
):
    return list_bundle_analyses(session, snapshot_id=snapshot_id, page=page, limit=limit)


@router.get("/{run_id}")
def read_bundle(run_id: UUID, session: Session = Depends(get_session)):
    result = get_bundle_analysis(session, run_id)
    if result is None:
        raise HTTPException(status_code=404, detail={"code": "BUNDLE_NOT_FOUND", "message": "Bundle run was not found"})
    return result
