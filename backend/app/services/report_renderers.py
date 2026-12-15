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
    if output_format == "pdf":
        return _render_pdf(_report_html(payload))
    if output_format == "pptx":
        return _render_report_pptx(payload)
    if output_format == "xlsx":
        return _render_report_xlsx(payload)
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
        '<text x="48" y="54" font-family="sans-serif" font-size="28" font-weight="700" fill="#172b4d">Портфель продуктов компаний</text>',
        '<text x="48" y="82" font-family="sans-serif" font-size="14" fill="#285b9b">SYNTHETIC DATA</text>',
        f'<text x="48" y="112" font-family="sans-serif" font-size="14" fill="#52647b">Срез {xml_escape(str(payload.get("snapshot_date", "")))} · версия {payload.get("snapshot_version", "")}</text>',
    ]
    x_positions = {"present": 360, "absent": 520, "disconnected": 680, "unknown": 840, "total": 1000}
    headers = {"group": "Группа", "present": "Есть", "absent": "Не подключён", "disconnected": "Отключён", "unknown": "Статус не указан", "total": "Всего", "known_count": "Известно", "observed_share": "Доля"}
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
        '<text x="32" y="42" font-family="sans-serif" font-size="24" font-weight="700" fill="#172b4d">Граф продуктов компаний</text>',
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
    labels = {"present": "Есть", "absent": "Не подключён", "disconnected": "Отключён", "unknown": "Статус не указан", "total": "Всего", "known_count": "Известно", "observed_share": "Доля"}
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
    if nodes:
        width = 1500
        positions, height = _node_layout(nodes, width)
        height = max(540, height)
        image = Image.new("RGB", (width, height), "white")
        draw = ImageDraw.Draw(image)
        font = ImageFont.load_default()
        draw.text((32, 30), "Граф продуктов компаний", fill="#172b4d", font=font)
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
    draw.text((42, 34), "Портфель продуктов компаний", fill="#172b4d", font=font)
    draw.text((42, 60), "SYNTHETIC DATA · СИНТЕТИЧЕСКИЕ ДАННЫЕ", fill="#285b9b", font=font)
    draw.text((42, 86), f"Срез {payload.get('snapshot_date', '')} · версия {payload.get('snapshot_version', '')}", fill="#52647b", font=font)
    fields = payload.get("selected_fields", [])
    labels = {"group": "Группа", "present": "Есть", "absent": "Не подключён", "disconnected": "Отключён", "unknown": "Статус не указан", "total": "Всего", "known_count": "Известно", "observed_share": "Доля"}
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
    _pptx_title(slide, "Граф продуктов компаний", Inches, Pt)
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
