"""PDF, PPTX, and graph renderers for selected synthetic aggregates."""

from __future__ import annotations

from html import escape
from io import BytesIO
import json
import re
from typing import Any
from xml.sax.saxutils import escape as xml_escape


class ReportRenderError(RuntimeError):
    """A selected report/export format cannot be rendered in this runtime."""


def _fact_label(kind: str | None) -> str:
    return {"employee_count": "Численность сотрудников", "warning": "Предупреждение", "risk": "Риск", "concern": "Замечание", "restriction": "Ограничение"}.get(kind or "", "Сведение из источника")


def _plain_agent_text(value: str) -> str:
    lines = []
    for raw in value.splitlines():
        line = raw.strip()
        if not line or re.fullmatch(r"[|:\- ]+", line):
            continue
        if line.startswith("|") and line.endswith("|"):
            line = " · ".join(part.strip() for part in line.strip("|").split("|"))
        line = re.sub(r"^#{1,4}\s*", "", line)
        line = re.sub(r"^[-*]\s+", "• ", line)
        lines.append(line.replace("**", "").replace("`", ""))
    return "\n".join(lines)


_AGENT_STATE_LABELS = {
    "present": "подключён",
    "absent": "не подключён",
    "disconnected": "отключён",
    "unknown": "статус не указан",
    "not_observed": "нет записи в срезе",
}


def _agent_brief_text(agent: dict[str, Any] | None) -> str:
    if not agent:
        return "Не запускался"
    lines = [f"Коротко: {_plain_agent_text(str(agent.get('summary', agent.get('answer', ''))))}"]
    proposals = agent.get("proposals") or []
    if proposals:
        lines.append("Что обсудить:")
        for part in proposals:
            state = _AGENT_STATE_LABELS.get(str(part.get("client_state")), "")
            lines.append(
                f"— {part.get('product_name', '')}" + (f" ({state})" if state else "")
                + f": {part.get('reason', '')} Вопрос: {part.get('question', '')}"
            )
    uncertainties = agent.get("uncertainties") or []
    if uncertainties:
        lines.append("Что уточнить: " + "; ".join(str(item) for item in uncertainties))
    return "\n".join(lines)


def render_report(payload: dict[str, Any], output_format: str) -> bytes:
    try:
        from app.services.report_documents import render_report_document

        return render_report_document(payload, output_format)
    except ReportRenderError:
        raise
    except Exception as exc:
        if output_format not in {"pdf", "pptx", "xlsx"}:
            raise ReportRenderError("Unsupported report format") from exc
        raise ReportRenderError(f"{output_format.upper()} report renderer is unavailable") from exc


def render_graph_export(payload: dict[str, Any], output_format: str) -> bytes:
    svg = graph_svg(payload)
    if output_format == "svg":
        return svg.encode("utf-8")
    if output_format == "png":
        return _graph_png(payload)
    if output_format == "pdf":
        return _render_pdf(_graph_pdf_html(payload))
    if output_format == "pptx":
        return _render_graph_pptx(payload)
    raise ReportRenderError("Unsupported graph export format")


def graph_svg(payload: dict[str, Any]) -> str:
    nodes = payload.get("nodes", [])
    if nodes:
        if not any(node.get("type") == "client" for node in nodes):
            return _aggregate_graph_svg(payload)
        return _graph_node_svg(payload, nodes)
    return _aggregate_graph_svg(payload)


def _graph_filters(payload: dict[str, Any]) -> str:
    filters = payload.get("applied_filters") or {}
    labels = {
        "regional_centers": "регионы",
        "cities": "города",
        "segments": "сегменты",
        "activity_types": "виды деятельности",
    }
    parts = [
        f"{labels[field]}: {', '.join(str(item) for item in filters[field])}"
        for field in labels
        if filters.get(field)
    ]
    if filters.get("product_codes"):
        parts.append("продукты: " + ", ".join(str(item) for item in filters["product_codes"]))
    if filters.get("dms_states"):
        parts.append("состояния: " + ", ".join(str(item) for item in filters["dms_states"]))
    if filters.get("is_active") is not None:
        parts.append("активность: " + ("активные" if filters["is_active"] else "неактивные"))
    return " · ".join(parts) or "Все компании выбранного среза"


def _aggregate_graph_svg(payload: dict[str, Any]) -> str:
    rows = payload.get("aggregates", [])
    width = 1440
    row_height = 88
    height = max(350, 190 + row_height * len(rows))
    colors = {
        "present": "#16866c",
        "absent": "#d08a35",
        "disconnected": "#b84d56",
        "unknown": "#8064a2",
        "not_observed": "#9aa8b8",
    }
    labels = {
        "present": "Подключён",
        "absent": "Не подключён",
        "disconnected": "Отключён",
        "unknown": "Статус не указан",
        "not_observed": "Нет записи",
    }
    snapshot_date = xml_escape(str(payload.get("snapshot_date", "—")))
    snapshot_version = xml_escape(str(payload.get("snapshot_version", "—")))
    filters = xml_escape(_graph_filters(payload)[:52])
    total = sum(int(row.get("total") or 0) for row in rows)
    legend = []
    legend_x = 44
    for state, label in labels.items():
        legend.append(
            f'<rect x="{legend_x}" y="132" width="13" height="13" rx="3" fill="{colors[state]}"/>'
            f'<text x="{legend_x + 19}" y="143" class="legend">{xml_escape(label)}</text>'
        )
        legend_x += 172 if state in {"present", "absent", "disconnected"} else 205
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<defs><linearGradient id="header" x1="0" x2="1"><stop stop-color="#123b5e"/><stop offset="1" stop-color="#1b6172"/></linearGradient></defs>',
        '<rect width="100%" height="100%" fill="#f6f9fb"/>',
        '<rect x="24" y="22" width="1392" height="92" rx="16" fill="url(#header)"/>',
        '<text x="48" y="54" class="title">Покрытие по группам</text>',
        '<text x="48" y="82" class="meta">Срез {}</text>'.format(f"{snapshot_date} · версия {snapshot_version} · {total} компаний"),
        '<text x="1030" y="52" class="badge">SYNTHETIC DATA</text>',
        f'<text x="1030" y="80" class="meta">{filters}</text>',
        '<text x="48" y="103" class="footnote">Агрегированное распределение состояний · неизвестные статусы и отсутствие записи показаны отдельно</text>',
        *legend,
        '<text x="360" y="171" class="axis">Распределение состояний</text>',
        '<text x="1130" y="171" class="axis">Доля среди известных</text>',
    ]
    for index, row in enumerate(rows):
        y = 186 + index * row_height
        group = xml_escape(str(row.get("group", "Не указано")))
        group_total = max(0, int(row.get("total") or 0))
        known = max(0, int(row.get("known_count") or 0))
        share = row.get("observed_share")
        lines.extend([
            f'<rect x="34" y="{y}" width="1372" height="70" rx="10" fill="#ffffff" stroke="#e0e8ee"/>',
            f'<text x="52" y="{y + 28}" class="group">{group}</text>',
            f'<text x="52" y="{y + 49}" class="sub">{group_total} компаний · {known} с известным статусом</text>',
            f'<rect x="350" y="{y + 23}" width="690" height="23" rx="6" fill="#e9eef2"/>',
        ])
        offset = 0.0
        for state in labels:
            count = max(0, int(row.get(state) or 0))
            segment_width = 690 * count / group_total if group_total else 0
            if segment_width > 0:
                lines.append(
                    f'<rect x="{350 + offset:.1f}" y="{y + 23}" width="{segment_width:.1f}" height="23" '
                    f'fill="{colors[state]}"/>'
                )
                if segment_width > 28:
                    lines.append(
                        f'<text x="{350 + offset + segment_width / 2:.1f}" y="{y + 39}" '
                        f'text-anchor="middle" class="bar-label">{count}</text>'
                    )
                offset += segment_width
        lines.extend([
            f'<text x="1072" y="{y + 39}" class="share">{("—" if share is None else f"{share * 100:.1f}%")}</text>',
            f'<text x="1180" y="{y + 39}" class="sub">{int(row.get("present") or 0)} / {known}</text>',
        ])
    lines.extend([
        '<style>.title{font:700 25px Arial,sans-serif;fill:#fff}.meta{font:12px Arial,sans-serif;fill:#d7e5ef}.badge{font:700 11px Arial,sans-serif;fill:#a7d6c6}.footnote{font:10px Arial,sans-serif;fill:#a7d6c6}.legend{font:11px Arial,sans-serif;fill:#4c6378}.axis{font:700 11px Arial,sans-serif;fill:#74869a}.group{font:700 15px Arial,sans-serif;fill:#173c58}.sub{font:11px Arial,sans-serif;fill:#75879a}.share{font:700 17px Arial,sans-serif;fill:#176c60}.bar-label{font:700 10px Arial,sans-serif;fill:#fff}</style>',
        '</svg>',
    ])
    return "".join(lines)


