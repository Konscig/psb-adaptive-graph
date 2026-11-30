"""PDF, PPTX, and graph renderers for selected synthetic aggregates."""

from __future__ import annotations

from html import escape
from io import BytesIO
import json
from typing import Any
from xml.sax.saxutils import escape as xml_escape


class ReportRenderError(RuntimeError):
    """A selected report/export format cannot be rendered in this runtime."""


def render_report(payload: dict[str, Any], output_format: str) -> bytes:
    if output_format == "pdf":
        return _render_pdf(_report_html(payload))
    if output_format == "pptx":
        return _render_report_pptx(payload)
    raise ReportRenderError("Unsupported report format")


def render_graph_export(payload: dict[str, Any], output_format: str) -> bytes:
    svg = graph_svg(payload)
    if output_format == "svg":
        return svg.encode("utf-8")
    if output_format == "png":
        return _graph_png(payload)
    if output_format == "pdf":
        return _render_pdf(_graph_html(payload, svg))
    if output_format == "pptx":
        return _render_graph_pptx(payload)
    raise ReportRenderError("Unsupported graph export format")


def graph_svg(payload: dict[str, Any]) -> str:
    nodes = payload.get("nodes", [])
    if nodes:
        return _graph_node_svg(payload, nodes)
    aggregates = payload.get("aggregates", [])
    selected_fields = payload.get("selected_fields", [])
    width = 1200
    row_height = 60
    height = max(330, 180 + row_height * len(aggregates))
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<text x="48" y="54" font-family="sans-serif" font-size="28" font-weight="700" fill="#172b4d">Покрытие портфеля ДМС</text>',
        '<text x="48" y="82" font-family="sans-serif" font-size="14" fill="#285b9b">SYNTHETIC DATA</text>',
        f'<text x="48" y="112" font-family="sans-serif" font-size="14" fill="#52647b">Срез {xml_escape(str(payload.get("snapshot_date", "")))} · версия {payload.get("snapshot_version", "")}</text>',
    ]
    x_positions = {"present": 360, "absent": 520, "disconnected": 680, "unknown": 840, "total": 1000}
    headers = {"group": "Группа", "present": "Есть", "absent": "Не обнаружен", "disconnected": "Отключён", "unknown": "Неизвестно", "total": "Всего", "known_count": "Известно", "observed_share": "Доля"}
    fields = [field for field in selected_fields if field in headers]
    for field in fields:
        x = 48 if field == "group" else x_positions.get(field, 1050)
        lines.append(f'<text x="{x}" y="145" font-family="sans-serif" font-size="13" font-weight="700" fill="#435872">{xml_escape(headers[field])}</text>')
    for index, row in enumerate(aggregates):
        y = 180 + index * row_height
        lines.append(f'<line x1="42" y1="{y + 12}" x2="1150" y2="{y + 12}" stroke="#dce3eb"/>')
        for field in fields:
            value = row.get(field)
            if field == "observed_share" and value is not None:
                value = f"{value * 100:.1f}%"
            x = 48 if field == "group" else x_positions.get(field, 1050)
            lines.append(f'<text x="{x}" y="{y}" font-family="sans-serif" font-size="14" fill="#172b4d">{xml_escape(str(value if value is not None else "—"))}</text>')
    lines.append('</svg>')
    return "".join(lines)


