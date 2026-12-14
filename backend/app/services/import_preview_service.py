"""Import preview validation and 30-minute retention."""

from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy.orm import Session
from sqlalchemy import select

from app.persistence.models.imports import ImportPreview, ImportReport
from app.services.import_parser import ParsedUpload, UploadParseError, parse_upload
from app.services.product_catalog import resolve_catalog_product
from app.settings import settings

_MAX_ISSUES = 500
_ALIASES: dict[str, tuple[str, ...]] = {
    "source_client_id": ("client id", "client_id", "source client id", "source_client_id", "id клиента", "код клиента"),
    "inn": ("inn", "инн"),
    "client_name": ("name", "client name", "client_name", "company", "наименование", "название", "компания", "Название клиента", "Название компании"),
    "region": ("region", "регион", "Региональные центры", "Региональный центр"),
    "segment": ("segment", "сегмент", "сегмент клиента"),
    "city": ("city", "город", "город клиента"),
    "activity_type": ("activity type", "activity_type", "вид деятельности", "оквэд"),
    "employee_count": ("employee count", "employee_count", "численность", "количество сотрудников"),
    "dms_state": ("dms", "dms state", "dms_state", "дмс", "статус дмс"),
    "ns_state": ("ns", "ns state", "ns_state", "нс", "статус нс"),
    "dms_connected_at": ("dms connected at", "dms_connected_at", "дмс подключен с", "дмс подключен", "дата подключения дмс"),
    "dms_disconnected_at": ("dms disconnected at", "dms_disconnected_at", "дмс отключен с", "дмс отключен", "дата отключения дмс"),
    "ns_connected_at": ("ns connected at", "ns_connected_at", "нс подключен с", "нс подключен", "дата подключения нс"),
    "ns_disconnected_at": ("ns disconnected at", "ns_disconnected_at", "нс отключен с", "нс отключен", "дата отключения нс"),
    "nbs_product": ("nbs product", "nbs_product", "нбс", "продукт нбс", "небанковский продукт"),
    "nbs_subtype": ("nbs subtype", "nbs_subtype", "подтип нбс", "тип нбс"),
    "nbs_state": ("nbs state", "nbs_state", "статус нбс", "состояние нбс", "флаг продукта на клиенте"),
    "bank_product": ("bank product", "bank_product", "банковский продукт", "банковские продукты"),
    "bank_product_state": ("bank product state", "bank_product_state", "статус банковского продукта", "состояние банковского продукта"),
    "bank_product_present": ("bank product present", "bank_product_present", "флаг банковского продукта на клиенте", "наличие банковского продукта"),
    "bank_product_context": ("bank product context", "bank_product_context", "банковский контекст", "контекст банковских продуктов"),
    "connected_at": ("connected at", "connected_at", "дата подключения продукта", "дата подключения"),
    "disconnected_at": ("disconnected at", "disconnected_at", "дата отключения продукта", "дата отключения"),
    "is_active": ("is active", "is_active", "флаг активности клиента", "активность клиента"),
    "holding_flag": ("holding flag", "holding_flag", "флаг холдинга", "холдинг"),
    "snapshot_date": ("snapshot date", "snapshot_date", "дата среза", "дата"),
    "note": ("note", "notes", "заметка", "заметки", "заметка км", "комментарий км"),
}
_REQUIRED = frozenset({"source_client_id", "client_name"})
_STATE_ALIASES = {
    "present": "present",
    "есть": "present",
    "подключен": "present",
    "подключено": "present",
    "действует": "present",
    "да": "present",
    "yes": "present",
    "true": "present",
    "absent": "absent",
    "нет": "absent",
    "не подключен": "absent",
    "отсутствует": "absent",
    "не найден": "absent",
    "нет": "absent",
    "no": "absent",
    "false": "absent",
    "disconnected": "disconnected",
    "отключен": "disconnected",
    "unknown": "unknown",
    "неизвестно": "unknown",
}
_FREE_XLSX_HEADER_ERRORS = {"HEADER_MISSING", "BLANK_HEADER", "DUPLICATE_HEADERS", "XLSX_HEADER_MISSING"}