def _graph_node_svg(payload: dict[str, Any], nodes: list[dict[str, Any]]) -> str:
    width = 1500
    positions, height = _node_layout(nodes, width)
    state_cues = {"present": "✓", "absent": "−", "disconnected": "↘", "unknown": "?", "not_observed": "∅"}
    state_fills = {
        "present": "#d7f0e5", "absent": "#e8edf4", "disconnected": "#fff0d8",
        "unknown": "#f0e9fa", "not_observed": "#e8edf1",
    }
    state_labels = {
        "present": ("Подключён", "#16866c"),
        "absent": ("Не подключён", "#d08a35"),
        "disconnected": ("Отключён", "#b84d56"),
        "unknown": ("Статус не указан", "#8064a2"),
        "not_observed": ("Нет записи", "#9aa8b8"),
    }
    filters = _graph_filters(payload)
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<defs><linearGradient id="graph-header" x1="0" x2="1"><stop stop-color="#123b5e"/><stop offset="1" stop-color="#1b6172"/></linearGradient></defs>',
        '<rect width="100%" height="100%" fill="#f6f9fb"/>',
        '<rect x="20" y="16" width="1460" height="104" rx="14" fill="url(#graph-header)"/>',
        '<text x="42" y="49" font-family="Arial,sans-serif" font-size="24" font-weight="700" fill="#ffffff">Граф портфеля компаний</text>',
        '<text x="42" y="74" font-family="Arial,sans-serif" font-size="11" font-weight="700" fill="#a7d6c6">SYNTHETIC DATA · СИНТЕТИЧЕСКИЕ ДАННЫЕ</text>',
        f'<text x="42" y="98" font-family="Arial,sans-serif" font-size="11" fill="#d7e5ef">Срез {xml_escape(str(payload.get("snapshot_date", "—")))} · версия {xml_escape(str(payload.get("snapshot_version", "—")))} · {xml_escape(filters[:100])}</text>',
    ]
    legend_x = 42
    for state, (label, color) in state_labels.items():
        lines.append(
            f'<circle cx="{legend_x + 6}" cy="141" r="6" fill="{color}"/>'
            f'<text x="{legend_x + 17}" y="145" font-family="Arial,sans-serif" font-size="10" fill="#526a80">{xml_escape(label)}</text>'
        )
        legend_x += 172 if state in {"present", "absent", "disconnected"} else 190
    lines.append(
        '<text x="42" y="169" font-family="Arial,sans-serif" font-size="10" fill="#718398">'
        'Кружок — компания · овал — группа · карточка — продукт · контур оранжевый — выбранная компания</text>'
    )
    for edge in payload.get("edges", []):
        source = positions.get(edge["source"])
        target = positions.get(edge["target"])
        if source and target:
            color = {"uses_product": "#16866c", "has_context_product": "#929b70"}.get(edge.get("type"), "#a9b8c5")
            lines.append(f'<line x1="{source[0]}" y1="{source[1]}" x2="{target[0]}" y2="{target[1]}" stroke="{color}" stroke-width="1.25" opacity=".58"/>')
    fields = payload.get("selected_fields", [])
    labels = {"present": "Есть", "absent": "Не подключён", "disconnected": "Отключён", "unknown": "Неизв.", "not_observed": "Нет записи", "total": "Всего", "known_count": "Известно", "observed_share": "Доля"}
    for node in nodes:
        x, y = positions[node["id"]]
        kind = node.get("type")
        if kind == "group":
            lines.append(f'<ellipse cx="{x}" cy="{y}" rx="67" ry="36" fill="#eaf2f8" stroke="#83a5bf" stroke-width="2"/>')
            group_label = str(node.get("label", "Группа"))[:18] if "group" in fields else "Группа"
            lines.append(f'<text x="{x}" y="{y - 4}" text-anchor="middle" font-family="Arial,sans-serif" font-size="12" font-weight="700" fill="#173c58">{xml_escape(group_label)}</text>')
            metrics = node.get("metrics", {})
            metric_values = [f"{labels[field]} {metrics.get(field)}" for field in fields if field in labels and field != "group"]
            lines.append(f'<text x="{x}" y="{y + 14}" text-anchor="middle" font-family="Arial,sans-serif" font-size="9" fill="#526a80">{xml_escape(" · ".join(metric_values)[:38])}</text>')
        elif kind == "client":
            status = node.get("dms_state", "unknown")
            highlighted = node.get("source_client_id") == payload.get("highlighted_client_id")
            stroke = "#e07835" if highlighted else "#70869a"
            stroke_width = 3.5 if highlighted else 1.3
            fill = state_fills.get(status, "#eef1f4") if status in fields else "#eef1f4"
            lines.append(f'<circle cx="{x}" cy="{y}" r="12" fill="{fill}" stroke="{stroke}" stroke-width="{stroke_width}"/>')
            if status in fields:
                lines.append(f'<text x="{x}" y="{y + 4}" text-anchor="middle" font-family="Arial,sans-serif" font-size="10" font-weight="700" fill="#173c58">{state_cues.get(status, "?")}</text>')
            if "client_name" in fields:
                lines.append(f'<text x="{x + 18}" y="{y + 4}" font-family="Arial,sans-serif" font-size="10" fill="#2a455c">{xml_escape(str(node.get("label", "Клиент"))[:24])}</text>')
        else:
            rect_width = 142 if kind == "product" else 174
            fill = "#d9eee8" if kind == "product" else "#eef1e6"
            lines.append(f'<rect x="{x - rect_width / 2}" y="{y - 22}" width="{rect_width}" height="44" rx="11" fill="{fill}" stroke="#83a5bf" stroke-width="1.6"/>')
            lines.append(f'<text x="{x}" y="{y + 4}" text-anchor="middle" font-family="Arial,sans-serif" font-size="11" font-weight="700" fill="#173c58">{xml_escape(str(node.get("label", "Продукт"))[:24])}</text>')
    lines.append('</svg>')
    return "".join(lines)


def _node_layout(nodes: list[dict[str, Any]], width: int) -> tuple[dict[str, tuple[int, int]], int]:
    groups = [node for node in nodes if node.get("type") == "group"]
    clients = [node for node in nodes if node.get("type") == "client"]
    other = [node for node in nodes if node.get("type") not in {"group", "client"}]
    row_height = 34
    top = 190
    height = max(560, top + max(1, len(clients)) * row_height + 70)
    positions: dict[str, tuple[int, int]] = {}
    client_indices: dict[str, list[int]] = {}
    for index, node in enumerate(clients):
        group = str(node.get("group", "Не указано"))
        client_indices.setdefault(group, []).append(index)
        positions[node["id"]] = (500 + (index % 2) * 220, top + index * row_height)
    for index, node in enumerate(groups):
        indexes = client_indices.get(str(node.get("label")))
        if indexes:
            center_index = (indexes[0] + indexes[-1]) / 2
            group_y = top + round(center_index * row_height)
        else:
            group_y = round(top + (height - top - 60) * (index + 1) / (len(groups) + 1))
        positions[node["id"]] = (170, group_y)
    bank = [node for node in other if node.get("type") == "bank_product"]
    products = [node for node in other if node.get("type") != "bank_product"]
    for index, node in enumerate(bank):
        positions[node["id"]] = (width - 160, 205 + index * 62)
    for index, node in enumerate(products):
        product_y = round(height * 0.54 + index * 70)
        positions[node["id"]] = (width - 160, min(height - 58, product_y))
    return positions, height


def _product_summary_chart(rows: list[dict[str, Any]]) -> str:
    """Inline SVG survives PDF rendering and shows actual product state distribution."""
    if not rows:
        return ""
    colors = {"present": "#2d8a70", "absent": "#d79a4d", "disconnected": "#b85c5c", "unknown": "#9983c6", "not_observed": "#cbd5df"}
    labels = {"present": "Есть", "absent": "Не подключён", "disconnected": "Отключён", "unknown": "Статус не указан", "not_observed": "Нет записи"}
    visible = rows[:18]
    height = 72 + len(visible) * 28
    lines = [f'<section><h2>Граф покрытия по продуктам</h2><svg class="coverage-chart" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 {height}" role="img" aria-label="Распределение состояний выбранных продуктов">']
    legend_x = 10
    for key, color in colors.items():
        lines.append(f'<rect x="{legend_x}" y="8" width="10" height="10" fill="{color}"/><text x="{legend_x + 14}" y="17" font-size="10" fill="#435872">{labels[key]}</text>')
        legend_x += {"present": 80, "absent": 140, "disconnected": 105, "unknown": 155, "not_observed": 100}[key]
    for index, row in enumerate(visible):
        y = 42 + index * 28
        name = escape(str(row.get("product", ""))[:36])
        total = max(1, int(row.get("total") or 0))
        lines.append(f'<text x="8" y="{y + 11}" font-size="10" fill="#172b4d">{name}</text>')
        x = 285
        for key, color in colors.items():
            count = max(0, int(row.get(key) or 0))
            width = 550 * count / total
            if width:
                lines.append(f'<rect x="{x:.1f}" y="{y}" width="{width:.1f}" height="16" rx="2" fill="{color}"/>')
            x += width
        lines.append(f'<text x="850" y="{y + 12}" font-size="10" fill="#435872">{row.get("total", 0)}</text>')
    lines.append('</svg></section>')
    return "".join(lines)


