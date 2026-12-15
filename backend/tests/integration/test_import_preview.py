from datetime import UTC, datetime, timedelta
from io import BytesIO
from uuid import UUID

import pytest
from openpyxl import Workbook

from app.services.import_parser import UploadParseError, parse_upload
from app.services.import_preview_service import (
    ImportPreviewExpired,
    get_import_preview,
    purge_expired_previews,
    preview_import,
)


def csv_bytes(rows: str) -> bytes:
    return rows.encode("utf-8")


def xlsx_bytes() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Client ID", "INN", "Name", "DMS", "Snapshot date"])
    sheet.append(["DEMO-001", "DEMO-0000000000", "Synthetic Ltd", "unknown", "2026-11-30"])
    sheet.append(["DEMO-002", "DEMO-0000000000", "=1+1", "present", "2026-11-30"])
    data = BytesIO()
    workbook.save(data)
    return data.getvalue()


def test_csv_parser_supports_semicolon_utf8_and_retains_row_numbers() -> None:
    parsed = parse_upload(
        "clients.csv",
        csv_bytes("Client ID;INN;Name;DMS\nDEMO-001;DEMO-0000000000;ООО Синтетика;unknown\n"),
    )

    assert parsed.delimiter == ";"
    assert parsed.columns == ["Client ID", "INN", "Name", "DMS"]
    assert parsed.rows == [
        {"Client ID": "DEMO-001", "INN": "DEMO-0000000000", "Name": "ООО Синтетика", "DMS": "unknown"}
    ]
    assert parsed.row_numbers == [2]


def test_tsv_parser_uses_tab_delimiter_and_retains_row_numbers() -> None:
    parsed = parse_upload(
        "clients.tsv",
        "Client ID\tName\tDMS\nDEMO-001\tООО \"Синтетика\"\tabsent\n".encode("utf-8"),
    )

    assert parsed.delimiter == "\t"
    assert parsed.columns == ["Client ID", "Name", "DMS"]
    assert parsed.rows == [{"Client ID": "DEMO-001", "Name": 'ООО "Синтетика"', "DMS": "absent"}]
    assert parsed.row_numbers == [2]


def test_russian_headers_map_dates_and_note_and_warn_about_unmapped_columns(db_session) -> None:
    content = (
        "ID клиента,Наименование,ДМС,НС,ДМС подключен,ДМС отключен,Заметка КМ,Дата среза,manager\n"
        "DEMO-001,ООО Синтетика,disconnected,absent,2024-03-15,2026-08-15,Заметка КМ,2026-12-01,Иванова\n"
    ).encode("utf-8")
    result = preview_import(db_session, filename="notes.csv", content=content)

    assert result["can_confirm"] is True
    mapping = result["proposed_mapping"]
    assert mapping["dms_connected_at"] == "ДМС подключен"
    assert mapping["dms_disconnected_at"] == "ДМС отключен"
    assert mapping["note"] == "Заметка КМ"
    assert result["rows"][0]["dms_connected_at"] == "2024-03-15"
    assert result["rows"][0]["dms_disconnected_at"] == "2026-08-15"
    assert result["rows"][0]["note"] == "Заметка КМ"
    assert "UNMAPPED_COLUMNS" in result["warnings"]
    warning = next(issue for issue in result["issues"] if issue["code"] == "UNMAPPED_COLUMNS")
    assert "manager" in warning["message"]


def test_xlsx_parser_reads_values_without_evaluating_formulas() -> None:
    parsed = parse_upload("clients.xlsx", xlsx_bytes())

    assert parsed.columns == ["Client ID", "INN", "Name", "DMS", "Snapshot date"]
    assert parsed.rows[0]["Name"] == "Synthetic Ltd"
    assert parsed.rows[1]["Name"] is None
    assert parsed.parser_issues[0]["code"] == "FORMULA_NOT_EVALUATED"


def test_csv_row_with_wrong_column_count_is_a_row_issue():
    parsed = parse_upload("clients.csv", csv_bytes("a,b\n1,2\n3\n"))

    assert parsed.parser_issues == [
        {"code": "COLUMN_COUNT_MISMATCH", "severity": "error", "row": 3, "field": None}
    ]