class ImportPreviewExpired(ValueError):
    """The temporary import preview has passed its 30-minute lifetime."""


class ImportPreviewNotFound(LookupError):
    """The requested import preview does not exist."""


def _normalize_header(value: str) -> str:
    return " ".join(value.strip().casefold().replace("ё", "е").replace("_", " ").split())


def propose_column_mapping(columns: list[str]) -> dict[str, str]:
    normalized = {_normalize_header(column): column for column in columns}
    mapping: dict[str, str] = {}
    for target, aliases in _ALIASES.items():
        for alias in aliases:
            source = normalized.get(_normalize_header(alias))
            if source is not None:
                mapping[target] = source
                break
    return mapping


def preview_import(
    session: Session,
    *,
    filename: str,
    content: bytes,
    column_mapping: dict[str, str] | None = None,
    extraction_mode: str = "auto",
    now: datetime | None = None,
) -> dict[str, object]:
    now = _as_utc(now or datetime.now(UTC))
    suffix = Path(filename).suffix.lower().removeprefix(".")
    parsed = _structured_upload(filename, suffix, content, column_mapping, extraction_mode)
    document = None
    if parsed is None:
        from app.services.document_import import extract_document_rows

        if not content:
            raise UploadParseError("EMPTY_FILE", "The uploaded file is empty")
        if len(content) > settings.max_upload_bytes:
            raise UploadParseError("UPLOAD_TOO_LARGE", "File exceeds the configured size limit")
        document = extract_document_rows(suffix, content)
        parsed = document.parsed
    purge_expired_previews(session, now=now)
    issues = list(parsed.parser_issues)
    if document is None:
        proposed_mapping = propose_column_mapping(parsed.columns)
        selected_mapping = column_mapping if column_mapping is not None else proposed_mapping
        _validate_mapping(parsed, selected_mapping, issues)
        mapped_columns = set(selected_mapping.values())
        ignored_columns = [column for column in parsed.columns if column not in mapped_columns]
        if ignored_columns:
            issues.append(_issue(
                "UNMAPPED_COLUMNS", "warning", None, None,
                "Колонки не участвуют в импорте и будут пропущены: " + ", ".join(ignored_columns),
            ))
        mapped_rows = _mapped_rows(parsed, selected_mapping)
        validation_mapping = selected_mapping
    else:
        proposed_mapping = selected_mapping = {}
        mapped_rows = parsed.rows
        validation_mapping = dict(zip(parsed.columns, parsed.columns, strict=True))
    _validate_rows(parsed, validation_mapping, mapped_rows, issues)
    document_metadata = {
        "extraction_method": "document",
        "field_sources": document.field_sources,
        "snapshot_date_sources": document.date_sources,
        "extraction_provenance": document.provenance,
    } if document is not None else {}
    issue_total = len(issues)
    blocking = any(issue["severity"] == "error" for issue in issues)
    preview_id = uuid4()
    expires_at = now + timedelta(seconds=min(max(settings.preview_ttl_seconds, 1), 30 * 60))
    snapshot = ImportPreview(
        preview_id=preview_id,
        created_at=now,
        expires_at=expires_at,
        temporary_path=None,
        upload_sha256=parsed.content_sha256,
        detected_columns=parsed.columns,
        proposed_mapping=proposed_mapping,
        preview_json={
            "filename": Path(filename).name,
            "delimiter": parsed.delimiter,
            "row_count": len(parsed.rows),
            "rows": mapped_rows,
            "row_numbers": parsed.row_numbers,
            "selected_mapping": selected_mapping,
            "suggested_snapshot_date": _suggest_date(mapped_rows),
            **document_metadata,
        },
        issue_summary={
            "issues": issues[:_MAX_ISSUES],
            "issues_total": issue_total,
            "warnings": sorted({str(issue["code"]) for issue in issues if issue["severity"] == "warning"}),
            "blocking": blocking,
        },
    )
    session.add(snapshot)
    session.commit()
    return _serialize_preview(snapshot)