def _graph_node_svg(payload: dict[str, Any], nodes: list[dict[str, Any]]) -> str:
    width = 1500
    positions, height = _node_layout(nodes, width)
    state_cues = {"present": "✓", "absent": "−", "disconnected": "↘", "unknown": "?"}
    state_fills = {"present": "#d7f0e5", "absent": "#e8edf4", "disconnected": "#fff0d8", "unknown": "#f0e9fa"}
    node_by_id = {node["id"]: node for node in nodes}
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        '<text x="32" y="42" font-family="sans-serif" font-size="24" font-weight="700" fill="#172b4d">Граф покрытия портфеля ДМС</text>',
        '<text x="32" y="66" font-family="sans-serif" font-size="13" fill="#285b9b">SYNTHETIC DATA · СИНТЕТИЧЕСКИЕ ДАННЫЕ</text>',
        f'<text x="32" y="91" font-family="sans-serif" font-size="12" fill="#52647b">Срез {xml_escape(str(payload.get("snapshot_date", "")))} · версия {payload.get("snapshot_version", "")} · фильтры {xml_escape(str(payload.get("filters_hash", "")))}</text>',
    ]
    for edge in payload.get("edges", []):
        source = positions.get(edge["source"])
        target = positions.get(edge["target"])
        if source and target:
            color = {"uses_product": "#3975ae", "has_context_product": "#929b70"}.get(edge.get("type"), "#c4ced8")
            lines.append(f'<line x1="{source[0]}" y1="{source[1]}" x2="{target[0]}" y2="{target[1]}" stroke="{color}" stroke-width="1.4"/>')
    fields = payload.get("selected_fields", [])
    labels = {"present": "Есть", "absent": "Не обнаружен", "disconnected": "Отключён", "unknown": "Неизвестно", "total": "Всего", "known_count": "Известно", "observed_share": "Доля"}
    for node in nodes:
        x, y = positions[node["id"]]
        kind = node.get("type")
        if kind == "group":
            lines.append(f'<circle cx="{x}" cy="{y}" r="43" fill="#edf4ff" stroke="#8ba9ca" stroke-width="2"/>')
            group_label = str(node.get("label", "Группа"))[:22] if "group" in fields else "Группа"
            lines.append(f'<text x="{x}" y="{y - 5}" text-anchor="middle" font-family="sans-serif" font-size="12" font-weight="700" fill="#172b4d">{xml_escape(group_label)}</text>')
            metrics = node.get("metrics", {})
            metric_values = [f"{labels[field]} {metrics.get(field)}" for field in fields if field in labels and field != "group"]
            lines.append(f'<text x="{x}" y="{y + 14}" text-anchor="middle" font-family="sans-serif" font-size="10" fill="#435872">{xml_escape(" · ".join(metric_values)[:68])}</text>')
        elif kind == "client":
            status = node.get("dms_state", "unknown")
            highlighted = node.get("source_client_id") == payload.get("highlighted_client_id")
            stroke = "#d66b2c" if highlighted else "#71849b"
            stroke_width = 4 if highlighted else 1.5
            fill = state_fills.get(status, "#f0e9fa") if status in fields else "#edf1f5"
            lines.append(f'<circle cx="{x}" cy="{y}" r="15" fill="{fill}" stroke="{stroke}" stroke-width="{stroke_width}"/>')
            if status in fields:
                lines.append(f'<text x="{x}" y="{y + 5}" text-anchor="middle" font-family="sans-serif" font-size="13" font-weight="700" fill="#172b4d">{state_cues.get(status, "?")}</text>')
            if "client_name" in fields:
                lines.append(f'<text x="{x + 21}" y="{y + 4}" font-family="sans-serif" font-size="10" fill="#172b4d">{xml_escape(str(node.get("label", "Клиент"))[:25])}</text>')
        else:
            rect_width = 116 if kind == "product" else 148
            fill = "#dcecff" if kind == "product" else "#f1f3e8"
            lines.append(f'<rect x="{x - rect_width / 2}" y="{y - 23}" width="{rect_width}" height="46" rx="12" fill="{fill}" stroke="#8ba9ca" stroke-width="2"/>')
            lines.append(f'<text x="{x}" y="{y + 4}" text-anchor="middle" font-family="sans-serif" font-size="12" font-weight="700" fill="#172b4d">{xml_escape(str(node.get("label", "Продукт"))[:24])}</text>')
    lines.append('</svg>')
    return "".join(lines)


def _node_layout(nodes: list[dict[str, Any]], width: int) -> tuple[dict[str, tuple[int, int]], int]:
    groups = [node for node in nodes if node.get("type") == "group"]
    clients = [node for node in nodes if node.get("type") == "client"]
    other = [node for node in nodes if node.get("type") not in {"group", "client"}]
    rows = max(1, len(clients))
    height = max(540, 150 + rows * 32)
    positions: dict[str, tuple[int, int]] = {}
    for index, node in enumerate(groups):
        positions[node["id"]] = (175, round(160 + (height - 230) * (index + 1) / (len(groups) + 1)))
    for index, node in enumerate(clients):
        positions[node["id"]] = (530 + (index % 2) * 200, 130 + index * 32)
    bank = [node for node in other if node.get("type") == "bank_product"]
    products = [node for node in other if node.get("type") != "bank_product"]
    for index, node in enumerate(products):
        positions[node["id"]] = (width - 190, round(height * 0.52 + index * 76))
    for index, node in enumerate(bank):
        positions[node["id"]] = (width - 190, round(155 + index * 72))
    return positions, height