def _report_html(payload: dict[str, Any]) -> str:
    values = payload.get("field_values", {})
    selected_fields = payload.get("selected_fields", [])
    labels = payload.get("field_labels", {})
    blocks: list[str] = []
    snapshot = payload.get("snapshot", {})
    if "snapshot" in selected_fields:
        blocks.append(f"<p class='meta'>Срез на {escape(str(snapshot.get('snapshot_date', '—')))} · версия {escape(str(snapshot.get('version', '—')))}</p>")
    if "applied_filters" in selected_fields:
        filter_items = "".join(f"<li>{escape(str(line))}</li>" for line in payload.get("display_filters", []))
        blocks.append(f"<section><h2>Фильтры отчёта</h2><ul class='filters'>{filter_items or '<li>Все компании выбранного среза</li>'}</ul></section>")

    status_labels = {"present": "Есть", "absent": "Не подключён", "disconnected": "Отключён", "unknown": "Статус не указан", "not_observed": "Нет записи"}
    company_field_labels = {
        "source_client_id": "ID компании", "client_name": "Название компании", "inn": "ИНН", "region": "Региональный центр",
        "segment": "Сегмент", "city": "Город", "activity_type": "Вид деятельности", "employee_count": "Численность", "is_active": "Активность клиента",
    }
    choice_labels = {"accepted": "Принято к рассмотрению", "postponed": "Отложено", "irrelevant": "Не актуально"}
    fact_labels = {"employee_count": "Численность сотрудников", "warning": "Предупреждение", "risk": "Риск", "concern": "Замечание", "restriction": "Ограничение"}
    for field in selected_fields:
        if field in {"snapshot", "applied_filters"}:
            continue
        if field == "product_summary":
            rows = [[item.get("product"), _product_kind_label(item.get("kind")), item.get("total"), item.get("present"), item.get("absent"), item.get("disconnected"), item.get("unknown"), item.get("not_observed"), "—" if item.get("share") is None else f"{item['share'] * 100:.1f}%"] for item in values.get(field, [])]
            blocks.append(_product_summary_chart(values.get(field, [])))
            blocks.append(_html_table("Сводка по продуктам", ["Продукт", "Тип", "Компаний", "Есть", "Не подключён", "Отключён", "Статус не указан", "Нет записи", "Доля среди известных"], rows))
        elif field == "product_states":
            names: dict[str, str] = {item["code"]: item["name"] for item in payload.get("product_columns", [])}
            companies: dict[str, dict[str, Any]] = {}
            for item in values.get(field, []):
                names.setdefault(item["product_code"], item.get("product", item["product_code"]))
                company = companies.setdefault(item["source_client_id"], {"name": item.get("company", ""), "region": item.get("region") or "Не указано", "states": {}})
                company["states"][item["product_code"]] = status_labels.get(item.get("state"), item.get("state"))
            codes = list(names)
            company_items = sorted(companies.items())
            for start in range(0, len(codes), 6):
                product_codes = codes[start:start + 6]
                rows = [[source_id, company["name"], company["region"], *[company["states"].get(code, "Нет записи") for code in product_codes]] for source_id, company in company_items]
                title = f"Матрица продуктов · продукты {start + 1}–{start + len(product_codes)} из {len(codes)}"
                blocks.append(_html_table(title, ["ID", "Компания", "Регион", *[names[code] for code in product_codes]], rows, "В выборке нет компаний."))
            if not codes:
                blocks.append(_html_table("Матрица продуктов · компания × продукт", ["ID", "Компания", "Регион"], [], "В выборке нет компаний."))
        elif field == "product_intersections":
            rows = [[item.get("first_product"), item.get("second_product"), item.get("both_present", 0), item.get("first_present_second_absent", 0), item.get("first_present_second_disconnected", 0), item.get("second_present_first_absent", 0), item.get("second_present_first_disconnected", 0), item.get("explicit_gap_count", 0), item.get("first_present_second_unknown", 0), item.get("first_present_second_not_observed", 0), item.get("second_present_first_unknown", 0), item.get("second_present_first_not_observed", 0)] for item in values.get(field, [])]
            note = "Явный разрыв считается по состояниям «не подключён» и «отключён». Запись без статуса и отсутствие записи показаны отдельно."
            blocks.append(_html_table("Пересечения продуктов", ["Продукт A", "Продукт B", "Оба есть", "A есть · B не подключён", "A есть · B отключён", "B есть · A не подключён", "B есть · A отключён", "Явные разрывы", "A есть · B статус не указан", "A есть · B нет записи", "B есть · A статус не указан", "B есть · A нет записи"], rows, "Для выбранных продуктов пересечений нет.", note))
        elif field == "product_recommendations":
            rows = [[item.get("company"), item.get("product_name"), status_labels.get(item.get("current_state")), ", ".join(item.get("shared_products", [])), f"{item.get('support_count', 0)} из {item.get('peer_count', 0)}", item.get("reason"), item.get("qualification_question")] for item in values.get(field, [])]
            blocks.append(_html_table("Продукты для обсуждения", ["Компания", "Продукт", "Текущий статус", "Общие продукты", "Похожие компании", "Основание", "Вопрос для проверки"], rows, "По выбранным продуктам предложений с подтверждённым статусом нет.", "Гипотезы для разговора, потребность клиента не подтверждена."))
        elif field == "company_profile":
            fields = payload.get("company_fields", [])
            rows = [[_format_value(item.get(key)) for key in fields] for item in values.get(field, [])]
            blocks.append(_html_table("Поля компаний", [company_field_labels.get(key, key) for key in fields], rows, "В выборке нет компаний."))
        elif field == "manager_notes":
            rows = [[item.get("client_name"), item.get("source_client_id"), choice_labels.get(item.get("choice"), item.get("choice")), item.get("reason"), _role_label(item.get("demo_role")), item.get("created_at")] for item in values.get(field, [])]
            blocks.append(_html_table("Заметки менеджера", ["Компания", "ID", "Решение", "Заметка", "Роль", "Сохранено"], rows, "Для компаний этой выборки заметок нет."))
        elif field == "company_briefs":
            for item in values.get(field, []):
                heading = escape(str(item.get("company", "Компания")))
                details = " · ".join(str(value) for value in (item.get("source_client_id"), item.get("region"), item.get("segment"), item.get("activity_type")) if value)
                products = ", ".join(f"{part.get('name')}: {status_labels.get(part.get('state'), 'Нет записи')}" for part in item.get("products", []))
                proposals = "".join(f"<li><strong>{escape(str(part.get('product_name', '')))}</strong>: {escape(str(part.get('reason', '')))} Вопрос: {escape(str(part.get('qualification_question', '')))}</li>" for part in item.get("recommendations", []))
                notes = "".join(f"<li>{escape(str(note.get('reason', '')))} ({escape(str(note.get('created_at', '')))} )</li>" for note in item.get("notes", []))
                facts = "".join(f"<li>{escape(fact_labels.get(fact.get('kind'), 'Сведение из источника'))}: {escape(', '.join(str(value) for value in fact.get('values', [])))}</li>" for fact in item.get("facts", []))
                sources = "".join(f"<li>{escape(str(source.get('source_name', 'Источник')))} · {escape(str(source.get('locator') or 'локатор не указан'))}: {escape(str(source.get('exact_excerpt', ''))[:220])}</li>" for source in item.get("sources", [])[:8])
                agent = item.get("agent_analysis") or {}
                full_agent_text = _plain_agent_text(str(agent.get("summary", agent.get("answer", ""))))
                short_agent_text = full_agent_text[:700].rsplit(" ", 1)[0] + ("… Полный текст доступен в карточке компании." if len(full_agent_text) > 700 else "")
                public_urls = sorted({url for step in agent.get("trace", []) for url in step.get("sources", []) if isinstance(url, str) and url.startswith("https://www.psbank.ru/")})
                public_links = "".join(f'<li><a href="{escape(url)}">{escape(url)}</a></li>' for url in public_urls[:4])
                agent_proposals_html = "".join(
                    f"<li><strong>{escape(str(part.get('product_name', '')))}</strong>"
                    f" <span class='agent-state'>{escape(_AGENT_STATE_LABELS.get(str(part.get('client_state')), ''))}</span>"
                    f"<br>{escape(str(part.get('reason', '')))}<br><em>Вопрос для уточнения:</em> {escape(str(part.get('question', '')))}</li>"
                    for part in agent.get("proposals", [])
                ) if agent else ""
                uncertainties_html = "".join(f"<li>{escape(str(item))}</li>" for item in (agent.get("uncertainties") or [])) if agent else ""
                if agent:
                    status_note = "Модель была временно недоступна; вывод построен по проверенным данным среза." if agent.get("status") == "partial" else "Вывод ИИ-агента по проверенным данным среза. Это темы для разговора, а не подтверждённая потребность."
                    agent_text = (
                        f"<h3>Вывод ИИ-агента</h3><p><strong>Коротко:</strong> {escape(short_agent_text).replace(chr(10), '<br>')}</p>"
                        f"<p class='note'>{escape(status_note)}</p>"
                        f"{f'<h3>Что обсудить</h3><ul>{agent_proposals_html}</ul>' if agent_proposals_html else '<p>Проверенных продуктовых предложений нет.</p>'}"
                        f"{f'<h3>Что уточнить</h3><ul>{uncertainties_html}</ul>' if uncertainties_html else ''}"
                        f"<p class='note'>Публичные источники: {'ссылки ниже' if public_links else 'не подтверждены'}</p>{f'<ul>{public_links}</ul>' if public_links else ''}"
                    )
                else:
                    agent_text = "<p class='note'>Анализ ИИ-агента для этой компании не запускался.</p>"
                blocks.append(f"<section class='company-brief'><h2>{heading}</h2><p class='meta'>{escape(details)}</p><p><strong>Продукты в выбранном срезе:</strong> {escape(products or 'Нет записей')}</p>{agent_text}<h3>Предложения по сопоставимым компаниям</h3><ul>{proposals or '<li>Не найдены.</li>'}</ul><h3>Подтверждённые факты</h3><ul>{facts or '<li>Не найдены.</li>'}</ul><h3>Источники</h3><ul>{sources or '<li>Не найдены.</li>'}</ul><h3>Заметки менеджера</h3><ul>{notes or '<li>Заметок нет.</li>'}</ul></section>")
        elif field == "distribution":
            rows = [[item.get("group"), item.get("total"), item.get("present"), item.get("absent"), item.get("disconnected"), item.get("unknown"), item.get("known_count"), "—" if item.get("observed_share") is None else f"{item['observed_share'] * 100:.1f}%"] for item in values.get(field, [])]
            blocks.append(_html_table("Распределение по группам", ["Группа", "Всего", "Есть", "Не подключён", "Отключён", "Статус не указан", "Известное", "Доля"], rows))
        elif field in values:
            blocks.append(_html_table(labels.get(field, field), ["Значение"], [[_format_value(values[field])]]))

    return f"""<!doctype html><html lang="ru"><meta charset="utf-8"><style>
      @page {{ size: A4 landscape; margin: 12mm; }} * {{ box-sizing: border-box; }}
      body {{ margin: 0; font-family: Inter, Arial, sans-serif; color: #172b4d; }}
      .top {{ display: flex; justify-content: space-between; align-items: flex-start; border-bottom: 2px solid #1f5f9e; padding-bottom: 11px; }}
      .badge {{ color: #2367a6; font-size: 9px; font-weight: 800; letter-spacing: .12em; }} h1 {{ margin: 5px 0 3px; font-size: 23px; }}
      .meta {{ margin: 8px 0; color: #697d94; font-size: 10px; }} .stamp {{ border: 1px solid #bed2e5; border-radius: 6px; padding: 6px 9px; color: #4a6784; font-size: 9px; font-weight: 700; }}
      h2 {{ margin: 14px 0 7px; color: #526b87; font-size: 10px; letter-spacing: .08em; text-transform: uppercase; }}
      table {{ width: 100%; border-collapse: collapse; table-layout: auto; font-size: 8px; }} th, td {{ padding: 6px 5px; border-bottom: 1px solid #e4e9ef; text-align: left; vertical-align: top; overflow-wrap: anywhere; }}
      thead {{ display: table-header-group; }} thead th {{ background: #eff4f9; color: #455e78; font-size: 7px; }} tbody tr:nth-child(even) {{ background: #fafbfd; }}
      section {{ page-break-inside: auto; }} tr {{ page-break-inside: avoid; }} .company-brief {{ page-break-inside: avoid; border-top: 2px solid #d5e2ef; padding: 12px 0 8px; margin-top: 18px; font-size: 10px; line-height: 1.5; }} .company-brief h2 {{ font-size: 17px; color: #172b4d; text-transform: none; letter-spacing: 0; }} .company-brief h3 {{ font-size: 11px; margin: 13px 0 4px; }} .company-brief li {{ margin: 5px 0; }} .coverage-chart {{ width: 100%; max-height: 300px; margin: 8px 0; }} .filters {{ display: flex; flex-wrap: wrap; gap: 5px 15px; margin: 0; padding: 0; list-style: none; color: #435872; font-size: 9px; }}
      .note {{ margin: 5px 0; color: #718198; font-size: 8px; }} .empty {{ color: #718198; font-size: 10px; }}
      </style><body><div class="top"><div><span class="badge">СИНТЕТИЧЕСКИЙ АНАЛИЗ · ПРОДУКТЫ</span><h1>{escape(str(payload.get('title', 'Отчёт по продуктам портфеля')))}</h1></div><span class="stamp">SYNTHETIC DATA</span></div>
      {''.join(blocks)}<p class="note">{escape(str(payload.get("conclusion", "Описательный результат по выбранным данным. Не является прогнозом или персональной рекомендацией.")))}</p>
      </body></html>"""


