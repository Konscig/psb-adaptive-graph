from io import BytesIO
from types import SimpleNamespace

from pptx import Presentation
from openpyxl import load_workbook

from app.services.report_renderers import render_graph_export, render_report
from app.services.recommendation_framework import expert_matrix_payload


def report_payload():
    return {
        "title": "Отчёт по синтетическому покрытию",
        "synthetic_label": "SYNTHETIC DATA",
        "run_id": "run-demo",
        "snapshot": {"snapshot_date": "2026-11-30", "version": 1},
        "selected_fields": ["snapshot", "applied_filters", "product_summary", "product_recommendations", "distribution"],
        "field_labels": {"snapshot": "Срез", "applied_filters": "Фильтры", "product_summary": "Сводка по продуктам", "product_recommendations": "Продукты для обсуждения", "distribution": "Распределение по группам"},
        "field_values": {
            "dms_counts": {"present": 6, "absent": 4, "disconnected": 1, "unknown": 1, "known_count": 11, "total_count": 12},
            "dms_share": 6 / 11,
            "product_summary": [{"product": "ДМС", "code": "NBS-DMS", "kind": "nbs", "category": "Страхование", "total": 12, "present": 6, "absent": 4, "disconnected": 1, "unknown": 1, "not_observed": 0, "known_count": 11, "share": 6 / 11}],
            "product_recommendations": [{"source_client_id": "DEMO-001", "company": "Компания 01", "segment": "средний", "activity_type": "логистика", "product_code": "NBS-DMS", "product_name": "ДМС", "current_state": "absent", "shared_products": ["Расчётный счёт"], "support_count": 2, "peer_count": 5, "peer_ids": ["DEMO-006", "DEMO-007"], "reason": "У 2 из 5 сопоставимых компаний продукт подключён.", "qualification_question": "Есть ли действующая программа страхования?", "next_step": "Проверить потребность."}],
            "distribution": [
                {"group": "Уральский", "total": 5, "present": 3, "absent": 1, "disconnected": 1, "unknown": 0, "known_count": 5, "observed_share": 3 / 5},
                {"group": "Центральный", "total": 7, "present": 3, "absent": 3, "disconnected": 0, "unknown": 1, "known_count": 6, "observed_share": 3 / 6},
            ],
        },
        "display_filters": ["Региональный центр: Уральский", "Сегмент: средний"],
    }


def test_pdf_renderer_passes_selected_synthetic_report_to_weasyprint(monkeypatch):
    captured = {}

    class FakeHTML:
        def __init__(self, *, string):
            captured["html"] = string

        def write_pdf(self):
            return b"%PDF-1.7\nfake-rendered-pdf"

    monkeypatch.setitem(__import__("sys").modules, "weasyprint", SimpleNamespace(HTML=FakeHTML))

    result = render_report(report_payload(), "pdf")

    assert result.startswith(b"%PDF-")
    assert "SYNTHETIC DATA" in captured["html"]
    assert "Продукты для обсуждения" in captured["html"]
    assert "Компания 01" in captured["html"]
    assert "Распределение по продуктам и группам" in captured["html"]
    assert "Уральский" in captured["html"]
    assert "Региональный центр: Уральский" in captured["html"]


def test_report_pptx_contains_synthetic_label_and_selected_metrics():
    result = render_report(report_payload(), "pptx")
    presentation = Presentation(BytesIO(result))
    text = " ".join(
        [shape.text for slide in presentation.slides for shape in slide.shapes if shape.has_text_frame]
        + [cell.text for slide in presentation.slides for shape in slide.shapes if shape.has_table for row in shape.table.rows for cell in row.cells]
    )

    assert "SYNTHETIC DATA" in text
    assert len(presentation.slides) >= 1
    assert "Компания 01" in text
    assert "Распределение по группам" in text
    assert "Уральский" in text


def test_report_xlsx_contains_summary_filters_and_group_distribution():
    result = render_report(report_payload(), "xlsx")
    workbook = load_workbook(BytesIO(result), read_only=True, data_only=True)

    assert workbook.sheetnames == ["Обзор", "Сводка продуктов", "По группам", "Для обсуждения"]
    assert workbook["Обзор"]["A1"].value == "Отчёт по синтетическому покрытию"
    assert workbook["По группам"]["B5"].value == "Уральский"
    assert workbook["Для обсуждения"]["B5"].value == "Компания 01"


