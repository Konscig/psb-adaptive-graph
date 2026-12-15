"""Synthetic upload preview endpoints."""

import json
import time
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from starlette.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.persistence.database import get_session
from app.services.event_service import record_event
from app.services.import_parser import UploadParseError
from app.services.import_preview_service import (
    ImportPreviewExpired,
    ImportPreviewNotFound,
    get_import_preview,
    preview_import,
)
from app.settings import settings

router = APIRouter(prefix="/api/v1/imports", tags=["imports"])


@router.post("/preview", status_code=201)
async def create_preview(
    file: UploadFile = File(...),
    column_mapping: str | None = Form(default=None),
    extraction_mode: str = Form(default="auto"),
    session: Session = Depends(get_session),
):
    filename = file.filename or "upload.csv"
    content = await file.read(settings.max_upload_bytes + 1)
    await file.close()
    mapping = None
    if column_mapping:
        try:
            mapping = json.loads(column_mapping)
        except json.JSONDecodeError as exc:
            raise HTTPException(
                status_code=422,
                detail={"code": "COLUMN_MAPPING_INVALID", "message": "Column mapping must be a JSON object"},
            ) from exc
        if not isinstance(mapping, dict) or not all(isinstance(key, str) and isinstance(value, str) for key, value in mapping.items()):
            raise HTTPException(
                status_code=422,
                detail={"code": "COLUMN_MAPPING_INVALID", "message": "Column mapping must map field names to column names"},
            )

    return await run_in_threadpool(_create_preview, session, filename, content, mapping, extraction_mode)


def _create_preview(session: Session, filename: str, content: bytes, mapping: dict[str, str] | None, extraction_mode: str):
    operation_id = uuid4()
    started = record_event(
        session,
        operation_id=operation_id,
        event_type="imports.preview",
        phase="started",
        demo_role="administrator",
        parameters={"format": filename.rsplit(".", 1)[-1].lower()},
    )
    session.commit()
    start_time = time.monotonic()
    try:
        preview = preview_import(
            session,
            filename=filename,
            content=content,
            column_mapping=mapping,
            extraction_mode=extraction_mode,
        )
    except UploadParseError as exc:
        session.rollback()
        record_event(
            session,
            operation_id=operation_id,
            previous_event_id=started.event_id,
            event_type="imports.preview",
            phase="failed",
            demo_role="administrator",
            outcome_code=exc.code,
            duration_ms=int((time.monotonic() - start_time) * 1000),
            message_code=exc.code,
        )
        session.commit()
        status_code = {
            "UPLOAD_TOO_LARGE": 413,
            "ROW_LIMIT_EXCEEDED": 413,
            "XLSX_EXPANSION_LIMIT": 413,
            "XLSX_ARCHIVE_LIMIT": 413,
            "DOCX_EXPANSION_LIMIT": 413,
            "DOCX_ARCHIVE_LIMIT": 413,
            "PDF_PAGE_LIMIT": 413,
            "PDF_COMPLEXITY_LIMIT": 413,
            "DOCUMENT_INPUT_LIMIT": 413,
            "DOCUMENT_LLM_DISABLED": 503,
            "DOCUMENT_SYSTEM_PROMPT_LIMIT": 503,
            "DOCUMENT_LLM_UNAVAILABLE": 503,
            "DOCUMENT_LLM_INVALID_RESPONSE": 502,
            "DOCUMENT_NOT_APPROVED": 403,
        }.get(exc.code, 422)
        raise HTTPException(status_code=status_code, detail={"code": exc.code, "message": str(exc)}) from exc
    record_event(
        session,
        operation_id=operation_id,
        previous_event_id=started.event_id,
        event_type="imports.preview",
        phase="succeeded",
        demo_role="administrator",
        outcome_code="PREVIEW_CREATED",
        duration_ms=int((time.monotonic() - start_time) * 1000),
        parameters={"format": filename.rsplit(".", 1)[-1].lower()},
    )
    session.commit()
    return preview


@router.get("/preview/{preview_id}")
def read_preview(preview_id: str, session: Session = Depends(get_session)):
    try:
        return get_import_preview(session, preview_id)
    except ImportPreviewExpired as exc:
        raise HTTPException(status_code=410, detail={"code": "PREVIEW_EXPIRED", "message": str(exc)}) from exc
    except ImportPreviewNotFound as exc:
        raise HTTPException(status_code=404, detail={"code": "PREVIEW_NOT_FOUND", "message": str(exc)}) from exc