def _html_table(title: str, headers: list[str], rows: list[list[Any]], empty_message: str = "Данных нет.", note: str | None = None) -> str:
    if not headers:
        headers = ["Значение"]
    head = "".join(f"<th>{escape(str(value))}</th>" for value in headers)
    body = "".join("<tr>" + "".join(f"<td>{escape(_format_value(value))}</td>" for value in row) + "</tr>" for row in rows)
    if not rows:
        body = f"<tr><td class='empty' colspan='{len(headers)}'>{escape(empty_message)}</td></tr>"
    note_markup = f"<p class='note'>{escape(note)}</p>" if note else ""
    return f"<section><h2>{escape(title)}</h2>{note_markup}<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></section>"


def _graph_html(payload: dict[str, Any], svg: str) -> str:
    title = escape(str(payload.get("title", "Портфель продуктов")))
    return f"""<!doctype html><html lang="ru"><meta charset="utf-8"><style>
    @page {{ size: A4 landscape; margin: 10mm; }} body {{ font-family: sans-serif; color: #172b4d; }}
    h1 {{ font-size: 20px; }} svg {{ width: 100%; height: auto; }} .badge {{ color: #285b9b; }}
    </style><body><h1>{title}</h1><p class="badge">SYNTHETIC DATA · СИНТЕТИЧЕСКИЕ ДАННЫЕ</p>{svg}</body></html>"""


def _graph_pdf_html(payload: dict[str, Any]) -> str:
    clients = [node for node in payload.get("nodes", []) if node.get("type") == "client"]
    if not clients:
        return _graph_html(payload, graph_svg(payload))
    aggregate_payload = {**payload, "nodes": [], "edges": []}
    chart = _aggregate_graph_svg(aggregate_payload)
    state_labels = {
        "present": "Подключён",
        "absent": "Не подключён",
        "disconnected": "Отключён",
        "unknown": "Статус не указан",
        "not_observed": "Нет записи",
    }
    grouped: dict[str, list[dict[str, Any]]] = {}
    for client in clients:
        grouped.setdefault(str(client.get("group") or "Не указано"), []).append(client)
    sections = []
    for group, members in sorted(grouped.items()):
        rows = [
            [client.get("label") if "client_name" in payload.get("selected_fields", []) else "Компания",
             state_labels.get(str(client.get("dms_state")), "Статус не указан")]
            for client in members
        ]
        sections.append(
            f'<section class="group-detail"><h2>{escape(group)}</h2>'
            f'<p>{len(members)} компаний · состояния по выбранному срезу</p>'
            + _html_table("Компании и состояние продукта", ["Компания", "Статус ДМС"], rows)
            + "</section>"
        )
    return f"""<!doctype html><html lang="ru"><meta charset="utf-8"><style>
      @page {{ size: A4 landscape; margin: 12mm 13mm 16mm; @top-left {{ content: "ГРАФ ПОРТФЕЛЯ · SYNTHETIC DATA"; color: #60738a; font: 7pt "DejaVu Sans", sans-serif; }} @bottom-right {{ content: "Страница " counter(page); color: #60738a; font: 8pt "DejaVu Sans", sans-serif; }} }}
      * {{ box-sizing: border-box; }} body {{ margin: 0; color: #18334c; font-family: "DejaVu Sans", sans-serif; font-size: 9pt; }}
      header {{ padding: 18px 22px; border-radius: 10px; background: #123b5e; color: #fff; }}
      h1 {{ margin: 0 0 7px; color: #fff; font-size: 22pt; }} header p {{ margin: 4px 0; color: #d7e5ef; }}
      .badge {{ color: #a7d6c6; font-size: 8pt; font-weight: 700; letter-spacing: 1px; }}
      .summary-chart {{ margin: 14px 0 20px; }} .summary-chart svg {{ width: 100%; height: auto; }}
      .group-detail {{ margin-top: 20px; break-before: page; }} .group-detail h2 {{ margin: 0 0 4px; padding-bottom: 6px; border-bottom: 2px solid #16866c; color: #173c58; font-size: 16pt; }}
      .group-detail p {{ margin: 4px 0 10px; color: #6a7e91; }}
      table {{ width: 100%; border-collapse: collapse; font-size: 8pt; }} thead {{ display: table-header-group; }}
      th {{ padding: 7px; background: #173f60; color: #fff; text-align: left; }}
      td {{ padding: 6px 7px; border-bottom: 1px solid #dfe7ed; }} tbody tr:nth-child(even) {{ background: #f3f7fa; }}
      tr {{ break-inside: avoid; }} .empty {{ color: #75879a; font-style: italic; }}
    </style><body>
      <header><span class="badge">SYNTHETIC DATA · СИНТЕТИЧЕСКИЕ ДАННЫЕ</span>
      <h1>Граф портфеля компаний</h1>
      <p>Срез {escape(str(payload.get("snapshot_date", "—")))} · версия {escape(str(payload.get("snapshot_version", "—")))}</p>
      <p>Выборка: {escape(_graph_filters(payload))}</p></header>
      <div class="summary-chart">{chart}</div>
      {''.join(sections)}
    </body></html>"""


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
        from pptx.enum.text import MSO_ANCHOR
        from pptx.util import Inches, Pt
    except Exception as exc:
        raise ReportRenderError("PPTX renderer is unavailable in this runtime") from exc

    presentation = Presentation()
    presentation.slide_width = Inches(13.333)
    presentation.slide_height = Inches(7.5)
    values = payload.get("field_values", {})
    selected_fields = payload.get("selected_fields", [])
    field_labels = payload.get("field_labels", {})
    snapshot = payload.get("snapshot", {})
    cover = presentation.slides.add_slide(presentation.slide_layouts[6])
    _pptx_slide_background(cover, RGBColor)
    _add_ppt_text(cover, "СИНТЕТИЧЕСКИЙ АНАЛИЗ · ПРОДУКТЫ", 0.62, 0.3, 7.0, Inches, Pt, size=9, bold=True, color=RGBColor(45, 104, 158))
    _add_ppt_text(cover, str(payload.get("title", "Отчёт по продуктам портфеля")), 0.62, 0.7, 11.9, Inches, Pt, size=24, bold=True, color=RGBColor(23, 43, 77))
    _add_ppt_text(cover, "SYNTHETIC DATA", 10.85, 0.32, 1.85, Inches, Pt, size=9, bold=True, color=RGBColor(44, 104, 158))
    y = 1.35
    if "snapshot" in selected_fields:
        _add_ppt_text(cover, f"Срез на {snapshot.get('snapshot_date', '—')} · версия {snapshot.get('version', '—')}", 0.62, y, 8.0, Inches, Pt, size=11, color=RGBColor(100, 119, 142))
        y += 0.38
    if "applied_filters" in selected_fields:
        _add_ppt_text(cover, "Фильтры", 0.62, y, 1.0, Inches, Pt, size=10, bold=True, color=RGBColor(92, 111, 133))
        for line in payload.get("display_filters", ["Все компании выбранного среза"]):
            _add_ppt_text(cover, str(line)[:160], 1.65, y, 10.9, Inches, Pt, size=10, color=RGBColor(64, 83, 106))
            y += 0.3
    _add_ppt_text(cover, "В отчёте", 0.62, y + 0.15, 1.2, Inches, Pt, size=10, bold=True, color=RGBColor(92, 111, 133))
    selected_names = " · ".join(str(field_labels.get(field, field)) for field in selected_fields)
    _add_ppt_text(cover, selected_names[:500], 1.65, y + 0.15, 10.9, Inches, Pt, size=10, color=RGBColor(64, 83, 106))

    def add_table_pages(title: str, headers: list[str], rows: list[list[Any]], *, page_size: int = 13, page_label: str = "", column_widths: list[float] | None = None, body_row_height: float = 0.38) -> None:
        chunks = [rows[index:index + page_size] for index in range(0, len(rows), page_size)] or [[]]
        for page_index, chunk in enumerate(chunks, start=1):
            slide = presentation.slides.add_slide(presentation.slide_layouts[6])
            _pptx_slide_background(slide, RGBColor)
            _add_ppt_text(slide, title, 0.62, 0.3, 11.8, Inches, Pt, size=20, bold=True, color=RGBColor(23, 43, 77))
            subline = page_label
            if len(chunks) > 1:
                subline = f"{subline} · часть {page_index} из {len(chunks)}" if subline else f"Часть {page_index} из {len(chunks)}"
            if subline:
                _add_ppt_text(slide, subline, 0.62, 0.72, 11.8, Inches, Pt, size=9, color=RGBColor(101, 121, 144))
            if not headers:
                headers = ["Значение"]
            row_count = max(1, len(chunk))
            table_shape = slide.shapes.add_table(row_count + 1, len(headers), Inches(0.62), Inches(1.15), Inches(12.1), Inches(5.8))
            table = table_shape.table
            table.autofit = False
            for column_index in range(len(headers)):
                width = column_widths[column_index] if column_widths and column_index < len(column_widths) else 12.1 / len(headers)
                table.columns[column_index].width = Inches(width)
                header_cell = table.cell(0, column_index)
                header_cell.text = str(headers[column_index])
                header_cell.fill.solid()
                header_cell.fill.fore_color.rgb = RGBColor(42, 106, 159)
                header_cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                header_cell.margin_left = Inches(0.04)
                header_cell.margin_right = Inches(0.04)
                for paragraph in header_cell.text_frame.paragraphs:
                    paragraph.font.size = Pt(7)
                    paragraph.font.bold = True
                    paragraph.font.color.rgb = RGBColor(255, 255, 255)
            if not chunk:
                chunk = [["Нет данных в выбранной выборке", *[""] * (len(headers) - 1)]]
            for row_index, row in enumerate(chunk, start=1):
                for column_index, value in enumerate(row[:len(headers)]):
                    cell = table.cell(row_index, column_index)
                    cell.text = _format_value(value)
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = RGBColor(249, 251, 253) if row_index % 2 == 0 else RGBColor(255, 255, 255)
                    cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                    cell.text_frame.word_wrap = True
                    cell.margin_left = Inches(0.04)
                    cell.margin_right = Inches(0.04)
                    for paragraph in cell.text_frame.paragraphs:
                        paragraph.font.size = Pt(7)
                        paragraph.font.color.rgb = RGBColor(39, 59, 83)
            table.rows[0].height = Inches(0.42)
            for row_index in range(1, len(chunk) + 1):
                table.rows[row_index].height = Inches(body_row_height)

    status_labels = {"present": "Есть", "absent": "Не подключён", "disconnected": "Отключён", "unknown": "Статус не указан", "not_observed": "Нет записи"}
    company_field_labels = {
        "source_client_id": "ID компании", "client_name": "Название компании", "inn": "ИНН", "region": "Региональный центр",
        "segment": "Сегмент", "city": "Город", "activity_type": "Вид деятельности", "employee_count": "Численность", "is_active": "Активность клиента",
    }
    choice_labels = {"accepted": "Принято к рассмотрению", "postponed": "Отложено", "irrelevant": "Не актуально"}
    for field in selected_fields:
        if field in {"snapshot", "applied_filters"}:
            continue
        if field == "product_summary":
            rows = [[item.get("product"), _product_kind_label(item.get("kind")), item.get("total"), item.get("present"), item.get("absent"), item.get("disconnected"), item.get("unknown"), item.get("not_observed"), "—" if item.get("share") is None else f"{item['share'] * 100:.1f}%"] for item in values.get(field, [])]
            add_table_pages("Сводка по продуктам", ["Продукт", "Тип", "Компаний", "Есть", "Не подключён", "Отключён", "Статус не указан", "Нет записи", "Доля"], rows, page_size=13)
        elif field == "product_states":
            product_names = {item["code"]: item["name"] for item in payload.get("product_columns", [])}
            companies: dict[str, dict[str, Any]] = {}
            for item in values.get(field, []):
                product_names.setdefault(item["product_code"], item.get("product", item["product_code"]))
                company = companies.setdefault(item["source_client_id"], {"name": item.get("company", ""), "states": {}})
                company["states"][item["product_code"]] = status_labels.get(item.get("state"), item.get("state"))
            codes = list(product_names)
            company_items = sorted(companies.items())
            for product_start in range(0, len(codes), 8):
                product_codes = codes[product_start:product_start + 8]
                client_offsets = range(0, len(company_items), 12) if company_items else [0]
                for client_start in client_offsets:
                    client_items = company_items[client_start:client_start + 12]
                    rows = [[source_id, company["name"], *[company["states"].get(code, "Нет записи") for code in product_codes]] for source_id, company in client_items]
                    add_table_pages("Матрица продуктов · компания × продукт", ["ID", "Компания", *[product_names[code] for code in product_codes]], rows, page_size=12, page_label=f"Продукты {product_start + 1}–{product_start + len(product_codes)} из {len(codes)} · компании {client_start + 1}–{min(client_start + 12, len(company_items))} из {len(company_items)}")
            if not codes:
                add_table_pages("Матрица продуктов · компания × продукт", ["Состояния"], [], page_size=12)
        elif field == "product_intersections":
            rows = [[item.get("first_product"), item.get("second_product"), item.get("both_present", 0), item.get("first_present_second_absent", 0), item.get("first_present_second_disconnected", 0), item.get("second_present_first_absent", 0), item.get("second_present_first_disconnected", 0), item.get("explicit_gap_count", 0), item.get("first_present_second_unknown", 0), item.get("first_present_second_not_observed", 0), item.get("second_present_first_unknown", 0), item.get("second_present_first_not_observed", 0)] for item in values.get(field, [])]
            add_table_pages("Пересечения продуктов", ["Продукт A", "Продукт B", "Оба есть", "A есть · B не подключён", "A есть · B отключён", "B есть · A не подключён", "B есть · A отключён", "Явные разрывы", "A есть · B статус не указан", "A есть · B нет записи", "B есть · A статус не указан", "B есть · A нет записи"], rows, page_size=13, page_label="«Нет записи» и «Статус не указан» не считаются отсутствием продукта")
        elif field == "product_recommendations":
            rows = [[item.get("company"), item.get("product_name"), status_labels.get(item.get("current_state")), ", ".join(item.get("shared_products", [])), f"{item.get('support_count', 0)} из {item.get('peer_count', 0)}", item.get("qualification_question")] for item in values.get(field, [])]
            add_table_pages("Продукты для обсуждения", ["Компания", "Продукт", "Текущий статус", "Общие продукты", "Похожие компании", "Вопрос для проверки"], rows, page_size=8, page_label="Гипотезы для разговора; потребность клиента не подтверждена")
        elif field == "company_profile":
            fields = payload.get("company_fields", [])
            rows = [[item.get(field) for field in fields] for item in values.get(field, [])]
            add_table_pages("Поля компаний", [company_field_labels.get(field, field) for field in fields], rows, page_size=13)
        elif field == "manager_notes":
            rows = [[f"{item.get('client_name', '')} · {item.get('source_client_id', '')}", choice_labels.get(item.get("choice"), item.get("choice")), item.get("reason"), item.get("created_at"), _role_label(item.get("demo_role"))] for item in values.get(field, [])]
            add_table_pages("Заметки менеджера", ["Компания", "Решение", "Заметка менеджера", "Сохранено", "Роль"], rows, page_size=5, column_widths=[2.5, 1.6, 4.3, 2.4, 1.3], body_row_height=1.0)
        elif field == "company_briefs":
            for item in values.get(field, []):
                rows = [
                    ["ID", item.get("source_client_id")], ["Регион", item.get("region")],
                    ["Сегмент", item.get("segment")], ["Деятельность", item.get("activity_type")],
                    ["Численность", item.get("employee_count")],
                    ["Продукты", "; ".join(f"{part.get('name')}: {status_labels.get(part.get('state'), 'Нет записи')}" for part in item.get("products", []))],
                    ["Для обсуждения", "; ".join(part.get("product_name", "") for part in item.get("recommendations", []))],
                    ["Заметки", "; ".join(note.get("reason", "") for note in item.get("notes", []))],
                    ["Факты и источники", (
                        "; ".join(f"{_fact_label(fact.get('kind'))}: {', '.join(str(value) for value in fact.get('values', []))}" for fact in item.get("facts", []))
                        + " · " + "; ".join(str(source.get("source_name", "")) for source in item.get("sources", []))
                    )[:600]],
                    ["Анализ ИИ", _agent_brief_text(item.get("agent_analysis") or None)[:900]],
                ]
                add_table_pages(str(item.get("company", "Компания")), ["Поле", "Значение"], rows, page_size=10, column_widths=[2.2, 9.9], body_row_height=0.5)
        elif field == "distribution":
            rows = [[item.get("group"), item.get("total"), item.get("present"), item.get("absent"), item.get("disconnected"), item.get("unknown"), item.get("known_count"), "—" if item.get("observed_share") is None else f"{item['observed_share'] * 100:.1f}%"] for item in values.get(field, [])]
            add_table_pages("Распределение по группам", ["Группа", "Всего", "Есть", "Не подключён", "Отключён", "Статус не указан", "Известное", "Доля"], rows, page_size=13)
        elif field in values:
            add_table_pages(field_labels.get(field, field), ["Показатель", "Значение"], [[field_labels.get(field, field), _format_value(values[field])]], page_size=13)

    output = BytesIO()
    presentation.save(output)
    return output.getvalue()