def test_report_formats_include_snapshot_notes_feedback_and_company_brief(monkeypatch):
    captured = {}

    class FakeHTML:
        def __init__(self, *, string):
            captured["html"] = string

        def write_pdf(self):
            return b"%PDF-1.7\nfake-rendered-pdf"

    monkeypatch.setitem(__import__("sys").modules, "weasyprint", SimpleNamespace(HTML=FakeHTML))
    payload = report_payload()
    payload["selected_fields"] = ["manager_notes", "card_feedback", "company_briefs", "recommendation_matrix"]
    payload["field_values"] = {
        "manager_notes": [{
            "source_client_id": "DEMO-001", "client_name": "Компания 01", "note": "Согласовать условия программы.",
            "source_name": "Синтетическая CRM", "locator": "Карточка 01", "as_of_date": "2026-11-30",
            "data_mode": "upload",
        }],
        "card_feedback": [{
            "source_client_id": "DEMO-001", "client_name": "Компания 01", "choice": "accepted",
            "reason": "Проверить при следующем контакте.", "demo_role": "analysis", "created_at": "2026-11-30T12:00:00Z",
        }],
        "recommendation_matrix": expert_matrix_payload(),
        "company_briefs": [{
            "source_client_id": "DEMO-001", "company": "Компания 01", "region": "Уральский", "segment": "средний",
            "activity_type": "логистика", "employee_count": 120,
            "products": [{"name": "ДМС", "state": "absent"}],
            "recommendations": [{
                "product_name": "ДМС", "reason": "Есть основание для проверки.",
                "qualification_question": "Есть ли действующая программа?",
            }],
            "manager_notes": [{
                "note": "Согласовать условия программы.", "source_name": "Синтетическая CRM",
                "locator": "Карточка 01", "as_of_date": "2026-11-30", "data_mode": "upload",
            }],
            "feedback": [{
                "choice": "accepted", "reason": "Проверить при следующем контакте.",
                "created_at": "2026-11-30T12:00:00Z",
            }],
            "facts": [{"kind": "employee_count", "values": [120]}],
            "sources": [{"source_name": "Синтетическая CRM", "locator": "Карточка 01"}],
            "agent_analysis": {"summary": "Уточнить актуальность программы."},
        }],
    }

    pdf = render_report(payload, "pdf")
    pptx = render_report(payload, "pptx")
    xlsx = render_report(payload, "xlsx")

    assert pdf.startswith(b"%PDF-")
    assert "Заметки КМ из выбранного среза" in captured["html"]
    assert "Согласовать условия программы." in captured["html"]
    assert "Обратная связь по карточкам" in captured["html"]
    assert "Подтверждённые факты" in captured["html"]
    assert "Источники карточки" in captured["html"]
    assert "Загруженный документ" in captured["html"]
    assert "Экспертная матрица значимости" in captured["html"]
    assert "Количество контрагентов" in captured["html"]
    presentation = Presentation(BytesIO(pptx))
    pptx_text = " ".join(
        shape.text for slide in presentation.slides for shape in slide.shapes if shape.has_text_frame
    ) + " " + " ".join(
        cell.text for slide in presentation.slides for shape in slide.shapes if shape.has_table
        for row in shape.table.rows for cell in row.cells
    )
    assert "Заметка КМ" in pptx_text
    assert "Обратная связь по карточкам" in pptx_text
    assert "загруженный документ" in pptx_text
    assert "Количество контрагентов" in pptx_text
    workbook = load_workbook(BytesIO(xlsx), read_only=True, data_only=True)
    assert "Заметки КМ" in workbook.sheetnames
    assert "Обратная связь" in workbook.sheetnames
    assert "Досье компаний" in workbook.sheetnames
    assert "Экспертная матрица" in workbook.sheetnames
    assert workbook["Экспертная матрица"]["A5"].value == "Численность персонала"
    assert "Согласовать условия программы." in " ".join(
        str(cell.value) for row in workbook["Заметки КМ"].iter_rows() for cell in row
    )
    assert "Загруженный документ" in " ".join(
        str(cell.value) for row in workbook["Заметки КМ"].iter_rows() for cell in row
    )


