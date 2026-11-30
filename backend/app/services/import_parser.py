"""Bounded, non-executing CSV/XLSX import parser."""

import csv
import hashlib
import io
import zipfile
from dataclasses import dataclass
from typing import Any

from openpyxl import load_workbook


class UploadParseError(ValueError):
    """An upload cannot be safely parsed or violates configured limits."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class ParsedUpload:
    columns: list[str]
    rows: list[dict[str, str | None]]
    row_numbers: list[int]
    delimiter: str | None
    content_sha256: str
    parser_issues: list[dict[str, object]]


def parse_upload(
    filename: str,
    content: bytes,
    *,
    max_upload_bytes: int = 10 * 1024 * 1024,
    max_upload_rows: int = 50_000,
    max_expanded_bytes: int = 50 * 1024 * 1024,
    max_zip_entries: int = 2_000,
) -> ParsedUpload:
    """Parse UTF-8 CSV or a bounded XLSX workbook without evaluating formulas."""
    suffix = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if suffix not in {"csv", "xlsx"}:
        raise UploadParseError("UNSUPPORTED_FILE_TYPE", "Only UTF-8 CSV and XLSX files are supported")
    if not content:
        raise UploadParseError("EMPTY_FILE", "The uploaded file is empty")
    if len(content) > max_upload_bytes:
        raise UploadParseError("UPLOAD_TOO_LARGE", "File exceeds the configured size limit")

    if suffix == "csv":
        if content.startswith((b"PK\x03\x04", b"\xd0\xcf\x11\xe0")) or b"\x00" in content:
            raise UploadParseError("CSV_SIGNATURE_INVALID", "File contents do not match the CSV extension")
        columns, rows, row_numbers, delimiter, parser_issues = _parse_csv(content, max_upload_rows)
    else:
        columns, rows, row_numbers, parser_issues = _parse_xlsx(
            content,
            max_upload_rows,
            max_expanded_bytes=max_expanded_bytes,
            max_zip_entries=max_zip_entries,
        )
        delimiter = None

    _validate_headers(columns)
    return ParsedUpload(
        columns=columns,
        rows=rows,
        row_numbers=row_numbers,
        delimiter=delimiter,
        content_sha256=hashlib.sha256(content).hexdigest(),
        parser_issues=parser_issues,
    )


def _parse_csv(
    content: bytes, max_upload_rows: int
) -> tuple[list[str], list[dict[str, str | None]], list[int], str, list[dict[str, object]]]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise UploadParseError("CSV_ENCODING_INVALID", "CSV must be encoded as UTF-8") from exc
    sample = text[:8192]
    try:
        delimiter = csv.Sniffer().sniff(sample, delimiters=",;").delimiter
    except csv.Error:
        comma_count = sample.splitlines()[0].count(",") if sample.splitlines() else 0
        semicolon_count = sample.splitlines()[0].count(";") if sample.splitlines() else 0
        delimiter = ";" if semicolon_count > comma_count else ","
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
    try:
        raw_header = next(reader)
    except StopIteration as exc:
        raise UploadParseError("CSV_HEADER_MISSING", "CSV must contain a header row") from exc
    except csv.Error as exc:
        raise UploadParseError("CSV_INVALID", "CSV structure is invalid") from exc
    columns = [header.strip() for header in raw_header]
    rows: list[dict[str, str | None]] = []
    row_numbers: list[int] = []
    parser_issues: list[dict[str, object]] = []
    try:
        for row_number, values in enumerate(reader, start=2):
            if not values or all(not value.strip() for value in values):
                continue
            if len(rows) >= max_upload_rows:
                raise UploadParseError("ROW_LIMIT_EXCEEDED", "File exceeds the configured row limit")
            if len(values) != len(columns):
                # Keep the row available for a precise field/row error in preview.
                parser_issues.append(
                    {
                        "code": "COLUMN_COUNT_MISMATCH",
                        "severity": "error",
                        "row": row_number,
                        "field": None,
                    }
                )
                values = (values + [""] * len(columns))[: len(columns)]
            rows.append({name: value.strip() or None for name, value in zip(columns, values, strict=True)})
            row_numbers.append(row_number)
    except csv.Error as exc:
        raise UploadParseError("CSV_INVALID", "CSV structure is invalid") from exc
    return columns, rows, row_numbers, delimiter, parser_issues


def _parse_xlsx(
    content: bytes,
    max_upload_rows: int,
    *,
    max_expanded_bytes: int,
    max_zip_entries: int,
) -> tuple[list[str], list[dict[str, str | None]], list[int], list[dict[str, object]]]:
    if not content.startswith(b"PK\x03\x04"):
        raise UploadParseError("XLSX_SIGNATURE_INVALID", "XLSX file signature is invalid")
    stream = io.BytesIO(content)
    try:
        with zipfile.ZipFile(stream) as archive:
            infos = archive.infolist()
            if len(infos) > max_zip_entries:
                raise UploadParseError("XLSX_ARCHIVE_LIMIT", "Workbook contains too many archive entries")
            expanded_size = sum(info.file_size for info in infos)
            if expanded_size > max_expanded_bytes:
                raise UploadParseError("XLSX_EXPANSION_LIMIT", "Workbook expands beyond the configured limit")
            if any(info.file_size > 0 and info.file_size / max(info.compress_size, 1) > 200 for info in infos):
                raise UploadParseError("XLSX_EXPANSION_LIMIT", "Workbook compression ratio is too high")
            names = {info.filename for info in infos}
            if "[Content_Types].xml" not in names or "xl/workbook.xml" not in names:
                raise UploadParseError("XLSX_SIGNATURE_INVALID", "File is not a valid XLSX workbook")
            if any(name.startswith("xl/externalLinks/") for name in names):
                raise UploadParseError("XLSX_EXTERNAL_LINKS", "Workbooks with external links are not supported")
            if any("vbaproject.bin" in name.lower() for name in names):
                raise UploadParseError("XLSX_MACROS", "Macro-enabled workbooks are not supported")
    except zipfile.BadZipFile as exc:
        raise UploadParseError("XLSX_INVALID", "Workbook archive is invalid") from exc

    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=False, keep_links=False)
    except Exception as exc:
        raise UploadParseError("XLSX_INVALID", "Workbook could not be opened safely") from exc
    try:
        sheet = workbook.active
        if sheet is None:
            raise UploadParseError("XLSX_SHEET_MISSING", "Workbook has no active worksheet")
        if sheet.max_column > 1_000:
            raise UploadParseError("XLSX_COLUMN_LIMIT", "Worksheet contains too many columns")
        values = sheet.iter_rows(values_only=False)
        first = next(values, None)
        if first is None:
            raise UploadParseError("XLSX_HEADER_MISSING", "Worksheet must contain a header row")
        columns = [_cell_value(cell.value, cell.data_type) or "" for cell in first]
        rows: list[dict[str, str | None]] = []
        row_numbers: list[int] = []
        parser_issues: list[dict[str, object]] = []
        for row_number, cells in enumerate(values, start=2):
            if all(cell.value is None for cell in cells):
                continue
            if len(rows) >= max_upload_rows:
                raise UploadParseError("ROW_LIMIT_EXCEEDED", "File exceeds the configured row limit")
            row: dict[str, str | None] = {}
            for index, name in enumerate(columns):
                cell = cells[index] if index < len(cells) else None
                if cell is not None and cell.data_type == "f":
                    parser_issues.append(
                        {"code": "FORMULA_NOT_EVALUATED", "severity": "warning", "row": row_number, "field": name}
                    )
                    row[name] = None
                else:
                    row[name] = _cell_value(cell.value, cell.data_type) if cell is not None else None
            rows.append(row)
            row_numbers.append(row_number)
    finally:
        workbook.close()
    return columns, rows, row_numbers, parser_issues


def _cell_value(value: Any, data_type: str | None) -> str | None:
    if value is None:
        return None
    if data_type == "f":
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value).strip() or None


def _validate_headers(columns: list[str]) -> None:
    if not columns or not any(column.strip() for column in columns):
        raise UploadParseError("HEADER_MISSING", "File must contain a non-empty header row")
    normalized = [column.strip().casefold() for column in columns]
    if len(normalized) != len(set(normalized)):
        raise UploadParseError("DUPLICATE_HEADERS", "Column names must be unique")
    if any(not column for column in columns):
        raise UploadParseError("BLANK_HEADER", "Column names must not be blank")