def _pptx_slide_background(slide: Any, rgb_color: Any) -> None:
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = rgb_color(255, 255, 255)


def _render_report_xlsx(payload: dict[str, Any]) -> bytes:
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
        from openpyxl.worksheet.table import Table, TableStyleInfo
    except Exception as exc:
        raise ReportRenderError("XLSX renderer is unavailable in this runtime") from exc

    values = payload.get("field_values", {})
    selected_fields = set(payload.get("selected_fields", []))
    workbook = Workbook()
    summary = workbook.active
    summary.title = "Сводка"
    summary.sheet_view.showGridLines = False
    summary.merge_cells("A1:D1")
    summary["A1"] = payload.get("title", "Отчёт по продуктам портфеля")
    summary["A1"].font = Font(name="Aptos Display", size=18, bold=True, color="FFFFFF")
    summary["A1"].fill = PatternFill("solid", fgColor="173C64")
    summary["A1"].alignment = Alignment(vertical="center")
    summary.row_dimensions[1].height = 34
    summary.merge_cells("A2:D2")
    summary["A2"] = "SYNTHETIC DATA · Синтетические данные"
    summary["A2"].font = Font(name="Aptos", size=10, bold=True, color="1F639F")
    selected_labels = payload.get("field_labels", {})
    summary["A4"] = "Состав выгрузки"
    summary["A4"].font = Font(name="Aptos", bold=True, color="1F4F7F")
    for row_index, field in enumerate(payload.get("selected_fields", []), start=5):
        summary.cell(row_index, 1, selected_labels.get(field, field))
        summary.cell(row_index, 1).font = Font(name="Aptos", size=10, color="435872")

    row_index = 5 + len(payload.get("selected_fields", []))
    snapshot = payload.get("snapshot", {})
    if "snapshot" in selected_fields:
        row_index += 1
        summary.cell(row_index, 1, "Срез")
        summary.cell(row_index, 2, f"{snapshot.get('snapshot_date', '—')} · версия {snapshot.get('version', '—')}")
    if "applied_filters" in selected_fields:
        row_index += 1
        summary.cell(row_index, 1, "Фильтры")
        summary.cell(row_index, 1).font = Font(name="Aptos", bold=True, color="1F4F7F")
        for line in payload.get("display_filters", ["Все компании выбранного среза"]):
            row_index += 1
            summary.merge_cells(start_row=row_index, start_column=1, end_row=row_index, end_column=4)
            summary.cell(row_index, 1, _safe_excel_value(line))
            summary.cell(row_index, 1).font = Font(name="Aptos", size=10, color="435872")
            summary.cell(row_index, 1).alignment = Alignment(wrap_text=True, vertical="top")
    for row in summary.iter_rows(min_row=4, max_row=max(4, row_index), min_col=1, max_col=4):
        for cell in row:
            cell.border = Border(bottom=Side(style="hair", color="DCE5EE"))
    summary.column_dimensions["A"].width = 34
    summary.column_dimensions["B"].width = 28
    summary.column_dimensions["C"].width = 18
    summary.column_dimensions["D"].width = 18
    summary.freeze_panes = "A5"

    def add_table_sheet(name: str, table_name: str, headers: list[str], rows: list[list[Any]], widths: list[int]) -> None:
        sheet = workbook.create_sheet(name)
        sheet.sheet_view.showGridLines = False
        sheet.append(headers)
        for cell in sheet[1]:
            cell.font = Font(name="Aptos", size=10, bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="2A6A9F")
            cell.alignment = Alignment(wrap_text=True, vertical="center")
        sheet.row_dimensions[1].height = 34
        export_rows = rows or [["Нет данных в текущей выборке", *[""] * (len(headers) - 1)]]
        for row in export_rows:
            sheet.append([_safe_excel_value(value) for value in row])
        for column, width in enumerate(widths, start=1):
            sheet.column_dimensions[sheet.cell(1, column).column_letter].width = width
        if sheet.max_row > 1:
            reference = f"A1:{sheet.cell(sheet.max_row, sheet.max_column).column_letter}{sheet.max_row}"
            table = Table(displayName=table_name, ref=reference)
            table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True, showColumnStripes=False)
            sheet.add_table(table)
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = f"A1:{sheet.cell(sheet.max_row, sheet.max_column).column_letter}{sheet.max_row}"

    product_summary = values.get("product_summary", [])
    if "product_summary" in selected_fields:
        headers = ["Продукт", "Код", "Тип", "Категория", "Всего компаний", "Есть", "Не подключён", "Отключён", "Статус не указан", "Нет записи", "Известное состояние", "Доля среди известных"]
        rows = [[
            item.get("product"), item.get("code"), _product_kind_label(item.get("kind")), item.get("category"), item.get("total"),
            item.get("present"), item.get("absent"), item.get("disconnected"), item.get("unknown"),
            item.get("not_observed"), item.get("known_count"), item.get("share"),
        ] for item in product_summary]
        add_table_sheet("По продуктам", "ProductSummary", headers, rows, [34, 25, 16, 24, 17, 11, 18, 13, 14, 13, 22, 23])
        for row in workbook["По продуктам"].iter_rows(min_row=2, min_col=12, max_col=12):
            row[0].number_format = "0.0%"

    if "product_states" in selected_fields:
        product_names: dict[str, str] = {}
        companies: dict[str, dict[str, Any]] = {}
        for item in values.get("product_states", []):
            code = item["product_code"]
            product_names.setdefault(code, item.get("product", code))
            company = companies.setdefault(item["source_client_id"], {
                "name": item.get("company", ""), "region": item.get("region") or "Не указано", "states": {},
            })
            company["states"][code] = item.get("state", "not_observed")
        status_labels = {"present": "Есть", "absent": "Не подключён", "disconnected": "Отключён", "unknown": "Статус не указан", "not_observed": "Нет записи"}
        codes = list(product_names)
        rows = [[source_id, company["name"], company["region"], *[
            status_labels.get(company["states"].get(code, "not_observed"), "Нет записи") for code in codes
        ]] for source_id, company in sorted(companies.items())]
        add_table_sheet("Матрица продуктов", "ProductStateMatrix", ["ID компании", "Компания", "Регион", *[product_names[code] for code in codes]], rows, [18, 38, 24, *[22] * len(codes)])
        if not rows:
            workbook["Матрица продуктов"]["A2"] = "Нет компаний в выбранной выборке"

    if "product_intersections" in selected_fields:
        intersection_rows = values.get("product_intersections", [])
        headers = ["Продукт A", "Код A", "Продукт B", "Код B", "Оба есть", "A есть · B не подключён", "A есть · B отключён", "A есть · B статус не указан", "A есть · B нет записи", "B есть · A не подключён", "B есть · A отключён", "B есть · A статус не указан", "B есть · A нет записи", "Явный разрыв"]
        keys = ["both_present", "first_present_second_absent", "first_present_second_disconnected", "first_present_second_unknown", "first_present_second_not_observed", "second_present_first_absent", "second_present_first_disconnected", "second_present_first_unknown", "second_present_first_not_observed"]
        rows = [[item.get("first_product"), item.get("first_code"), item.get("second_product"), item.get("second_code"), *[item.get(key, 0) for key in keys], item.get("explicit_gap_count", 0)] for item in intersection_rows]
        add_table_sheet("Пересечения", "ProductIntersections", headers, rows, [32, 24, 32, 24, *[18] * 10])
        sheet = workbook["Пересечения"]
        footnote_row = sheet.max_row + 1
        sheet.merge_cells(start_row=footnote_row, start_column=1, end_row=footnote_row, end_column=len(headers))
        sheet.cell(footnote_row, 1, "Явные разрывы считаются только по состояниям «не подключён» и «отключён». Запись без статуса и отсутствие записи вынесены отдельно.")
        sheet.cell(footnote_row, 1).font = Font(name="Aptos", size=9, italic=True, color="667B92")
        sheet.cell(footnote_row, 1).alignment = Alignment(wrap_text=True)
        sheet.row_dimensions[footnote_row].height = 30
        sheet.freeze_panes = "A2"

    if "product_recommendations" in selected_fields:
        rows = [[item.get("source_client_id"), item.get("company"), item.get("segment"), item.get("activity_type"), item.get("product_name"), item.get("current_state"), ", ".join(item.get("shared_products", [])), item.get("support_count"), item.get("peer_count"), ", ".join(item.get("peer_ids", [])), item.get("reason"), item.get("qualification_question"), item.get("next_step")] for item in values.get("product_recommendations", [])]
        add_table_sheet("Предложения клиентам", "ClientProductOpportunities", ["ID компании", "Компания", "Сегмент", "Вид деятельности", "Продукт для обсуждения", "Текущий статус", "Общие продукты", "Поддерживающих компаний", "Сопоставимых компаний", "Примеры компаний", "Основание", "Вопрос для проверки", "Следующий шаг"], rows, [18, 35, 20, 25, 30, 20, 40, 22, 22, 32, 75, 65, 65])
        sheet = workbook["Предложения клиентам"]
        for row in sheet.iter_rows(min_row=2, min_col=6, max_col=6):
            row[0].value = {"absent": "Не подключён", "disconnected": "Отключён"}.get(row[0].value, row[0].value)
        sheet.freeze_panes = "C2"

    if "company_profile" in selected_fields:
        labels = {
            "source_client_id": "ID компании", "client_name": "Название компании", "inn": "ИНН", "region": "Региональный центр",
            "segment": "Сегмент", "city": "Город", "activity_type": "Вид деятельности", "employee_count": "Численность", "is_active": "Активность клиента",
        }
        fields = payload.get("company_fields", [])
        profile_rows = values.get("company_profile", [])
        rows = [[item.get(field) for field in fields] for item in profile_rows]
        widths = [30 if field in {"client_name", "activity_type"} else 20 for field in fields]
        add_table_sheet("Поля компаний", "CompanyProfile", [labels.get(field, field) for field in fields], rows, widths or [24])

    if "manager_notes" in selected_fields:
        choice_labels = {"accepted": "Принято к рассмотрению", "postponed": "Отложено", "irrelevant": "Не актуально"}
        notes = values.get("manager_notes", [])
        rows = [[
            item.get("client_name"), item.get("source_client_id"), choice_labels.get(item.get("choice"), item.get("choice")),
            item.get("reason"), _role_label(item.get("demo_role")), item.get("created_at"),
        ] for item in notes]
        add_table_sheet("Заметки менеджера", "ManagerNotes", ["Компания", "ID", "Решение", "Заметка менеджера", "Роль", "Сохранено"], rows, [34, 18, 28, 70, 18, 26])
        if not rows:
            workbook["Заметки менеджера"]["A2"] = "Для компаний этой выборки заметок нет"

    if "company_briefs" in selected_fields:
        rows = [[item.get("source_client_id"), item.get("company"), item.get("region"), item.get("segment"), item.get("activity_type"), item.get("employee_count"),
                 "; ".join(f"{part.get('name')}: {part.get('state')}" for part in item.get("products", [])),
                 "; ".join(f"{part.get('product_name')}: {part.get('reason')}" for part in item.get("recommendations", [])),
                 "; ".join(note.get("reason", "") for note in item.get("notes", [])),
                 "; ".join(f"{_fact_label(fact.get('kind'))}: {', '.join(str(value) for value in fact.get('values', []))}" for fact in item.get("facts", [])),
                 "; ".join(f"{source.get('source_name')}: {source.get('locator')}" for source in item.get("sources", [])),
                 _agent_brief_text(item.get("agent_analysis") or None)]
                for item in values.get("company_briefs", [])]
        add_table_sheet("Досье компаний", "CompanyBriefs", ["ID", "Компания", "Регион", "Сегмент", "Деятельность", "Сотрудники", "Продукты", "Для обсуждения", "Заметки", "Подтверждённые факты", "Источники", "Анализ ИИ"], rows, [18, 35, 25, 20, 32, 16, 75, 100, 65, 75, 75, 110])

    if "distribution" in selected_fields:
        rows = [[row.get("group"), row.get("total"), row.get("present"), row.get("absent"), row.get("disconnected"), row.get("unknown"), row.get("known_count"), row.get("observed_share")] for row in values.get("distribution", [])]
        add_table_sheet("По группам", "CoverageByGroup", ["Группа", "Всего", "Есть", "Не подключён", "Отключён", "Статус не указан", "Известное состояние", "Доля среди известных"], rows, [28, 12, 12, 18, 14, 14, 22, 23])

    specialized = {"snapshot", "applied_filters", "product_summary", "product_states", "product_intersections", "product_recommendations", "company_profile", "company_briefs", "manager_notes", "distribution"}
    extra_fields = [field for field in payload.get("selected_fields", []) if field not in specialized]
    if extra_fields:
        rows = [[selected_labels.get(field, field), _safe_excel_value(values.get(field))] for field in extra_fields]
        add_table_sheet("Дополнительные данные", "AdditionalReportData", ["Показатель", "Значение"], rows, [36, 90])

    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def _safe_excel_value(value: Any) -> Any:
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True)
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def _product_kind_label(value: str | None) -> str:
    return {"bank": "Банковский", "nbs": "Небанковский"}.get(value or "", "Не указан")


