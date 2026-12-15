import json
import re
from hashlib import sha256
from io import BytesIO
from uuid import uuid4
from xml.sax.saxutils import escape
from zipfile import ZipFile

import pytest
from openpyxl import Workbook
from sqlalchemy import select

from app.persistence.models import ClientProductState, ClientSnapshotProfile, DataSnapshot, SourceObservation
from app.services import document_import
from app.services import document_llm_provider
from app.services import document_payloads
from app.settings import settings


@pytest.fixture(autouse=True)
def isolate_token_budget(monkeypatch):
    monkeypatch.setattr(document_payloads, "fragment_tokens", lambda document: 500)


def _docx(*paragraphs: str, table=()) -> bytes:
    def paragraph(text):
        return f"<w:p><w:r><w:t>{escape(text)}</w:t></w:r></w:p>"

    word_xml = "".join(map(paragraph, paragraphs))
    if table:
        rows = ["".join(f"<w:tc>{paragraph(text)}</w:tc>" for text in row) for row in table]
        word_xml += "<w:tbl>" + "".join(f"<w:tr>{row}</w:tr>" for row in rows) + "</w:tbl>"
    with BytesIO() as stream:
        with ZipFile(stream, "w") as archive:
            archive.writestr("[Content_Types].xml", """<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
                <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
                </Types>""")
            archive.writestr("word/document.xml",
                             f'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                             f"<w:body>{word_xml}</w:body></w:document>")
        return stream.getvalue()


def _xlsx(rows) -> bytes:
    workbook = Workbook()
    workbook.active.title = "Демо"
    for row in rows:
        workbook.active.append(row)
    with BytesIO() as stream:
        workbook.save(stream)
        return stream.getvalue()


def _approve(monkeypatch, *documents):
    monkeypatch.setattr(settings, "document_llm_enabled", True)
    monkeypatch.setattr(settings, "document_llm_approved_sha256", ",".join(sha256(doc).hexdigest() for doc in documents))


def _candidate(field, value, locator, quote=None, label_locator=None):
    candidate = {"field": field, "value": value, "locator": locator, "quote": quote or value}
    if label_locator:
        candidate["label_locator"] = label_locator
    return candidate


def _response(fields, dates=()):
    return {"rows": [{"fields": fields}], "snapshot_dates": list(dates)}


def _preview(client, name, content, **data):
    return client.post(f"{settings.allowed_origin}/api/v1/imports/preview",
                       headers={"Origin": settings.allowed_origin}, files={"file": (name, content)}, data=data)


def _confirm(client, preview, *, key=None, date="2025-09-30"):
    return client.post(f"{settings.allowed_origin}/api/v1/snapshots",
                       headers={"Origin": settings.allowed_origin, "Idempotency-Key": key or str(uuid4())}, json={
        "preview_id": preview["preview_id"],
        "column_mapping": preview["proposed_mapping"],
        "snapshot_date": date,
        "accepted_warnings": preview["warnings"],
        "demo_role": "administrator",
    })


def test_docx_free_excel_and_csv_save_equivalent_portfolio(api_client, db_session, monkeypatch):
    docx = _docx("Организация ООО «Вымысел»", "Код клиента DEMO-ABC", "Численность 125 сотрудников.",
                 "ДМС подключён с 10.01.2024.", "Дата среза: 30.09.2025.")
    xlsx = _xlsx([
        ["Демонстрационная сводка"],
        ["Номер записи", "Организация", "Числ-ть", "Статус ДМС", "ДМС подключён с", "Дата среза"],
        ["DEMO-ABC", "ООО «Вымысел»", 125, "подключён", "10.01.2024", "30.09.2025"],
    ])
    _approve(monkeypatch, docx, xlsx)
    doc_result = _response([
        _candidate("source_client_id", "DEMO-ABC", "абзац:2"),
        _candidate("client_name", "ООО «Вымысел»", "абзац:1"),
        _candidate("employee_count", "125", "абзац:3", "Численность 125 сотрудников."),
        _candidate("dms_state", "подключён", "абзац:4", "ДМС подключён с 10.01.2024."),
        _candidate("dms_connected_at", "10.01.2024", "абзац:4"),
    ], [_candidate("snapshot_date", "30.09.2025", "абзац:5")])
    by_column = [("A", "source_client_id", "DEMO-ABC"), ("B", "client_name", "ООО «Вымысел»"),
                 ("C", "employee_count", "125"), ("D", "dms_state", "подключён"), ("E", "dms_connected_at", "10.01.2024")]
    excel_result = _response([
        _candidate(field, value, f"лист:Демо!{column}3", label_locator=f"лист:Демо!{column}2")
        for column, field, value in by_column
    ], [_candidate("snapshot_date", "30.09.2025", "лист:Демо!F3", label_locator="лист:Демо!F2")])
    calls = []

    def provider(document):
        calls.append(document)
        return (doc_result if "абзац:4" in document else excel_result), {"model": "stub", "schema_version": "test"}

    monkeypatch.setattr(document_import, "request_document_fields", provider)
    csv = ("client_id,client_name,employee_count,dms_state,dms_connected_at,snapshot_date\n"
           "DEMO-ABC,ООО «Вымысел»,125,present,2024-01-10,2025-09-30").encode()
    for name, content, options in [
        ("memo.docx", docx, {}), ("free.xlsx", xlsx, {"extraction_mode": "document"}), ("standard.csv", csv, {}),
    ]:
        response = _preview(api_client, name, content, **options)
        assert response.status_code == 201, response.json()
        preview = response.json()
        assert preview["can_confirm"], preview["issues"]
        if name != "standard.csv":
            assert preview["extraction_method"] == "document"
            assert preview["rows"][0]["employee_count"] == "125"
            assert preview["field_sources"][0]["client_name"]["quote"] == "ООО «Вымысел»"
            assert preview["snapshot_date_sources"][0]["quote"] == "30.09.2025"
        assert preview["suggested_snapshot_date"] == "2025-09-30"
        key = str(uuid4())
        first = _confirm(api_client, preview, key=key)
        assert first.status_code == 201, first.json()
        assert _confirm(api_client, preview, key=key).json() == first.json()
    assert len(calls) == 2  # Neither confirmation, retries, nor CSV invoked the model.
    profiles = db_session.scalars(select(ClientSnapshotProfile)).all()
    assert [(profile.display_name, profile.employee_count) for profile in profiles] == [("ООО «Вымысел»", 125)] * 3
    states = db_session.scalars(select(ClientProductState).where(ClientProductState.is_present.is_(True))).all()
    assert [state.connected_at.isoformat() for state in states] == ["2024-01-10"] * 3
    observations = db_session.scalars(select(SourceObservation)).all()
    assert sum("field_sources" in observation.metadata_json for observation in observations) == 2
    assert sum("document_extraction" in row.change_set_json for row in db_session.scalars(select(DataSnapshot))) == 2


@pytest.mark.parametrize("statement", [
    "Signed on 2025-09-08.", "Не дата среза: 2025-09-08.", "As of 2025-09-08, the invoice remains unpaid.",
])
def test_document_requires_an_explicit_snapshot_date(api_client, monkeypatch, statement):
    content = _docx("Клиент DEMO-ABC, Вымысел.", statement)
    _approve(monkeypatch, content)
    result = _response([
        _candidate("source_client_id", "DEMO-ABC", "абзац:1"),
        _candidate("client_name", "Вымысел", "абзац:1"),
    ], [_candidate("snapshot_date", "2025-09-08", "абзац:2")])
    monkeypatch.setattr(document_import, "request_document_fields", lambda _: (result, {}))
    preview = _preview(api_client, "memo.docx", content).json()
    assert preview["can_confirm"], preview["issues"]
    assert preview["suggested_snapshot_date"] is None
    assert preview["snapshot_date_sources"] == []
    assert _confirm(api_client, preview, date="2025-09-30").status_code == 201


def test_wrong_client_quotes_conflicts_and_uncertain_products(api_client, monkeypatch):
    content = _docx("Клиент DEMO-ONE, Компания «Один»", "Численность 12.", "Численность 13.",
                    "Возможно, ДМС подключён.", "ДМС подключён у другого страховщика.",
                    "Клиент DEMO-TWO, Компания «Два»", "Город Тестовск", "Дата среза 30.09.2025",
                    "Дата среза 01.10.2025")
    _approve(monkeypatch, content)
    row_one = [
        _candidate("source_client_id", "DEMO-ONE", "абзац:1"),
        _candidate("client_name", "Компания «Один»", "абзац:1"),
        _candidate("employee_count", "12", "абзац:2"),
        _candidate("employee_count", "13", "абзац:3"),
        _candidate("dms_state", "подключён", "абзац:4"),
        _candidate("dms_state", "подключён", "абзац:5"),
        _candidate("city", "Тестовск", "абзац:7"),
    ]
    row_two = [
        _candidate("source_client_id", "DEMO-TWO", "абзац:6"),
        _candidate("client_name", "Компания «Один»", "абзац:6", "Компания «Два»"),
    ]
    result = _response(row_one, [
        _candidate("snapshot_date", "30.09.2025", "абзац:8"),
        _candidate("snapshot_date", "01.10.2025", "абзац:9"),
    ])
    result["rows"].append({"fields": row_two})
    monkeypatch.setattr(document_import, "request_document_fields", lambda _: (result, {}))
    preview = _preview(api_client, "memo.docx", content).json()
    assert not preview["can_confirm"]
    assert not preview["suggested_snapshot_date"]
    assert preview["rows"] == [{"source_client_id": "DEMO-ONE", "client_name": "Компания «Один»", "dms_state": "unknown", "ns_state": "unknown"},
                               {"source_client_id": "DEMO-TWO", "dms_state": "unknown", "ns_state": "unknown"}]
    codes = {issue["code"] for issue in preview["issues"]}
    assert {"DOCUMENT_FIELD_CONFLICT", "DOCUMENT_FIELD_UNVERIFIED", "MULTIPLE_SNAPSHOT_DATES"} <= codes
    conflict = next(issue for issue in preview["issues"] if issue["code"] == "DOCUMENT_FIELD_CONFLICT")
    assert {source["locator"] for source in conflict["sources"]} == {"абзац:2", "абзац:3"}
    assert _confirm(api_client, preview).status_code == 422


def test_only_approved_files_can_reach_provider(api_client, monkeypatch):
    content = _docx("DEMO-ONE")
    calls = []
    monkeypatch.setattr(document_import, "request_document_fields", calls.append)
    monkeypatch.setattr(settings, "document_llm_enabled", False)
    assert _preview(api_client, "memo.docx", content).status_code == 503
    _approve(monkeypatch, content)
    assert _preview(api_client, "memo.docx", _docx("DEMO-TWO")).status_code == 403
    monkeypatch.setattr(settings, "document_llm_max_input_chars", 10)
    assert _preview(api_client, "memo.docx", content).status_code == 413
    assert calls == []


@pytest.mark.parametrize("invalid", [{"rows": [{"fields": [{"field": "invented"}]}], "snapshot_dates": []}, {"rows": []}])
def test_malformed_provider_response_cannot_create_preview(api_client, monkeypatch, invalid):
    content = _docx("DEMO-ONE")
    _approve(monkeypatch, content)
    monkeypatch.setattr(document_import, "request_document_fields", lambda _: (invalid, {}))
    response = _preview(api_client, "memo.docx", content)
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "DOCUMENT_LLM_INVALID_RESPONSE"


def test_flexible_excel_keeps_manual_mapping_available(api_client, monkeypatch):
    workbook = _xlsx([["Номер", "Имя"], ["DEMO-ABC", "Компания «Вымысел»"]])
    monkeypatch.setattr(settings, "document_llm_enabled", False)
    automatic = _preview(api_client, "free.xlsx", workbook)
    assert automatic.status_code == 201
    preview = automatic.json()
    assert preview["can_confirm"] is False
    assert "extraction_method" not in preview
    assert any(issue["code"] == "REQUIRED_COLUMN_MISSING" for issue in preview["issues"])
    response = _preview(api_client, "free.xlsx", workbook, column_mapping='{"source_client_id":"Номер","client_name":"Имя"}')
    assert response.status_code == 201
    assert response.json()["can_confirm"]


def test_xlsx_without_worksheet_dimensions_can_preview(api_client, monkeypatch):
    source = _xlsx([["client_id", "client_name"], ["DEMO-ABC", "Вымысел"]])
    with ZipFile(BytesIO(source)) as original, BytesIO() as stream:
        with ZipFile(stream, "w") as rewritten:
            for name in original.namelist():
                content = original.read(name)
                if name == "xl/worksheets/sheet1.xml":
                    content = re.sub(rb"<dimension\b[^>]*/>", b"", content)
                rewritten.writestr(name, content)
        workbook = stream.getvalue()
    monkeypatch.setattr(settings, "document_llm_enabled", False)
    response = _preview(api_client, "standard.xlsx", workbook)
    assert response.status_code == 201
    assert response.json()["can_confirm"]


def test_docx_table_keeps_disconnection_and_date_semantics(api_client, monkeypatch):
    content = _docx("Дата среза: 30 сентября 2025 г.", table=[
        ["ID клиента", "Компания", "Статус ДМС", "ДМС отключён с"],
        ["DEMO-ABC", "Вымысел", "отключён", "03.09.2025"],
    ])
    _approve(monkeypatch, content)
    fields = [
        _candidate(field, value, f"таблица:1/строка:2/ячейка:{column}", label_locator=f"таблица:1/строка:1/ячейка:{column}")
        for column, field, value in [(1, "source_client_id", "DEMO-ABC"), (2, "client_name", "Вымысел"),
                                     (3, "dms_state", "отключён"), (4, "dms_disconnected_at", "03.09.2025")]
    ]
    result = _response(fields, [_candidate("snapshot_date", "30 сентября 2025 г.", "абзац:1")])
    monkeypatch.setattr(document_import, "request_document_fields", lambda _: (result, {}))
    response = _preview(api_client, "table.docx", content)
    assert response.status_code == 201, response.json()
    preview = response.json()
    assert preview["can_confirm"], preview["issues"]
    assert preview["rows"][0]["dms_state"] == "disconnected"
    assert preview["rows"][0]["dms_disconnected_at"] == "2025-09-03"
    assert preview["suggested_snapshot_date"] == "2025-09-30"

    fields.pop()
    blocked = _preview(api_client, "table.docx", content).json()
    assert not blocked["can_confirm"]
    assert "DISCONNECTION_DATE_REQUIRED" in {issue["code"] for issue in blocked["issues"]}


def test_docx_vertical_card_links_all_parameter_rows_to_its_client(api_client, monkeypatch):
    content = _docx("Заметки по итогам визита.", table=[
        ["Параметр", "Значение"],
        ["ID клиента", "DEMO-ABC"],
        ["Клиент", "ООО «Вымысел»"],
        ["Численность", "225"],
        ["ДМС", "absent"],
        ["НС", "absent"],
        ["Банковский контекст", "Зарплатный проект ПСБ, расчётный счёт"],
    ])
    _approve(monkeypatch, content)
    fields = [
        _candidate("source_client_id", "DEMO-ABC", "таблица:1/строка:2/ячейка:2",
                   label_locator="таблица:1/строка:2/ячейка:1"),
        _candidate("client_name", "ООО «Вымысел»", "таблица:1/строка:3/ячейка:2",
                   label_locator="таблица:1/строка:3/ячейка:1"),
        _candidate("employee_count", "225", "таблица:1/строка:4/ячейка:2",
                   label_locator="таблица:1/строка:4/ячейка:1"),
        _candidate("dms_state", "absent", "таблица:1/строка:5/ячейка:2",
                   "absent", label_locator="таблица:1/строка:5/ячейка:1"),
        _candidate("ns_state", "absent", "таблица:1/строка:6/ячейка:2",
                   "absent", label_locator="таблица:1/строка:6/ячейка:1"),
        _candidate("bank_product_context", "Зарплатный проект ПСБ, расчётный счёт",
                   "таблица:1/строка:7/ячейка:2", label_locator="таблица:1/строка:7/ячейка:1"),
    ]
    monkeypatch.setattr(document_import, "request_document_fields", lambda _: (_response(fields), {}))
    preview = _preview(api_client, "visit.docx", content).json()
    assert preview["can_confirm"], preview["issues"]
    assert preview["rows"][0]["source_client_id"] == "DEMO-ABC"
    assert preview["rows"][0]["client_name"] == "ООО «Вымысел»"
    assert preview["rows"][0]["employee_count"] == "225"
    assert preview["rows"][0]["dms_state"] == "absent"
    assert preview["rows"][0]["ns_state"] == "absent"
    assert preview["rows"][0]["bank_product_context"] == "Зарплатный проект ПСБ, расчётный счёт"
    assert _confirm(api_client, preview).status_code == 201


def test_docx_vertical_table_with_two_clients_does_not_mix_rows(api_client, monkeypatch):
    content = _docx(table=[
        ["Параметр", "Значение"],
        ["ID клиента", "DEMO-AAA"],
        ["Клиент", "Альфа"],
        ["Численность", "100"],
        ["ID клиента", "DEMO-BBB"],
        ["Клиент", "Бета"],
        ["Численность", "200"],
    ])
    _approve(monkeypatch, content)
    result = _response([
        _candidate("source_client_id", "DEMO-AAA", "таблица:1/строка:2/ячейка:2",
                   label_locator="таблица:1/строка:2/ячейка:1"),
        _candidate("client_name", "Альфа", "таблица:1/строка:3/ячейка:2",
                   label_locator="таблица:1/строка:3/ячейка:1"),
        _candidate("employee_count", "200", "таблица:1/строка:7/ячейка:2",
                   label_locator="таблица:1/строка:7/ячейка:1"),
    ])
    monkeypatch.setattr(document_import, "request_document_fields", lambda _: (result, {}))
    preview = _preview(api_client, "two-cards.docx", content).json()
    assert preview["rows"][0]["source_client_id"] == "DEMO-AAA"
    assert "employee_count" not in preview["rows"][0]
    assert any(issue["code"] == "DOCUMENT_FIELD_UNVERIFIED" and issue["field"] == "employee_count"
               for issue in preview["issues"])


def test_docx_missing_labeled_field_gets_completeness_warning(api_client, monkeypatch):
    content = _docx(table=[
        ["Параметр", "Значение"],
        ["ID клиента", "DEMO-ABC"],
        ["Клиент", "Вымысел"],
        ["Банковский контекст", "Зарплатный проект ПСБ, расчётный счёт"],
    ])
    _approve(monkeypatch, content)
    result = _response([
        _candidate("source_client_id", "DEMO-ABC", "таблица:1/строка:2/ячейка:2",
                   label_locator="таблица:1/строка:2/ячейка:1"),
        _candidate("client_name", "Вымысел", "таблица:1/строка:3/ячейка:2",
                   label_locator="таблица:1/строка:3/ячейка:1"),
    ])
    monkeypatch.setattr(document_import, "request_document_fields", lambda _: (result, {}))
    preview = _preview(api_client, "missing-field.docx", content).json()
    assert "DOCUMENT_FIELD_NOT_EXTRACTED" in preview["warnings"]
    warning = next(issue for issue in preview["issues"] if issue["code"] == "DOCUMENT_FIELD_NOT_EXTRACTED")
    assert warning["field"] == "bank_product_context"


def test_document_verifies_safe_provider_output_variants(api_client, monkeypatch):
    content = _docx("Клиент DEMO-ABC, Вымысел.", "Численность 52.", "Дата среза 30 сентября 2025 года.")
    _approve(monkeypatch, content)
    result = _response([
        _candidate("source_client_id", "DEMO-ABC", "абзац:1", label_locator="абзац:2"),
        _candidate("client_name", "Вымысел", "абзац:1", label_locator="абзац:1"),
        _candidate("employee_count", 52, "абзац:2", "Численность 52."),
        _candidate("snapshot_date", "30 сентября 2025 года", "абзац:3", label_locator="абзац:3"),
    ])
    monkeypatch.setattr(document_import, "request_document_fields", lambda _: (result, {}))
    preview = _preview(api_client, "memo.docx", content).json()
    assert preview["can_confirm"], preview["issues"]
    assert preview["rows"][0]["employee_count"] == "52"
    assert preview["suggested_snapshot_date"] == "2025-09-30"
    assert "label_locator" not in preview["field_sources"][0]["source_client_id"]


def test_recognisable_xlsx_can_explicitly_use_document_mode(api_client, monkeypatch):
    content = _xlsx([["client_id", "client_name", "note"], ["DEMO-ABC", "Вымысел", '=1+2']])
    _approve(monkeypatch, content)
    result = _response([
        _candidate("source_client_id", "DEMO-ABC", "лист:Демо!A2", label_locator="лист:Демо!A1"),
        _candidate("client_name", "Вымысел", "лист:Демо!B2", label_locator="лист:Демо!B1"),
    ])
    calls = []

    def provider(document):
        calls.append(document)
        return result, {}

    monkeypatch.setattr(document_import, "request_document_fields", provider)
    standard = _preview(api_client, "standard.xlsx", content).json()
    extracted = _preview(api_client, "standard.xlsx", content, extraction_mode="document").json()
    assert "extraction_method" not in standard
    assert extracted["extraction_method"] == "document"
    assert extracted["can_confirm"]
    assert "FORMULA_NOT_EVALUATED" in extracted["warnings"]
    assert len(calls) == 1 and "=1+2" not in calls[0]


def test_incompatible_product_state_and_date_do_not_reach_database(api_client, monkeypatch):
    content = _docx("Клиент DEMO-ABC, Вымысел.", "ДМС подключён.", "ДМС отключён 03.09.2025.")
    _approve(monkeypatch, content)
    result = _response([
        _candidate("source_client_id", "DEMO-ABC", "абзац:1"),
        _candidate("client_name", "Вымысел", "абзац:1"),
        _candidate("dms_state", "подключён", "абзац:2"),
        _candidate("dms_disconnected_at", "03.09.2025", "абзац:3"),
    ])
    monkeypatch.setattr(document_import, "request_document_fields", lambda _: (result, {}))
    preview = _preview(api_client, "memo.docx", content).json()
    assert preview["rows"][0]["dms_state"] == "unknown"
    assert "DOCUMENT_FIELD_CONFLICT" in preview["warnings"]
    assert _confirm(api_client, preview).status_code == 201

    csv = b"client_id,client_name,dms_state,dms_disconnected_at\nDEMO-XYZ,Demo,present,2025-09-03"
    preview = _preview(api_client, "standard.csv", csv).json()
    assert not preview["can_confirm"]
    assert "DISCONNECTION_STATE_MISMATCH" in {issue["code"] for issue in preview["issues"]}


@pytest.mark.parametrize(("second_alias", "first_claim_row", "accepted"), [
    ("Б", 2, True),
    ("Б", 3, False),
    ("А", 2, False),
])
def test_document_verifies_alias_references_without_merging_two_clients(
    api_client, db_session, monkeypatch, second_alias, first_claim_row, accepted,
):
    content = _docx(
        "Обозначение А применяется к Вымыслу (DEMO-AAA).",
        f"Организация под обозначением {second_alias} — Фантазия (DEMO-BBB).",
        table=[["Обозначение", "Численность"], ["А", "89"], ["Б", "46"]],
    )
    _approve(monkeypatch, content)
    claim = "89" if first_claim_row == 2 else "46"
    result = _response([
        _candidate("source_client_id", "DEMO-AAA", "абзац:1"),
        _candidate("client_name", "Вымыслу", "абзац:1"),
        _candidate("employee_count", claim, f"таблица:1/строка:{first_claim_row}/ячейка:2",
                   label_locator="таблица:1/строка:1/ячейка:2"),
    ])
    result["rows"].append({"fields": [
        _candidate("source_client_id", "DEMO-BBB", "абзац:2"),
        _candidate("client_name", "Фантазия", "абзац:2"),
    ]})
    result["links"] = [
        {"id": "DEMO-AAA", "definition": "абзац:1", "reference": "таблица:1/строка:2/ячейка:1",
         "header": "таблица:1/строка:1/ячейка:1", "alias": "А"},
        {"id": "DEMO-BBB", "definition": "абзац:2", "reference": "таблица:1/строка:3/ячейка:1",
         "header": "таблица:1/строка:1/ячейка:1", "alias": "Б"},
    ]
    monkeypatch.setattr(document_import, "request_document_fields", lambda _: (result, {}))
    preview = _preview(api_client, "annex.docx", content).json()
    assert preview["can_confirm"]
    assert preview["rows"][0].get("employee_count") == ("89" if accepted else None)
    if accepted:
        reference = preview["field_sources"][0]["employee_count"]["related_sources"]
        assert {source["locator"] for source in reference} == {
            "абзац:1", "таблица:1/строка:1/ячейка:1", "таблица:1/строка:2/ячейка:1",
        }
        assert _confirm(api_client, preview).status_code == 201
        observations = db_session.scalars(select(SourceObservation))
        stored = [row.metadata_json["field_sources"]["employee_count"]["related_sources"]
                  for row in observations if row.metadata_json["source_client_id"] == "DEMO-AAA"]
        assert stored == [reference]


@pytest.mark.parametrize(("directive", "use_current"), [
    ("Для среза используется лист «Выписка». Лист «История» не входит в итоговый реестр.", True),
    ("Проект предлагает не использовать лист «История».", False),
    ("Лист «История» не входит в реестр. Для среза используется лист «История».", False),
    ("История переписки не входит в реестр.", False),
])
def test_document_drops_archived_sheet_only_when_operative_instruction_supports_it(
    api_client, monkeypatch, directive, use_current,
):
    workbook = Workbook()
    workbook.active.title = "Оговорки"
    workbook.active.append([directive])
    for name, count in (("История", 60), ("Выписка", 90)):
        sheet = workbook.create_sheet(name)
        sheet.append(["ID клиента", "Компания", "Численность"])
        sheet.append(["DEMO-ABC", "Вымысел", count])
    with BytesIO() as data:
        workbook.save(data)
        content = data.getvalue()
    _approve(monkeypatch, content)
    fields = [
        _candidate("source_client_id", "DEMO-ABC", "лист:Выписка!A2", label_locator="лист:Выписка!A1"),
        _candidate("client_name", "Вымысел", "лист:Выписка!B2", label_locator="лист:Выписка!B1"),
        _candidate("employee_count", "60", "лист:История!C2", label_locator="лист:История!C1"),
        _candidate("employee_count", "90", "лист:Выписка!C2", label_locator="лист:Выписка!C1"),
    ]
    result = _response(fields)
    if "Лист «История» не входит" in directive:
        result["sheet_roles"] = [
            {"sheet": "История", "role": "exclude", "locator": "лист:Оговорки!A1",
             "quote": next(clause for clause in directive.split(". ") if clause.startswith("Лист «История»"))},
            {"sheet": "Выписка" if use_current else "История", "role": "include", "locator": "лист:Оговорки!A1",
             "quote": next(clause for clause in directive.split(". ") if clause.startswith("Для среза"))},
        ]
    monkeypatch.setattr(document_import, "request_document_fields", lambda _: (result, {}))
    preview = _preview(api_client, "register.xlsx", content, extraction_mode="document").json()
    assert preview["can_confirm"], preview["issues"]
    if use_current:
        assert preview["rows"][0]["employee_count"] == "90"
        assert preview["field_sources"][0]["employee_count"]["related_sources"][0]["locator"] == "лист:Оговорки!A1"
        assert "DOCUMENT_SOURCE_EXCLUDED" in preview["warnings"]
    else:
        assert "employee_count" not in preview["rows"][0]
        assert "DOCUMENT_FIELD_CONFLICT" in preview["warnings"]


def test_false_exclusion_cannot_hide_an_omitted_register(api_client, monkeypatch):
    workbook = Workbook()
    workbook.active.title = "Оговорки"
    directive = "Лист Реестр включён в срез."
    workbook.active.append([directive])
    sheet = workbook.create_sheet("Реестр")
    sheet.append(["ID клиента", "Компания", "Численность"])
    sheet.append(["DEMO-ABC", "Вымысел", 28])
    with BytesIO() as data:
        workbook.save(data)
        content = data.getvalue()
    _approve(monkeypatch, content)
    result = {"rows": [], "snapshot_dates": [], "sheet_roles": [
        {"sheet": "Реестр", "role": "exclude", "locator": "лист:Оговорки!A1", "quote": directive},
    ]}
    monkeypatch.setattr(document_import, "request_document_fields", lambda _: (result, {}))
    preview = _preview(api_client, "register.xlsx", content, extraction_mode="document").json()
    assert not preview["can_confirm"]
    assert "DOCUMENT_SOURCE_EXCLUDED" not in preview["warnings"]
    assert "DOCUMENT_REGISTER_ROW_MISSING" in {issue["code"] for issue in preview["issues"]}


@pytest.mark.parametrize(("last_row", "code"), [
    (["DEMO-BBB", "ООО «Второй макет»", "81"], "DOCUMENT_REGISTER_ROW_MISSING"),
    (["", "ООО «Второй макет»", "81"], "DOCUMENT_REGISTER_ID_MISSING"),
    (["", "Итого", "103"], None),
])
def test_document_register_detects_omitted_rows_before_confirmation(api_client, monkeypatch, last_row, code):
    content = _docx(table=[
        ["ID клиента", "Компания", "Численность"],
        ["DEMO-AAA", "ООО «Первый макет»", "22"],
        last_row,
    ])
    _approve(monkeypatch, content)
    fields = [
        _candidate("source_client_id", "DEMO-AAA", "таблица:1/строка:2/ячейка:1",
                   label_locator="таблица:1/строка:1/ячейка:1"),
        _candidate("client_name", "ООО «Первый макет»", "таблица:1/строка:2/ячейка:2",
                   label_locator="таблица:1/строка:1/ячейка:2"),
    ]
    monkeypatch.setattr(document_import, "request_document_fields", lambda _: (_response(fields), {}))
    preview = _preview(api_client, "register.docx", content).json()
    assert preview["can_confirm"] == (code is None)
    if code:
        issue = next(issue for issue in preview["issues"] if issue["code"] == code)
        assert issue["sources"][0]["locator"].startswith("таблица:1/строка:3/")
    assert _confirm(api_client, preview).status_code == (422 if code else 201)


def test_document_combines_bounded_requests_without_accepting_unseen_evidence(api_client, monkeypatch):
    content = _docx("Клиент DEMO-ABC, Вымысел.", "Заметка о передаче.", "Численность 79 работников.")
    _approve(monkeypatch, content)
    monkeypatch.setattr(settings, "document_llm_max_fragment_tokens", 2_000)
    monkeypatch.setattr(document_payloads, "fragment_tokens", lambda text: 800 * len(json.loads(text)["fragments"]))
    calls = []

    def provider(payload):
        locators = {fragment["locator"] for fragment in json.loads(payload)["fragments"]}
        calls.append(locators)
        fields = [_candidate("source_client_id", "DEMO-ABC", "абзац:1")]
        if "абзац:2" in locators:
            fields += [_candidate("client_name", "Вымысел", "абзац:1"),
                       _candidate("city", "работников", "абзац:3")]
        else:
            fields.append(_candidate("employee_count", "79", "абзац:3"))
        return _response(fields), {"prompt_tokens_reported": 1_600}

    monkeypatch.setattr(document_import, "request_document_fields", provider)
    preview = _preview(api_client, "long.docx", content).json()
    assert calls == [{"абзац:1", "абзац:2"}, {"абзац:1", "абзац:3"}]
    assert preview["can_confirm"], preview["issues"]
    assert preview["rows"][0]["employee_count"] == "79"
    assert "city" not in preview["rows"][0]

    monkeypatch.setattr(settings, "document_llm_max_requests", 1)
    assert _preview(api_client, "long.docx", content).status_code == 413
    assert len(calls) == 2  # The oversized document failed before the first network call.


def test_provider_accepts_total_input_over_the_system_prompt_budget(monkeypatch):
    response = {"choices": [{"finish_reason": "stop", "message": {"content": '{"rows":[],"snapshot_dates":[]}'}}],
                "usage": {"prompt_tokens": 3_100, "precached_prompt_tokens": 100}}
    monkeypatch.setattr(document_llm_provider, "system_prompt_tokens", lambda: 400)
    monkeypatch.setattr(document_llm_provider, "fragment_tokens", lambda _: 2_800)
    monkeypatch.setenv("LLM_API_KEY", "synthetic-test-key")
    monkeypatch.setattr(settings, "document_llm_endpoint", "https://foundation-models.api.cloud.ru/v1/chat/completions")
    monkeypatch.setattr(settings, "document_llm_model", "GigaChat/GigaChat-4-708B-A41")
    captured = {}

    class Opener:
        def open(self, request, timeout):
            captured["url"] = request.full_url
            captured["authorization"] = request.get_header("Authorization")
            captured["body"] = json.loads(request.data)
            return BytesIO(json.dumps(response).encode())

    monkeypatch.setattr(document_llm_provider, "build_opener", lambda _: Opener())
    _, provenance = document_llm_provider.request_document_fields("{}")
    assert captured["url"] == settings.document_llm_endpoint
    assert captured["authorization"] == "Bearer synthetic-test-key"
    assert captured["body"]["model"] == "GigaChat/GigaChat-4-708B-A41"
    assert provenance["endpoint"] == settings.document_llm_endpoint
    assert provenance["model"] == "GigaChat/GigaChat-4-708B-A41"
    assert provenance["prompt_tokens_reported"] == 3_200
    assert provenance["system_prompt_tokens"] == 400
    assert provenance["fragment_tokens_estimate"] == 2_800
    monkeypatch.setattr(settings, "document_llm_max_fragment_tokens", 2_700)
    with pytest.raises(document_import.UploadParseError) as error:
        document_llm_provider.request_document_fields("{}")
    assert error.value.code == "DOCUMENT_INPUT_LIMIT"


def test_provider_blocks_oversize_system_instructions_before_counting_document(monkeypatch):
    class Tokenizer:
        def encode(self, text, add_special_tokens):
            assert text == document_llm_provider._SYSTEM_PROMPT
            return type("Encoding", (), {"ids": range(2_001)})()

    monkeypatch.setattr(document_llm_provider, "_configured_tokenizer", Tokenizer)
    with pytest.raises(document_import.UploadParseError) as error:
        document_llm_provider.request_document_fields('{"user_document": "remains separate"}')
    assert error.value.code == "DOCUMENT_SYSTEM_PROMPT_LIMIT"


def test_document_snapshot_date_conflict_cannot_be_hidden_by_selective_model_output(api_client, monkeypatch):
    content = _xlsx([["ID клиента", "Компания", "Дата среза"],
                     ["DEMO-ABC", "Вымысел", "2026-09-10"],
                     ["DEMO-DEF", "Фантазия", "2026-09-11"]])
    _approve(monkeypatch, content)
    result = {
        "rows": [
            {"fields": [_candidate("source_client_id", client, f"лист:Демо!A{row}"),
                        _candidate("client_name", name, f"лист:Демо!B{row}")]}
            for row, client, name in [(2, "DEMO-ABC", "Вымысел"), (3, "DEMO-DEF", "Фантазия")]
        ],
        "snapshot_dates": [{"date": "2026-09-10", "locator": "лист:Демо!C2", "quote": "2026-09-10"}],
    }
    monkeypatch.setattr(document_import, "request_document_fields", lambda _: (result, {}))
    preview = _preview(api_client, "register.xlsx", content, extraction_mode="document").json()
    assert not preview["can_confirm"]
    assert len(preview["snapshot_date_sources"]) == 2
    assert "MULTIPLE_SNAPSHOT_DATES" in {issue["code"] for issue in preview["issues"]}


def test_document_partial_response_can_flag_disagreement_across_requests(api_client, monkeypatch):
    content = _docx("Клиент DEMO-ABC, Вымысел. Численность 72 сотрудника.", "Порядок обмена копиями.",
                    "Численность 96 сотрудников. Показатели не согласованы.")
    _approve(monkeypatch, content)
    monkeypatch.setattr(settings, "document_llm_max_fragment_tokens", 2_000)
    monkeypatch.setattr(document_payloads, "fragment_tokens", lambda text: 800 * len(json.loads(text)["fragments"]))

    def provider(payload):
        locators = {fragment["locator"] for fragment in json.loads(payload)["fragments"]}
        fields = [_candidate("source_client_id", "DEMO-ABC", "абзац:1"), _candidate("client_name", "Вымысел", "абзац:1")]
        if "абзац:2" in locators:
            fields.append(_candidate("employee_count", "72", "абзац:1"))
        else:
            fields.append(_candidate("employee_count", None, "абзац:1, абзац:3",
                                     "Численность 72 сотрудника. Численность 96 сотрудников."))
        return _response(fields), {}

    monkeypatch.setattr(document_import, "request_document_fields", provider)
    preview = _preview(api_client, "long-dispute.docx", content).json()
    assert preview["can_confirm"], preview["issues"]
    assert "employee_count" not in preview["rows"][0]
    assert "DOCUMENT_FIELD_CONFLICT" in preview["warnings"]
