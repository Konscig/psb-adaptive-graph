"""Synthetic snapshot comparison endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.domain.filters import FilterValidationError
from app.persistence.database import get_session
from app.schemas.comparisons import ComparisonRequest
from app.services.comparison_service import ComparisonError, create_comparison, get_comparison
from app.services.coverage_service import CoverageError

router = APIRouter(prefix="/api/v1/comparisons", tags=["comparisons"])


@router.post("", status_code=201)
def create_comparison_endpoint(request: ComparisonRequest, session: Session = Depends(get_session)):
    try:
        return create_comparison(
            session,
            request.left_snapshot_id,
            request.right_snapshot_id,
            filters=request.filters,
            demo_role=request.demo_role,
        )
    except (ComparisonError, CoverageError, FilterValidationError) as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": str(exc)}) from exc


@router.get("/{run_id}")
def read_comparison(run_id: UUID, session: Session = Depends(get_session)):
    result = get_comparison(session, run_id)
    if result is None:
        raise HTTPException(status_code=404, detail={"code": "COMPARISON_NOT_FOUND", "message": "Comparison was not found"})
    return result