def _report_html(payload: dict[str, Any]) -> str:
    sections = _selected_report_sections(payload)
    rows = "".join(
        f"<tr><th>{escape(label)}</th><td>{escape(_format_value(value))}</td></tr>"
        for label, value in sections
    )
    chart_items = _chart_items(payload, sections)
    max_value = max((value for _, value in chart_items), default=1.0) or 1.0
    bars = "".join(
        f'<g><text x="0" y="{24 + index * 32}" font-size="12">{escape(label)}</text><rect x="220" y="{10 + index * 32}" width="{max(1, 600 * value / max_value):.1f}" height="19" fill="#3975ae"/><text x="{230 + 600 * value / max_value:.1f}" y="{25 + index * 32}" font-size="12">{value:g}</text></g>'
        for index, (label, value) in enumerate(chart_items[:10])
    )
    chart = f'<svg xmlns="http://www.w3.org/2000/svg" width="900" height="{max(60, 40 + 32 * min(10, len(chart_items)))}">{bars}</svg>' if chart_items else "<p>Числовые показатели для диаграммы не выбраны.</p>"
    title = escape(str(payload.get("title", "Отчёт по синтетическому анализу")))
    snapshot = payload.get("snapshot", {})
    return f"""<!doctype html><html lang="ru"><meta charset="utf-8"><style>
      @page {{ size: A4; margin: 18mm; }} body {{ font-family: sans-serif; color: #172b4d; }}
      h1 {{ font-size: 24px; }} h2 {{ margin-top: 26px; font-size: 17px; }}
      .badge {{ color: #285b9b; font-weight: bold; border: 1px solid #8ba9ca; padding: 5px 8px; }}
      .meta {{ color: #52647b; }} table {{ width: 100%; border-collapse: collapse; }}
      th, td {{ padding: 8px; border-bottom: 1px solid #dce3eb; text-align: left; vertical-align: top; }}
      th {{ width: 35%; }} svg {{ max-width: 100%; }}
      </style><body><span class="badge">SYNTHETIC DATA · СИНТЕТИЧЕСКИЕ ДАННЫЕ</span>
      <h1>{title}</h1><p class="meta">Срез {escape(str(snapshot.get("snapshot_date", "")))} · версия {escape(str(snapshot.get("version", "")))} · запуск {escape(str(payload.get("run_id", "")))}</p>
      <p>{escape(str(payload.get("conclusion", "Описательный результат по выбранным полям; не является прогнозом или персональной рекомендацией.")))}</p>
      <h2>Выбранные показатели</h2><table>{rows}</table><h2>Диаграмма</h2>{chart}
      </body></html>"""


def _graph_html(payload: dict[str, Any], svg: str) -> str:
    title = escape(str(payload.get("title", "Покрытие ДМС")))
    return f"""<!doctype html><html lang="ru"><meta charset="utf-8"><style>
    @page {{ size: A4 landscape; margin: 10mm; }} body {{ font-family: sans-serif; color: #172b4d; }}
    h1 {{ font-size: 20px; }} svg {{ width: 100%; height: auto; }} .badge {{ color: #285b9b; }}
    </style><body><h1>{title}</h1><p class="badge">SYNTHETIC DATA · СИНТЕТИЧЕСКИЕ ДАННЫЕ</p>{svg}</body></html>"""


def _render_pdf(html: str) -> bytes:
    try:
        from weasyprint import HTML

        return HTML(string=html).write_pdf()
    except Exception as exc:
        raise ReportRenderError("PDF renderer is unavailable in this runtime") from exc


