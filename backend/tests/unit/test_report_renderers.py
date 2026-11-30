from io import BytesIO
from types import SimpleNamespace

from pptx import Presentation

from app.services.report_renderers import render_graph_export, render_report


def report_payload():
    return {
        "title": "Отчёт по синтетическому покрытию",
        "synthetic_label": "SYNTHETIC DATA",
        "run_id": "run-demo",
        "snapshot": {"snapshot_date": "2026-11-30", "version": 1},
        "selected_fields": ["dms_counts", "distribution"],
        "field_labels": {"dms_counts": "Распределение ДМС", "distribution": "Распределение по группам"},
        "field_values": {
            "dms_counts": {"present": 6, "absent": 4, "unknown": 1},
            "distribution": [{"group": "Уральский", "total": 5}, {"group": "Центральный", "total": 7}],
        },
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
    assert "Распределение ДМС" in captured["html"]
    assert "<svg" in captured["html"]


def test_report_pptx_contains_synthetic_label_and_selected_metrics():
    result = render_report(report_payload(), "pptx")
    presentation = Presentation(BytesIO(result))
    text = " ".join(shape.text for slide in presentation.slides for shape in slide.shapes if shape.has_text_frame)

    assert "SYNTHETIC DATA" in text
    assert "Распределение ДМС" in text
    assert "Диаграмма выбранных показателей" in text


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