def _role_label(value: str | None) -> str:
    return {"analysis": "Пользователь анализа", "administrator": "Администратор"}.get(value or "", "Не указана")


def _graph_png(payload: dict[str, Any]) -> bytes:
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception as exc:
        raise ReportRenderError("PNG renderer is unavailable in this runtime") from exc
    nodes = payload.get("nodes", [])
    client_nodes = [node for node in nodes if node.get("type") == "client"]
    if client_nodes and len(client_nodes) <= 160:
        width = 1500
        positions, height = _node_layout(nodes, width)
        height = max(540, height)
        image = Image.new("RGB", (width, height), "#f6f9fb")
        draw = ImageDraw.Draw(image)
        font_title = _graph_font(ImageFont, 25, bold=True)
        font_meta = _graph_font(ImageFont, 12)
        font_label = _graph_font(ImageFont, 11)
        font_small = _graph_font(ImageFont, 10)
        draw.rounded_rectangle((20, 16, 1480, 120), radius=14, fill="#123b5e")
        draw.text((42, 34), "Граф портфеля компаний", fill="#ffffff", font=font_title)
        draw.text((42, 67), "SYNTHETIC DATA · СИНТЕТИЧЕСКИЕ ДАННЫЕ", fill="#a7d6c6", font=font_small)
        draw.text((42, 91), f"Срез {payload.get('snapshot_date', '—')} · версия {payload.get('snapshot_version', '—')} · {_graph_filters(payload)[:100]}",
                  fill="#d7e5ef", font=font_meta)
        legend = [
            ("present", "Подключён", "#16866c"), ("absent", "Не подключён", "#d08a35"),
            ("disconnected", "Отключён", "#b84d56"), ("unknown", "Статус не указан", "#8064a2"),
            ("not_observed", "Нет записи", "#9aa8b8"),
        ]
        legend_x = 42
        for state, label, color in legend:
            draw.ellipse((legend_x, 136, legend_x + 12, 148), fill=color)
            draw.text((legend_x + 19, 134), label, fill="#526a80", font=font_small)
            legend_x += 172 if state in {"present", "absent", "disconnected"} else 190
        draw.text((42, 160), "Кружок — компания · овал — группа · карточка — продукт · контур оранжевый — выбранная компания",
                  fill="#718398", font=font_small)
        for edge in payload.get("edges", []):
            if edge["source"] in positions and edge["target"] in positions:
                color = "#16866c" if edge.get("type") == "uses_product" else "#929b70" if edge.get("type") == "has_context_product" else "#a9b8c5"
                draw.line((*positions[edge["source"]], *positions[edge["target"]]), fill=color, width=2)
        for node in nodes:
            x, y = positions[node["id"]]
            kind = node.get("type")
            if kind == "group":
                draw.ellipse((x - 67, y - 36, x + 67, y + 36), fill="#eaf2f8", outline="#83a5bf", width=2)
                group_label = str(node.get("label", "Группа"))[:18] if "group" in payload.get("selected_fields", []) else "Группа"
                draw.text((x, y - 12), group_label, fill="#173c58", font=font_label, anchor="mm")
                metrics = node.get("metrics", {})
                draw.text((x, y + 12), f"{metrics.get('present', 0)} / {metrics.get('known_count', 0)} известных",
                          fill="#526a80", font=font_small, anchor="mm")
            elif kind == "client":
                status = node.get("dms_state", "unknown")
                fill = {
                    "present": "#d7f0e5", "absent": "#e8edf4", "disconnected": "#fff0d8",
                    "unknown": "#f0e9fa", "not_observed": "#e8edf1",
                }.get(status, "#eef1f4") if status in payload.get("selected_fields", []) else "#eef1f4"
                highlighted = node.get("source_client_id") == payload.get("highlighted_client_id")
                draw.ellipse((x - 12, y - 12, x + 12, y + 12), fill=fill, outline="#e07835" if highlighted else "#70869a", width=4 if highlighted else 2)
                if "client_name" in payload.get("selected_fields", []):
                    draw.text((x + 18, y - 7), str(node.get("label", "Клиент"))[:24], fill="#2a455c", font=font_small)
            else:
                rect_width = 142 if kind == "product" else 174
                draw.rounded_rectangle((x - rect_width // 2, y - 22, x + rect_width // 2, y + 22), radius=10,
                                       fill="#d9eee8" if kind == "product" else "#eef1e6", outline="#83a5bf", width=2)
                draw.text((x, y), str(node.get("label", "Продукт"))[:24], fill="#173c58", font=font_label, anchor="mm")
        output = BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()
    aggregates = payload.get("aggregates", [])
    width, row_height = 1440, 88
    height = max(350, 190 + row_height * len(aggregates))
    image = Image.new("RGB", (width, height), "#f6f9fb")
    draw = ImageDraw.Draw(image)
    font_title = _graph_font(ImageFont, 25, bold=True)
    font_meta = _graph_font(ImageFont, 12)
    font_label = _graph_font(ImageFont, 15, bold=True)
    font_small = _graph_font(ImageFont, 11)
    draw.rounded_rectangle((24, 22, 1416, 114), radius=16, fill="#123b5e")
    draw.text((48, 36), "Покрытие по группам", fill="#ffffff", font=font_title)
    draw.text((48, 70), f"Срез {payload.get('snapshot_date', '—')} · версия {payload.get('snapshot_version', '—')} · {sum(int(row.get('total') or 0) for row in aggregates)} компаний",
              fill="#d7e5ef", font=font_meta)
    draw.text((1030, 42), "SYNTHETIC DATA", fill="#a7d6c6", font=_graph_font(ImageFont, 11, bold=True))
    draw.text((1030, 72), _graph_filters(payload)[:52], fill="#d7e5ef", font=font_small)
    if client_nodes:
        draw.text((48, 98), "Для большого графа показана группировка; подробные компании — в SVG, PDF и PPTX.",
                  fill="#a7d6c6", font=font_small)
    state_order = [
        ("present", "Подключён", "#16866c"), ("absent", "Не подключён", "#d08a35"),
        ("disconnected", "Отключён", "#b84d56"), ("unknown", "Статус не указан", "#8064a2"),
        ("not_observed", "Нет записи", "#9aa8b8"),
    ]
    legend_x = 44
    for state, label, color in state_order:
        draw.rounded_rectangle((legend_x, 132, legend_x + 13, 145), radius=3, fill=color)
        draw.text((legend_x + 20, 131), label, fill="#526a80", font=font_small)
        legend_x += 172 if state in {"present", "absent", "disconnected"} else 190
    for index, row in enumerate(aggregates):
        y = 160 + index * row_height
        total = max(0, int(row.get("total") or 0))
        known = max(0, int(row.get("known_count") or 0))
        draw.rounded_rectangle((34, y, 1406, y + 70), radius=10, fill="#ffffff", outline="#e0e8ee", width=1)
        draw.text((52, y + 14), str(row.get("group", "Не указано"))[:34], fill="#173c58", font=font_label)
        draw.text((52, y + 42), f"{total} компаний · {known} с известным статусом", fill="#75879a", font=font_small)
        bar_x, bar_y, bar_width = 350, y + 23, 690
        draw.rounded_rectangle((bar_x, bar_y, bar_x + bar_width, bar_y + 23), radius=6, fill="#e9eef2")
        offset = 0.0
        for state, _, color in state_order:
            count = max(0, int(row.get(state) or 0))
            segment_width = bar_width * count / total if total else 0
            if segment_width > 0:
                draw.rectangle((int(bar_x + offset), bar_y, int(bar_x + offset + segment_width), bar_y + 23), fill=color)
                if segment_width > 30:
                    draw.text((bar_x + offset + segment_width / 2, bar_y + 11), str(count),
                              fill="#ffffff", font=font_small, anchor="mm")
                offset += segment_width
        share = row.get("observed_share")
        draw.text((1072, y + 16), "—" if share is None else f"{share * 100:.1f}%", fill="#176c60", font=_graph_font(ImageFont, 17, bold=True))
        draw.text((1180, y + 23), f"{int(row.get('present') or 0)} / {known}", fill="#75879a", font=font_small)
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def _graph_font(font_module: Any, size: int, *, bold: bool = False) -> Any:
    candidates = (
        ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"),
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf" if bold else "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Supplemental/Helvetica Neue.ttc",
    )
    for candidate in candidates:
        try:
            return font_module.truetype(candidate, size)
        except OSError:
            continue
    return font_module.load_default()


def _render_graph_summary_pptx(payload: dict[str, Any]) -> bytes:
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import MSO_ANCHOR
    from pptx.util import Inches, Pt

    presentation = Presentation()
    presentation.slide_width = Inches(13.333)
    presentation.slide_height = Inches(7.5)
    groups = payload.get("aggregates", [])
    clients = [node for node in payload.get("nodes", []) if node.get("type") == "client"]
    grouped: dict[str, list[dict[str, Any]]] = {}
    for client in clients:
        grouped.setdefault(str(client.get("group") or "Не указано"), []).append(client)

    cover = presentation.slides.add_slide(presentation.slide_layouts[6])
    cover.background.fill.solid()
    cover.background.fill.fore_color.rgb = RGBColor(18, 59, 94)
    _add_ppt_text(cover, "ПСБ · АНАЛИТИКА ПОРТФЕЛЯ", 0.72, 0.48, 7.0, Inches, Pt,
                  size=10, bold=True, color=RGBColor(167, 214, 198))
    _add_ppt_text(cover, "Граф портфеля компаний", 0.72, 1.2, 11.8, Inches, Pt,
                  size=30, bold=True, color=RGBColor(255, 255, 255))
    _add_ppt_text(cover, f"Срез {payload.get('snapshot_date', '—')} · версия {payload.get('snapshot_version', '—')}",
                  0.76, 2.45, 11.6, Inches, Pt, size=15, color=RGBColor(215, 229, 239))
    filters = _graph_filters(payload)
    _add_ppt_text(cover, f"Выборка: {filters[:230]}", 0.76, 3.08, 11.6, Inches, Pt,
                  size=11, color=RGBColor(193, 211, 224))
    _add_ppt_text(cover, f"{sum(int(row.get('total') or 0) for row in groups)} компаний · {len(groups)} групп",
                  0.76, 4.45, 8.0, Inches, Pt, size=17, bold=True, color=RGBColor(167, 214, 198))
    _add_ppt_text(cover, "SYNTHETIC DATA · СИНТЕТИЧЕСКИЕ ДАННЫЕ", 0.76, 6.72, 6.0, Inches, Pt,
                  size=9, bold=True, color=RGBColor(184, 203, 217))

    state_order = [
        ("present", "Подключён", RGBColor(22, 134, 108)),
        ("absent", "Не подключён", RGBColor(208, 138, 53)),
        ("disconnected", "Отключён", RGBColor(184, 77, 86)),
        ("unknown", "Статус не указан", RGBColor(128, 100, 162)),
        ("not_observed", "Нет записи", RGBColor(154, 168, 184)),
    ]
    overview_pages = [groups[index:index + 10] for index in range(0, len(groups), 10)] or [[]]
    for overview_index, overview_rows in enumerate(overview_pages, 1):
        overview = presentation.slides.add_slide(presentation.slide_layouts[6])
        overview.background.fill.solid()
        overview.background.fill.fore_color.rgb = RGBColor(247, 249, 251)
        title = "Состояния по группам"
        if len(overview_pages) > 1:
            title += f" · часть {overview_index} из {len(overview_pages)}"
        _add_ppt_text(overview, title, 0.62, 0.36, 12.0, Inches, Pt,
                      size=22, bold=True, color=RGBColor(23, 60, 88))
        legend_x = 0.68
        for _, label, color in state_order:
            marker = overview.shapes.add_shape(MSO_SHAPE.OVAL, Inches(legend_x), Inches(1.05), Inches(0.13), Inches(0.13))
            marker.fill.solid()
            marker.fill.fore_color.rgb = color
            marker.line.fill.background()
            _add_ppt_text(overview, label, legend_x + 0.2, 1.0, 1.5, Inches, Pt, size=8, color=RGBColor(82, 106, 128))
            legend_x += 2.42 if label in {"Подключён", "Не подключён", "Отключён"} else 2.45
        for index, row in enumerate(overview_rows):
            y = 1.52 + index * 0.48
            total = max(0, int(row.get("total") or 0))
            known = max(0, int(row.get("known_count") or 0))
            _add_ppt_text(overview, row.get("group", "Не указано"), 0.68, y - 0.02, 2.65, Inches, Pt,
                          size=9, bold=True, color=RGBColor(38, 70, 95))
            _add_ppt_text(overview, f"{int(row.get('present') or 0)} / {known} · всего {total}",
                          10.75, y - 0.02, 2.0, Inches, Pt, size=8, color=RGBColor(82, 106, 128))
            bar_x, bar_width = 3.35, 7.15
            bg = overview.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(bar_x), Inches(y + 0.05), Inches(bar_width), Inches(0.18))
            bg.fill.solid()
            bg.fill.fore_color.rgb = RGBColor(233, 238, 242)
            bg.line.fill.background()
            offset = 0.0
            for state, _, color in state_order:
                count = max(0, int(row.get(state) or 0))
                segment_width = bar_width * count / total if total else 0
                if segment_width > 0.015:
                    segment = overview.shapes.add_shape(
                        MSO_SHAPE.RECTANGLE, Inches(bar_x + offset), Inches(y + 0.05), Inches(segment_width), Inches(0.18),
                    )
                    segment.fill.solid()
                    segment.fill.fore_color.rgb = color
                    segment.line.fill.background()
                    offset += segment_width
        _add_ppt_text(overview, "Доля подключения рассчитывается только по известным состояниям.",
                      0.68, 6.68, 11.8, Inches, Pt, size=8, color=RGBColor(113, 131, 152))

    status_labels = {
        "present": "Подключён",
        "absent": "Не подключён",
        "disconnected": "Отключён",
        "unknown": "Статус не указан",
        "not_observed": "Нет записи",
    }
    for group, members in sorted(grouped.items()):
        page_size = 12
        chunks = [members[index:index + page_size] for index in range(0, len(members), page_size)] or [[]]
        for page_index, chunk in enumerate(chunks, 1):
            slide = presentation.slides.add_slide(presentation.slide_layouts[6])
            slide.background.fill.solid()
            slide.background.fill.fore_color.rgb = RGBColor(247, 249, 251)
            _add_ppt_text(slide, group, 0.62, 0.36, 12.0, Inches, Pt, size=22, bold=True, color=RGBColor(23, 60, 88))
            _add_ppt_text(slide, f"Компании · часть {page_index} из {len(chunks)} · всего в группе {len(members)}",
                          0.64, 0.84, 11.8, Inches, Pt, size=9, color=RGBColor(105, 125, 145))
            table = slide.shapes.add_table(
                len(chunk) + 1, 2, Inches(0.65), Inches(1.28), Inches(12.0), Inches(5.65),
            ).table
            table.columns[0].width = Inches(8.7)
            table.columns[1].width = Inches(3.3)
            for col, header in enumerate(("Компания", "Состояние ДМС")):
                cell = table.cell(0, col)
                cell.text = header
                cell.fill.solid()
                cell.fill.fore_color.rgb = RGBColor(23, 63, 96)
                cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                for paragraph in cell.text_frame.paragraphs:
                    paragraph.font.name = "Aptos"
                    paragraph.font.size = Pt(9)
                    paragraph.font.bold = True
                    paragraph.font.color.rgb = RGBColor(255, 255, 255)
            table.rows[0].height = Inches(0.42)
            for row_index, client in enumerate(chunk, 1):
                client_name = client.get("label") if "client_name" in payload.get("selected_fields", []) else "Компания"
                state = status_labels.get(str(client.get("dms_state")), "Статус не указан")
                for col, value in enumerate((client_name, state)):
                    cell = table.cell(row_index, col)
                    cell.text = str(value)
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = RGBColor(255, 255, 255) if row_index % 2 else RGBColor(239, 244, 247)
                    cell.vertical_anchor = MSO_ANCHOR.MIDDLE
                    for paragraph in cell.text_frame.paragraphs:
                        paragraph.font.name = "Aptos"
                        paragraph.font.size = Pt(9)
                        paragraph.font.color.rgb = RGBColor(38, 63, 85)
                table.rows[row_index].height = Inches(0.38)
    output = BytesIO()
    presentation.save(output)
    return output.getvalue()