def _render_report_pptx(payload: dict[str, Any]) -> bytes:
    try:
        from pptx import Presentation
        from pptx.dml.color import RGBColor
        from pptx.enum.shapes import MSO_SHAPE
        from pptx.util import Inches, Pt
    except Exception as exc:
        raise ReportRenderError("PPTX renderer is unavailable in this runtime") from exc
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    _pptx_title(slide, str(payload.get("title", "Отчёт по синтетическому анализу")), Inches, Pt)
    _pptx_label(slide, Inches, Pt)
    snapshot = payload.get("snapshot", {})
    _add_ppt_text(slide, f"Срез {snapshot.get('snapshot_date', '')} · версия {snapshot.get('version', '')}", 0.6, 1.25, 10, Inches, Pt, size=12, color=RGBColor(82, 100, 123))
    rows = _selected_report_sections(payload)
    for index, (label, value) in enumerate(rows[:12]):
        y = 1.75 + index * 0.38
        _add_ppt_text(slide, label, 0.65, y, 3.7, Inches, Pt, size=13)
        _add_ppt_text(slide, _format_value(value), 4.4, y, 8.0, Inches, Pt, size=13)
    points = _chart_items(payload, rows)
    if points:
        chart_slide = presentation.slides.add_slide(presentation.slide_layouts[6])
        _pptx_title(chart_slide, "Диаграмма выбранных показателей", Inches, Pt)
        _pptx_label(chart_slide, Inches, Pt)
        maximum = max((value for _, value in points[:10]), default=1) or 1
        for index, (label, value) in enumerate(points[:10]):
            y = 1.55 + index * 0.47
            _add_ppt_text(chart_slide, label[:50], 0.65, y, 3.6, Inches, Pt, size=11)
            width = max(0.06, min(7.0, 7 * value / maximum))
            shape = chart_slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(4.2), Inches(y + 0.04), Inches(width), Inches(0.18))
            shape.fill.solid()
            shape.fill.fore_color.rgb = RGBColor(57, 117, 174)
            shape.line.fill.background()
            _add_ppt_text(chart_slide, f"{value:g}", 4.3 + width, y, 1.2, Inches, Pt, size=10)
    output = BytesIO()
    presentation.save(output)
    return output.getvalue()


