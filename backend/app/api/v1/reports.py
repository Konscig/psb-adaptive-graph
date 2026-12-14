"""Create and retrieve saved synthetic analytical reports."""

from mimetypes import guess_type
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.persistence.database import get_session
from app.schemas.reports import ReportCreateRequest
from app.services.report_service import ReportServiceError, create_report, get_report, get_report_file, list_reports
from app.services.coverage_service import CoverageError
from app.domain.filters import FilterValidationError

router = APIRouter(prefix="/api/v1/reports", tags=["reports"])


@router.post("", status_code=201)
def create_report_route(request: ReportCreateRequest, session: Session = Depends(get_session)):
    try:
        return create_report(
            session,
            source_kind=request.source_kind,
            snapshot_id=request.snapshot_id,
            run_id=request.run_id,
            filters=request.filters,
            filters_hash=request.filters_hash,
            output_format=request.format,
            selected_fields=request.selected_fields,
            demo_role=request.demo_role,
            company_fields=request.company_fields,
        )
    except (ReportServiceError, CoverageError, FilterValidationError) as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": str(exc)}) from exc


@router.get("")
def reports_history(
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    session: Session = Depends(get_session),
):
    return list_reports(session, page=page, limit=limit)


@router.get("/{report_id}/file")
def download_report(report_id: UUID, session: Session = Depends(get_session)):
    file = get_report_file(session, report_id)
    if file is None:
        raise HTTPException(status_code=404, detail={"code": "REPORT_FILE_NOT_FOUND", "message": "Report file was not found"})
    path, output_format = file
    media_type = guess_type(path.name)[0] or "application/octet-stream"
    return FileResponse(path, media_type=media_type, filename=path.name)


@router.get("/{report_id}")
def read_report(report_id: UUID, session: Session = Depends(get_session)):
    report = get_report(session, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail={"code": "REPORT_NOT_FOUND", "message": "Report was not found"})
    return report