@pytest.mark.parametrize("filename", ["clients.xls", "clients.xlsm", "notes.txt"])
def test_unsupported_extensions_are_rejected(filename: str) -> None:
    with pytest.raises(UploadParseError):
        parse_upload(filename, b"not a supported workbook")


def test_upload_size_and_row_limits_block_parsing() -> None:
    with pytest.raises(UploadParseError, match="size"):
        parse_upload("clients.csv", b"a,b\n1,2", max_upload_bytes=4)

    with pytest.raises(UploadParseError, match="row"):
        parse_upload("clients.csv", b"a,b\n1,2\n3,4", max_upload_rows=1)


def test_preview_reports_duplicate_and_invalid_inn_as_blocking_row_field_issues(db_session) -> None:
    result = preview_import(
        db_session,
        filename="clients.csv",
        content=csv_bytes(
            "Client ID,INN,Name,DMS\n"
            "DEMO-001,DEMO-0000000000,First,absent\n"
            "DEMO-001,DEMO-0000000001,Second,present\n"
        ),
        now=datetime(2026, 11, 30, 12, tzinfo=UTC),
    )

    assert result["can_confirm"] is False
    assert result["issues_total"] == 2
    assert {issue["field"] for issue in result["issues"]} == {"source_client_id", "inn"}
    assert {issue["row"] for issue in result["issues"]} == {3}


def test_multiple_snapshot_dates_are_blocking_and_missing_dms_is_warning(db_session) -> None:
    result = preview_import(
        db_session,
        filename="clients.csv",
        content=csv_bytes(
            "Client ID,INN,Name,DMS,Snapshot date\n"
            "DEMO-001,DEMO-0000000000,First,,2026-11-29\n"
            "DEMO-002,DEMO-0000000000,Second,present,2026-11-30\n"
        ),
        now=datetime(2026, 11, 30, 12, tzinfo=UTC),
    )

    assert result["can_confirm"] is False
    assert any(issue["code"] == "MULTIPLE_SNAPSHOT_DATES" for issue in result["issues"])
    assert any(issue["code"] == "DMS_STATE_UNKNOWN" for issue in result["issues"])


def test_disconnected_state_requires_a_date_not_an_inferred_snapshot_date(db_session):
    result = preview_import(
        db_session,
        filename="clients.csv",
        content=csv_bytes("Client ID,Name,DMS\nDEMO-001,First,disconnected\n"),
        now=datetime(2026, 11, 30, 12, tzinfo=UTC),
    )

    assert result["can_confirm"] is False
    assert any(issue["code"] == "DISCONNECTION_DATE_REQUIRED" for issue in result["issues"])


def test_preview_can_be_reused_until_30_minute_expiry(db_session) -> None:
    now = datetime(2026, 11, 30, 12, tzinfo=UTC)
    result = preview_import(
        db_session,
        filename="clients.csv",
        content=csv_bytes("Client ID,INN,Name,DMS\nDEMO-001,DEMO-0000000000,First,present\n"),
        now=now,
    )

    reread = get_import_preview(db_session, result["preview_id"], now=now + timedelta(minutes=29))
    assert reread["preview_id"] == result["preview_id"]
    with pytest.raises(ImportPreviewExpired):
        get_import_preview(db_session, result["preview_id"], now=now + timedelta(minutes=31))


def test_expiry_purge_removes_preview_payload_and_preserves_import_report(db_session):
    now = datetime(2026, 11, 30, 12, tzinfo=UTC)
    result = preview_import(
        db_session,
        filename="clients.csv",
        content=csv_bytes("Client ID,Name\nDEMO-001,First\n"),
        now=now,
    )
    from app.persistence.models import ImportPreview, ImportReport

    preview_id = UUID(result["preview_id"])
    preview = db_session.get(ImportPreview, preview_id)
    report = ImportReport(preview_id=preview.preview_id, counts={"rows": 1}, issues=[])
    db_session.add(report)
    db_session.commit()

    removed = purge_expired_previews(db_session, now=now + timedelta(minutes=30))
    db_session.commit()

    assert removed == 1
    assert db_session.get(ImportPreview, preview_id) is None
    assert db_session.get(ImportReport, report.import_report_id).preview_id is None
