"""Download a graph export for the current synthetic filter state."""

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.domain.filters import FilterValidationError
from app.persistence.database import get_session
from app.schemas.reports import GraphExportRequest
from app.services.coverage_service import CoverageError
from app.services.export_service import ExportServiceError, export_graph

router = APIRouter(prefix="/api/v1/exports", tags=["exports"])


@router.post("")
def create_graph_export(request: GraphExportRequest, session: Session = Depends(get_session)):
    try:
        content, media_type, filename = export_graph(
            session,
            snapshot_id=request.snapshot_id,
            filters=request.filters,
            filters_hash=request.filters_hash,
            group_by=request.group_by,
            level=request.level,
            include_context=request.include_context,
            highlighted_client_id=request.highlighted_client_id,
            output_format=request.format,
            selected_fields=request.selected_fields,
            demo_role=request.demo_role,
        )
    except (ExportServiceError, CoverageError, FilterValidationError) as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": str(exc)}) from exc
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