def _structured_upload(
    filename: str, suffix: str, content: bytes, mapping: dict[str, str] | None, mode: str,
) -> ParsedUpload | None:
    if mode not in {"auto", "document"}:
        raise UploadParseError("EXTRACTION_MODE_INVALID", "Неизвестный режим извлечения")
    if mode == "document" and suffix not in {"xlsx", "docx", "pdf"}:
        raise UploadParseError("EXTRACTION_MODE_UNSUPPORTED", "Извлечение моделью доступно для XLSX, DOCX и PDF")
    if mapping is not None and (suffix in {"docx", "pdf"} or mode == "document"):
        raise UploadParseError("EXTRACTION_MAPPING_UNSUPPORTED", "Сопоставление колонок доступно только для табличного импорта")
    if mode == "document" or suffix in {"docx", "pdf"}:
        return None
    flexible_xlsx = suffix == "xlsx" and mapping is None
    try:
        parsed = parse_upload(filename, content, max_upload_bytes=settings.max_upload_bytes,
                              max_upload_rows=settings.max_upload_rows)
    except UploadParseError as exc:
        if flexible_xlsx and exc.code in _FREE_XLSX_HEADER_ERRORS:
            return None
        raise
    if flexible_xlsx and not _REQUIRED <= propose_column_mapping(parsed.columns).keys():
        return None
    return parsed


def get_import_preview(session: Session, preview_id: UUID | str, *, now: datetime | None = None) -> dict[str, object]:
    try:
        parsed_id = UUID(str(preview_id))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ImportPreviewNotFound("Import preview was not found") from exc
    preview = session.get(ImportPreview, parsed_id)
    if preview is None:
        raise ImportPreviewNotFound("Import preview was not found")
    now = _as_utc(now or datetime.now(UTC))
    if _as_utc(preview.expires_at) <= now:
        _purge_preview(session, preview)
        session.commit()
        raise ImportPreviewExpired("Import preview has expired")
    return _serialize_preview(preview)


def purge_expired_previews(session: Session, *, now: datetime | None = None) -> int:
    """Delete expired preview payloads and release their temporary files."""
    now = _as_utc(now or datetime.now(UTC))
    expired = list(session.scalars(select(ImportPreview).where(ImportPreview.expires_at <= now)))
    for preview in expired:
        _purge_preview(session, preview)
    if expired:
        session.flush()
    return len(expired)


def mark_preview_confirmed(session: Session, preview: ImportPreview, *, now: datetime | None = None) -> None:
    """Mark preview as consumed and remove any owned temporary file."""
    _delete_temporary_file(preview.temporary_path)
    preview.temporary_path = None
    preview.confirmed_at = _as_utc(now or datetime.now(UTC))
    session.add(preview)


def _validate_mapping(parsed: ParsedUpload, mapping: dict[str, str], issues: list[dict[str, object]]) -> None:
    allowed_targets = set(_ALIASES)
    for target, source in mapping.items():
        if target not in allowed_targets or source not in parsed.columns:
            issues.append(_issue("COLUMN_MAPPING_INVALID", "error", 1, target, "Selected column mapping is invalid"))
    for target in sorted(_REQUIRED - mapping.keys()):
        issues.append(_issue("REQUIRED_COLUMN_MISSING", "error", 1, target, "A required client column is not mapped"))


def _mapped_rows(parsed: ParsedUpload, mapping: dict[str, str]) -> list[dict[str, str | None]]:
    mapped: list[dict[str, str | None]] = []
    for source_row in parsed.rows:
        mapped.append({target: source_row.get(source) for target, source in mapping.items() if target in _ALIASES})
    return mapped