def test_graph_export_renders_svg_png_and_pptx_from_selected_node_state():
    graph = {
        "snapshot_date": "2026-11-30",
        "snapshot_version": 1,
        "filters_hash": "a" * 64,
        "selected_fields": ["group", "client_name", "present", "absent", "disconnected", "unknown", "not_observed"],
        "nodes": [
            {"id": "group:0", "type": "group", "label": "Уральский", "metrics": {"present": 1}},
            {"id": "client:0", "type": "client", "label": "Синтетическая компания", "source_client_id": "DEMO-001", "dms_state": "present"},
            {"id": "product:NBS-DMS", "type": "product", "label": "ДМС"},
        ],
        "edges": [{"source": "client:0", "target": "group:0"}, {"source": "client:0", "target": "product:NBS-DMS"}],
        "aggregates": [],
    }

    svg = render_graph_export(graph, "svg")
    png = render_graph_export(graph, "png")
    pptx = render_graph_export(graph, "pptx")

    assert b"SYNTHETIC DATA" in svg
    assert "Синтетическая компания" in svg.decode("utf-8")
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    presentation = Presentation(BytesIO(pptx))
    pptx_text = " ".join(
        shape.text for slide in presentation.slides for shape in slide.shapes if shape.has_text_frame
    )
    assert "Синтетическая комп" in pptx_text
    assert "Нет записи" in pptx_text


def test_group_graph_exports_are_readable_in_svg_pdf_png_and_multi_slide_pptx(monkeypatch):
    captured = {}

    class FakeHTML:
        def __init__(self, *, string):
            captured["html"] = string

        def write_pdf(self):
            return b"%PDF-1.7\nfake-rendered-pdf"

    monkeypatch.setitem(__import__("sys").modules, "weasyprint", SimpleNamespace(HTML=FakeHTML))
    clients = [
        {
            "id": f"client:{index}",
            "type": "client",
            "label": f"Синтетическая компания {index:02d}",
            "source_client_id": f"DEMO-{index:03d}",
            "dms_state": ("present", "absent", "disconnected", "unknown", "not_observed")[index % 5],
            "group": "Уральский",
        }
        for index in range(1, 26)
    ]
    graph = {
        "snapshot_date": "2026-11-30",
        "snapshot_version": 2,
        "filters_hash": "b" * 64,
        "applied_filters": {"regional_centers": ["Уральский"], "product_codes": ["NBS-DMS"]},
        "selected_fields": ["group", "client_name", "present", "absent", "disconnected", "unknown", "not_observed"],
        "nodes": [
            {"id": "group:0", "type": "group", "label": "Уральский", "metrics": {
                "total": 25, "present": 5, "absent": 5, "disconnected": 5, "unknown": 5,
                "not_observed": 5, "known_count": 15, "observed_share": 1 / 3,
            }},
            {"id": "product:NBS-DMS", "type": "product", "label": "ДМС"},
            *clients,
        ],
        "edges": [],
        "aggregates": [{
            "group": "Уральский", "total": 25, "present": 5, "absent": 5, "disconnected": 5,
            "unknown": 5, "not_observed": 5, "known_count": 15, "observed_share": 1 / 3,
        }],
    }

    svg = render_graph_export(graph, "svg")
    png = render_graph_export(graph, "png")
    pdf = render_graph_export(graph, "pdf")
    pptx = render_graph_export(graph, "pptx")

    assert "Граф портфеля компаний".encode() in svg
    assert "Нет записи".encode() in svg
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    assert pdf.startswith(b"%PDF-")
    assert "Синтетическая компания 25" in captured["html"]
    assert "Статус ДМС" in captured["html"]
    presentation = Presentation(BytesIO(pptx))
    pptx_text = " ".join(
        [shape.text for slide in presentation.slides for shape in slide.shapes if shape.has_text_frame]
        + [cell.text for slide in presentation.slides for shape in slide.shapes if shape.has_table for row in shape.table.rows for cell in row.cells]
    )
    assert len(presentation.slides) >= 5
    assert "Синтетическая компания 25" in pptx_text
    assert "Состояние ДМС" in pptx_text
