from io import BytesIO
from types import SimpleNamespace

from pptx import Presentation
from openpyxl import load_workbook

from app.services.report_renderers import render_graph_export, render_report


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
    assert "Распределение по группам" in captured["html"]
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

    assert workbook.sheetnames == ["Сводка", "По продуктам", "Предложения клиентам", "По группам"]
    assert workbook["Сводка"]["A1"].value == "Отчёт по синтетическому покрытию"
    assert workbook["По группам"]["A2"].value == "Уральский"
    assert workbook["Предложения клиентам"]["B2"].value == "Компания 01"


def test_graph_export_renders_svg_png_and_pptx_from_selected_node_state():
    graph = {
        "snapshot_date": "2026-11-30",
        "snapshot_version": 1,
        "filters_hash": "a" * 64,
        "selected_fields": ["group", "client_name", "present"],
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
    assert pptx.startswith(b"PK\x03\x04")