def _validate_rows(
    parsed: ParsedUpload,
    mapping: dict[str, str],
    rows: list[dict[str, str | None]],
    issues: list[dict[str, object]],
) -> None:
    seen_ids: set[str] = set()
    dates: set[date] = set()
    for index, row in enumerate(rows):
        number = parsed.row_numbers[index]
        client_id = (row.get("source_client_id") or "").strip()
        if client_id:
            if not client_id.startswith("DEMO-"):
                issues.append(_issue("CLIENT_ID_NOT_SYNTHETIC", "error", number, "source_client_id", "Client ID must start with DEMO-"))
            key = client_id.casefold()
            if key in seen_ids:
                issues.append(_issue("DUPLICATE_CLIENT_ID", "error", number, "source_client_id", "Client ID appears more than once"))
            seen_ids.add(key)
        else:
            issues.append(_issue("CLIENT_ID_REQUIRED", "error", number, "source_client_id", "Client ID is required"))
        if not (row.get("client_name") or "").strip():
            issues.append(_issue("CLIENT_NAME_REQUIRED", "error", number, "client_name", "Client name is required"))

        inn = row.get("inn")
        if inn and not _valid_synthetic_inn(inn):
            issues.append(_issue("SYNTHETIC_INN_INVALID", "error", number, "inn", "Synthetic INN format or checksum is invalid"))
        if "inn" in mapping and not inn:
            issues.append(_issue("SYNTHETIC_INN_MISSING", "warning", number, "inn", "Synthetic INN is missing"))

        for target, code in (("dms_state", "DMS_STATE_UNKNOWN"), ("ns_state", "NS_STATE_UNKNOWN")):
            if target not in mapping:
                continue
            value = row.get(target)
            if not value or _normalize_header(value) in {"", "unknown", "неизвестно"}:
                row[target] = "unknown"
                issues.append(_issue(code, "warning", number, target, "Product state is unknown, not absent"))
            else:
                normalized = _STATE_ALIASES.get(_normalize_header(value))
                if normalized is None:
                    issues.append(_issue(f"{target.upper()}_STATE_INVALID", "error", number, target, "Product state value is not recognized"))
                else:
                    row[target] = normalized

        for target in ("nbs_state", "bank_product_state", "bank_product_present"):
            if target not in mapping:
                continue
            value = row.get(target)
            normalized = _STATE_ALIASES.get(_normalize_header(value or ""))
            if normalized is None:
                row[target] = "unknown"
                issues.append(_issue("PRODUCT_STATE_UNKNOWN", "warning", number, target, "Состояние продукта не указано или неизвестно; это не означает отсутствие продукта"))
            else:
                row[target] = normalized

        for kind, name_field, subtype_field in (("nbs", "nbs_product", "nbs_subtype"), ("bank", "bank_product", None)):
            name = row.get(name_field)
            if not name:
                continue
            subtype = row.get(subtype_field) if subtype_field else None
            if resolve_catalog_product(kind, name, subtype) is None:
                issues.append(_issue("PRODUCT_NOT_IN_CATALOG", "error", number, name_field, f"Продукт «{name}» отсутствует в каталоге schema.xlsx"))

        for target in ("dms_connected_at", "dms_disconnected_at", "ns_connected_at", "ns_disconnected_at", "connected_at", "disconnected_at"):
            if target not in mapping or not row.get(target):
                continue
            parsed_date = _parse_date(row[target])
            if parsed_date is None:
                issues.append(_issue("PRODUCT_STATE_DATE_INVALID", "error", number, target, "Product state date must be an ISO date"))
            else:
                row[target] = parsed_date.isoformat()
        for prefix in ("dms", "ns"):
            if row.get(f"{prefix}_state") == "disconnected" and not row.get(f"{prefix}_disconnected_at"):
                issues.append(
                    _issue(
                        "DISCONNECTION_DATE_REQUIRED",
                        "error",
                        number,
                        f"{prefix}_disconnected_at",
                        "A disconnected product state requires its disconnection date",
                    )
                )
            connected = _parse_date(row.get(f"{prefix}_connected_at"))
            disconnected = _parse_date(row.get(f"{prefix}_disconnected_at"))
            if disconnected and row.get(f"{prefix}_state") not in {"absent", "disconnected"}:
                issues.append(_issue("DISCONNECTION_STATE_MISMATCH", "error", number, f"{prefix}_disconnected_at",
                                     "A disconnection date requires an explicitly absent or disconnected product"))
            if connected and disconnected and disconnected < connected:
                issues.append(
                    _issue(
                        "DISCONNECTION_BEFORE_CONNECTION",
                        "error",
                        number,
                        f"{prefix}_disconnected_at",
                        "Disconnection date cannot precede connection date",
                    )
                )

        employee_count = row.get("employee_count")
        if employee_count:
            try:
                if int(employee_count) < 0:
                    raise ValueError
            except ValueError:
                issues.append(_issue("EMPLOYEE_COUNT_INVALID", "error", number, "employee_count", "Employee count must be a non-negative integer"))

        if row.get("snapshot_date"):
            parsed_date = _parse_date(row["snapshot_date"])
            if parsed_date is None:
                issues.append(_issue("SNAPSHOT_DATE_INVALID", "error", number, "snapshot_date", "Snapshot date must be an ISO date"))
            else:
                dates.add(parsed_date)
    if len(dates) > 1:
        issues.append(_issue("MULTIPLE_SNAPSHOT_DATES", "error", None, "snapshot_date", "A file must contain exactly one snapshot date"))