def _graph_png(payload: dict[str, Any]) -> bytes:
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception as exc:
        raise ReportRenderError("PNG renderer is unavailable in this runtime") from exc
    nodes = payload.get("nodes", [])
    if nodes:
        width = 1500
        positions, height = _node_layout(nodes, width)
        height = max(540, height)
        image = Image.new("RGB", (width, height), "white")
        draw = ImageDraw.Draw(image)
        font = ImageFont.load_default()
        draw.text((32, 30), "Граф покрытия портфеля ДМС", fill="#172b4d", font=font)
        draw.text((32, 52), "SYNTHETIC DATA · СИНТЕТИЧЕСКИЕ ДАННЫЕ", fill="#285b9b", font=font)
        draw.text((32, 74), f"Срез {payload.get('snapshot_date', '')} · версия {payload.get('snapshot_version', '')}", fill="#52647b", font=font)
        for edge in payload.get("edges", []):
            if edge["source"] in positions and edge["target"] in positions:
                draw.line((*positions[edge["source"]], *positions[edge["target"]]), fill="#9aaabd", width=2)
        for node in nodes:
            x, y = positions[node["id"]]
            kind = node.get("type")
            if kind == "group":
                bounds = (x - 46, y - 32, x + 46, y + 32)
                draw.ellipse(bounds, fill="#edf4ff", outline="#8ba9ca", width=2)
                group_label = str(node.get("label", "Группа"))[:14] if "group" in payload.get("selected_fields", []) else "Группа"
                draw.text((x - 40, y - 6), group_label, fill="#172b4d", font=font)
                metrics = node.get("metrics", {})
                chosen = [str(metrics.get(field)) for field in payload.get("selected_fields", []) if field in {"present", "absent", "disconnected", "unknown", "total", "known_count"}]
                if chosen:
                    draw.text((x - 40, y + 12), " ".join(chosen)[:20], fill="#435872", font=font)
            elif kind == "client":
                status = node.get("dms_state", "unknown")
                fill = {"present": "#d7f0e5", "absent": "#e8edf4", "disconnected": "#fff0d8", "unknown": "#f0e9fa"}.get(status, "#f0e9fa") if status in payload.get("selected_fields", []) else "#edf1f5"
                highlighted = node.get("source_client_id") == payload.get("highlighted_client_id")
                draw.ellipse((x - 11, y - 11, x + 11, y + 11), fill=fill, outline="#d66b2c" if highlighted else "#71849b", width=3 if highlighted else 1)
                if "client_name" in payload.get("selected_fields", []):
                    draw.text((x + 16, y - 5), str(node.get("label", "Клиент"))[:20], fill="#172b4d", font=font)
            else:
                draw.rounded_rectangle((x - 62, y - 20, x + 62, y + 20), radius=8, fill="#dcecff" if kind == "product" else "#f1f3e8", outline="#8ba9ca", width=2)
                draw.text((x - 50, y - 5), str(node.get("label", "Продукт"))[:18], fill="#172b4d", font=font)
        output = BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()
    aggregates = payload.get("aggregates", [])
    width, row_height = 1200, 64
    height = max(360, 190 + row_height * len(aggregates))
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default()
    draw.text((42, 34), "Покрытие портфеля ДМС", fill="#172b4d", font=font)
    draw.text((42, 60), "SYNTHETIC DATA · СИНТЕТИЧЕСКИЕ ДАННЫЕ", fill="#285b9b", font=font)
    draw.text((42, 86), f"Срез {payload.get('snapshot_date', '')} · версия {payload.get('snapshot_version', '')}", fill="#52647b", font=font)
    fields = payload.get("selected_fields", [])
    labels = {"group": "Группа", "present": "Есть", "absent": "Не обнаружен", "disconnected": "Отключён", "unknown": "Неизвестно", "total": "Всего", "known_count": "Известно", "observed_share": "Доля"}
    for index, row in enumerate(aggregates):
        y = 130 + index * row_height
        draw.line((40, y + 42, width - 40, y + 42), fill="#dce3eb")
        label = str(row.get("group", "Все клиенты"))
        draw.text((44, y), label[:30], fill="#172b4d", font=font)
        values = [(labels[field], row.get(field)) for field in fields if field in labels and field != "group"]
        draw.text((360, y), "  ·  ".join(label for label, _ in values)[:110], fill="#435872", font=font)
        draw.text((360, y + 20), "  ·  ".join(_format_value(value) for _, value in values)[:110], fill="#172b4d", font=font)
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def _render_graph_pptx(payload: dict[str, Any]) -> bytes:
    try:
        from pptx import Presentation
        from pptx.dml.color import RGBColor
        from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
        from pptx.util import Inches, Pt
    except Exception as exc:
        raise ReportRenderError("PPTX renderer is unavailable in this runtime") from exc
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    _pptx_title(slide, "Граф покрытия ДМС", Inches, Pt)
    _pptx_label(slide, Inches, Pt)
    _add_ppt_text(slide, f"Срез {payload.get('snapshot_date', '')} · версия {payload.get('snapshot_version', '')}", 0.6, 1.25, 10, Inches, Pt, size=12, color=RGBColor(82, 100, 123))
    nodes = payload.get("nodes", [])
    if nodes:
        positions, height = _node_layout(nodes, 1500)
        width_inches = 12.1
        height_inches = 5.6
        point_by_id = {
            node_id: (0.6 + x / 1500 * width_inches, 1.55 + y / height * height_inches)
            for node_id, (x, y) in positions.items()
        }
        for edge in payload.get("edges", []):
            if edge["source"] in point_by_id and edge["target"] in point_by_id:
                sx, sy = point_by_id[edge["source"]]
                tx, ty = point_by_id[edge["target"]]
                connector = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(sx), Inches(sy), Inches(tx), Inches(ty))
                connector.line.color.rgb = RGBColor(154, 170, 189)
                connector.line.width = Pt(0.7)
        for node in nodes:
            x, y = point_by_id[node["id"]]
            kind = node.get("type")
            if kind == "group":
                shape = slide.shapes.add_shape(MSO_SHAPE.OVAL, Inches(x - 0.38), Inches(y - 0.25), Inches(0.76), Inches(0.5))
                label = str(node.get("label", "Группа"))[:18] if "group" in payload.get("selected_fields", []) else "Группа"
            elif kind == "client":
                shape = slide.shapes.add_shape(MSO_SHAPE.OVAL, Inches(x - 0.12), Inches(y - 0.1), Inches(0.24), Inches(0.2))
                label = str(node.get("label", "Клиент"))[:18]
            else:
                shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x - 0.42), Inches(y - 0.18), Inches(0.84), Inches(0.36))
                label = str(node.get("label", "Продукт"))[:18]
            shape.fill.solid()
            if kind == "client" and node.get("dms_state") in payload.get("selected_fields", []):
                state_colors = {"present": RGBColor(215, 240, 229), "absent": RGBColor(232, 237, 244), "disconnected": RGBColor(255, 240, 216), "unknown": RGBColor(240, 233, 250)}
                shape.fill.fore_color.rgb = state_colors.get(node.get("dms_state"), RGBColor(232, 237, 244))
            else:
                shape.fill.fore_color.rgb = RGBColor(237, 244, 255) if kind == "group" else RGBColor(220, 236, 255) if kind == "product" else RGBColor(241, 243, 232) if kind == "bank_product" else RGBColor(237, 241, 245)
            shape.line.color.rgb = RGBColor(139, 169, 202)
            if kind != "client":
                if kind == "group":
                    metrics = node.get("metrics", {})
                    metric_values = [f"{field} {metrics.get(field)}" for field in payload.get("selected_fields", []) if field in {"present", "absent", "disconnected", "unknown", "total", "known_count"}]
                    if metric_values:
                        label = f"{label}\n{' '.join(metric_values)[:24]}"
                shape.text_frame.text = label
                shape.text_frame.paragraphs[0].font.size = Pt(8)
            elif node.get("dms_state") in payload.get("selected_fields", []):
                cues = {"present": "✓", "absent": "−", "disconnected": "↘", "unknown": "?"}
                shape.text_frame.text = cues[node["dms_state"]]
                shape.text_frame.paragraphs[0].font.size = Pt(7)
            elif "client_name" in payload.get("selected_fields", []):
                _add_ppt_text(slide, label, x + 0.14, y - 0.08, 1.4, Inches, Pt, size=7)
    else:
        aggregates = payload.get("aggregates", [])
        for index, row in enumerate(aggregates[:12]):
            y = 1.7 + index * 0.42
            _add_ppt_text(slide, str(row.get("group", "Все клиенты")), 0.65, y, 3.1, Inches, Pt, size=12)
            values = [row.get(field, 0) for field in ("present", "absent", "disconnected", "unknown")]
            _add_ppt_text(slide, f"Есть {values[0]} · Не обнаружен {values[1]} · Отключён {values[2]} · Неизвестно {values[3]}", 3.8, y, 8.2, Inches, Pt, size=11)
    output = BytesIO()
    presentation.save(output)
    return output.getvalue()