def _render_graph_pptx(payload: dict[str, Any]) -> bytes:
    try:
        from pptx import Presentation
        from pptx.dml.color import RGBColor
        from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
        from pptx.util import Inches, Pt
    except Exception as exc:
        raise ReportRenderError("PPTX renderer is unavailable in this runtime") from exc
    client_nodes = [node for node in payload.get("nodes", []) if node.get("type") == "client"]
    if not client_nodes or len(client_nodes) > 16:
        return _render_graph_summary_pptx(payload)
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    _pptx_title(slide, "Граф продуктов компаний", Inches, Pt)
    _pptx_label(slide, Inches, Pt)
    _add_ppt_text(slide, f"Срез {payload.get('snapshot_date', '')} · версия {payload.get('snapshot_version', '')}",
                  0.6, 1.25, 10, Inches, Pt, size=12, color=RGBColor(82, 100, 123))
    _add_ppt_text(slide, f"Выборка: {_graph_filters(payload)[:180]}",
                  0.6, 1.62, 12.0, Inches, Pt, size=9, color=RGBColor(100, 119, 142))
    state_labels = [
        ("present", "Подключён", RGBColor(22, 134, 108)),
        ("absent", "Не подключён", RGBColor(208, 138, 53)),
        ("disconnected", "Отключён", RGBColor(184, 77, 86)),
        ("unknown", "Статус не указан", RGBColor(128, 100, 162)),
        ("not_observed", "Нет записи", RGBColor(154, 168, 184)),
    ]
    legend_x = 0.66
    for state, label, color in state_labels:
        if state not in payload.get("selected_fields", []):
            continue
        marker = slide.shapes.add_shape(
            MSO_SHAPE.OVAL, Inches(legend_x), Inches(2.03), Inches(0.12), Inches(0.12),
        )
        marker.fill.solid()
        marker.fill.fore_color.rgb = color
        marker.line.fill.background()
        _add_ppt_text(slide, label, legend_x + 0.18, 1.98, 1.55, Inches, Pt,
                      size=7, color=RGBColor(82, 106, 128))
        legend_x += 2.42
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
                state_colors = {
                    "present": RGBColor(215, 240, 229), "absent": RGBColor(232, 237, 244),
                    "disconnected": RGBColor(255, 240, 216), "unknown": RGBColor(240, 233, 250),
                    "not_observed": RGBColor(232, 237, 241),
                }
                shape.fill.fore_color.rgb = state_colors.get(node.get("dms_state"), RGBColor(232, 237, 244))
            else:
                shape.fill.fore_color.rgb = RGBColor(237, 244, 255) if kind == "group" else RGBColor(220, 236, 255) if kind == "product" else RGBColor(241, 243, 232) if kind == "bank_product" else RGBColor(237, 241, 245)
            shape.line.color.rgb = RGBColor(139, 169, 202)
            if kind != "client":
                if kind == "group":
                    metrics = node.get("metrics", {})
                    metric_values = [f"{field} {metrics.get(field)}" for field in payload.get("selected_fields", []) if field in {"present", "absent", "disconnected", "unknown", "not_observed", "total", "known_count"}]
                    if metric_values:
                        label = f"{label}\n{' '.join(metric_values)[:24]}"
                shape.text_frame.text = label
                shape.text_frame.paragraphs[0].font.size = Pt(8)
            elif node.get("dms_state") in payload.get("selected_fields", []):
                cues = {"present": "✓", "absent": "−", "disconnected": "↘", "unknown": "?", "not_observed": "∅"}
                shape.text_frame.text = cues[node["dms_state"]]
                shape.text_frame.paragraphs[0].font.size = Pt(7)
            if kind == "client" and "client_name" in payload.get("selected_fields", []):
                _add_ppt_text(slide, label, x + 0.14, y - 0.08, 1.4, Inches, Pt, size=7)
    else:
        aggregates = payload.get("aggregates", [])
        for index, row in enumerate(aggregates[:12]):
            y = 1.7 + index * 0.42
            _add_ppt_text(slide, str(row.get("group", "Все клиенты")), 0.65, y, 3.1, Inches, Pt, size=12)
            values = [row.get(field, 0) for field in ("present", "absent", "disconnected", "unknown")]
            _add_ppt_text(slide, f"Есть {values[0]} · Не подключён {values[1]} · Отключён {values[2]} · Статус не указан {values[3]}", 3.8, y, 8.2, Inches, Pt, size=11)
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