def _suggest_date(rows: list[dict[str, str | None]]) -> str | None:
    values = {parsed.isoformat() for row in rows if (parsed := _parse_date(row.get("snapshot_date"))) is not None}
    return next(iter(values)) if len(values) == 1 else None


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _valid_synthetic_inn(value: str) -> bool:
    from app.domain.data_mode import is_valid_synthetic_inn

    return is_valid_synthetic_inn(value)


def _issue(code: str, severity: str, row: int | None, field: str, message: str) -> dict[str, object]:
    return {"code": code, "severity": severity, "row": row, "field": field, "message": message}


def _serialize_preview(preview: ImportPreview) -> dict[str, object]:
    issue_summary = preview.issue_summary or {}
    json = preview.preview_json or {}
    rows = json.get("rows") or []
    document = json.get("extraction_method") == "document"
    return {
        "preview_id": str(preview.preview_id),
        "columns": preview.detected_columns,
        "rows": rows if document else rows[:50],
        "proposed_mapping": preview.proposed_mapping,
        "row_count": json.get("row_count", 0),
        "suggested_snapshot_date": json.get("suggested_snapshot_date"),
        "issues": issue_summary.get("issues", []),
        "issues_total": issue_summary.get("issues_total", 0),
        "warnings": issue_summary.get("warnings", []),
        "can_confirm": not issue_summary.get("blocking", False),
        "expires_at": _as_utc(preview.expires_at).isoformat(),
        "upload_sha256": preview.upload_sha256,
        **({
            "extraction_method": "document",
            "field_sources": json.get("field_sources", []),
            "snapshot_date_sources": json.get("snapshot_date_sources", []),
        } if document else {}),
    }


def _delete_temporary_file(raw_path: str | None) -> None:
    if not raw_path:
        return
    storage_root = settings.storage_dir.resolve()
    path = Path(raw_path).resolve()
    if path.is_relative_to(storage_root) and path.is_file():
        path.unlink()


def _purge_preview(session: Session, preview: ImportPreview) -> None:
    _delete_temporary_file(preview.temporary_path)
    for report in session.scalars(select(ImportReport).where(ImportReport.preview_id == preview.preview_id)):
        report.preview_id = None
    session.delete(preview)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