def _selected_report_sections(payload: dict[str, Any]) -> list[tuple[str, Any]]:
    labels = payload.get("field_labels", {})
    values = payload.get("field_values", {})
    return [(labels[field], values.get(field)) for field in payload.get("selected_fields", []) if field in labels]


def _chart_items(payload: dict[str, Any], sections: list[tuple[str, Any]]) -> list[tuple[str, float]]:
    values = payload.get("field_values", {})
    points: list[tuple[str, float]] = []
    for field in payload.get("selected_fields", []):
        value = values.get(field)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            points.append((str(payload.get("field_labels", {}).get(field, field)), float(value)))
        elif field == "distribution" and isinstance(value, list):
            points.extend(
                (str(row.get("group", "Группа")), float(row.get("total", 0)))
                for row in value
                if isinstance(row, dict) and isinstance(row.get("total"), (int, float))
            )
        elif isinstance(value, dict):
            points.extend(
                (f"{payload.get('field_labels', {}).get(field, field)} · {key}", float(item))
                for key, item in value.items()
                if isinstance(item, (int, float)) and not isinstance(item, bool)
            )
    return points


def _format_value(value: Any) -> str:
    if value is None:
        return "Не указано"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def _pptx_title(slide: Any, title: str, inches: Any, pt: Any) -> None:
    _add_ppt_text(slide, title, 0.6, 0.45, 11.8, inches, pt, size=22, bold=True)


def _pptx_label(slide: Any, inches: Any, pt: Any) -> None:
    _add_ppt_text(slide, "SYNTHETIC DATA · СИНТЕТИЧЕСКИЕ ДАННЫЕ", 0.6, 0.95, 11.5, inches, pt, size=10, color=None)


def _add_ppt_text(slide: Any, text: str, x: float, y: float, width: float, inches: Any, pt: Any, *, size: int, bold: bool = False, color: Any = None) -> None:
    from pptx.dml.color import RGBColor

    shape = slide.shapes.add_textbox(inches(x), inches(y), inches(width), inches(0.3))
    paragraph = shape.text_frame.paragraphs[0]
    paragraph.text = text
    paragraph.font.size = pt(size)
    paragraph.font.bold = bold
    paragraph.font.color.rgb = color or RGBColor(40, 91, 155)
