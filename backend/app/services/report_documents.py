"""Purpose-built PDF, PowerPoint, and Excel documents for analytical reports."""

from __future__ import annotations

from html import escape
from io import BytesIO
import json
import re
from typing import Any


_STATUS_LABELS = {
    "present": "Подключён",
    "absent": "Не подключён",
    "disconnected": "Отключён",
    "unknown": "Статус не указан",
    "not_observed": "Нет записи",
}
_STATE_COLORS = {
    "present": "13866A",
    "absent": "D08A35",
    "disconnected": "B84D56",
    "unknown": "8064A2",
    "not_observed": "9AA8B8",
}
_SECTION_LABELS = {
    "snapshot": "Срез и версия",
    "applied_filters": "Фильтры и продукты",
    "dms_counts": "Распределение состояния ДМС",
    "dms_share": "Доля ДМС среди известных состояний",
    "distribution": "Распределение по продуктам и группам",
    "product_summary": "Сводка по выбранным продуктам",
    "product_states": "Матрица статусов",
    "product_intersections": "Пересечения продуктовых статусов",
    "product_recommendations": "Продукты для обсуждения",
    "recommendation_matrix": "Экспертная матрица значимости",
    "company_profile": "Поля компаний",
    "company_briefs": "Досье компаний",
    "manager_notes": "Заметки КМ из среза",
    "card_feedback": "Обратная связь по карточкам",
    "bundle_summary": "Совместное наличие ДМС + НС",
    "denominators": "Известные знаменатели",
    "unknown_counts": "Неизвестные состояния",
    "shares": "Доли совместного наличия",
    "low_n": "Порог малой выборки",
    "suppression": "Подавление агрегата",
}
_COMPANY_FIELD_LABELS = {
    "source_client_id": "ID компании",
    "client_name": "Компания",
    "inn": "ИНН",
    "region": "Регион",
    "segment": "Сегмент",
    "city": "Город",
    "activity_type": "Вид деятельности",
    "employee_count": "Численность",
    "is_active": "Активность",
}
_FEEDBACK_LABELS = {
    "accepted": "Принято к рассмотрению",
    "postponed": "Отложено",
    "irrelevant": "Не актуально",
}
_BUNDLE_KEY_LABELS = {
    "products": "Продукты",
    "joint_count": "Совместное наличие",
    "dms_known_count": "Известные статусы ДМС",
    "ns_known_count": "Известные статусы НС",
    "total_count": "Компаний в выборке",
    "dms": "Неизвестный статус ДМС",
    "ns": "Неизвестный статус НС",
    "among_known_dms": "Совместное наличие среди известных статусов ДМС",
    "among_known_ns": "Совместное наличие среди известных статусов НС",
    "is_suppressed": "Показ агрегата",
    "reason": "Причина подавления",
}


def render_report_document(payload: dict[str, Any], output_format: str) -> bytes:
    if output_format == "pdf":
        return _render_pdf(payload)
    if output_format == "pptx":
        return _render_pptx(payload)
    if output_format == "xlsx":
        return _render_xlsx(payload)
    raise ValueError("Unsupported report format")


def _values(payload: dict[str, Any]) -> dict[str, Any]:
    return payload.get("field_values") or {}


def _selected(payload: dict[str, Any]) -> list[str]:
    return payload.get("selected_fields") or []


def _text(value: Any, empty: str = "—") -> str:
    if value is None or value == "":
        return empty
    if isinstance(value, bool):
        return "Да" if value else "Нет"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def _status(value: Any) -> str:
    return _STATUS_LABELS.get(str(value), _text(value))


def _percent(value: Any) -> str:
    if not isinstance(value, (int, float)):
        return "—"
    return f"{value * 100:.1f}%"


def _product_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    return [item for item in _values(payload).get("product_summary", []) if isinstance(item, dict)]


def _recommendations(payload: dict[str, Any]) -> list[dict[str, Any]]:
    return [item for item in _values(payload).get("product_recommendations", []) if isinstance(item, dict)]


def _expert_matrix(payload: dict[str, Any]) -> dict[str, Any]:
    matrix = _values(payload).get("recommendation_matrix")
    return matrix if isinstance(matrix, dict) else {}


def _expert_matrix_rows(payload: dict[str, Any], *, include_signals: bool = False) -> list[list[Any]]:
    matrix = _expert_matrix(payload)
    families = [item for item in matrix.get("families", []) if isinstance(item, dict)]
    rows = []
    for item in matrix.get("parameters", []):
        if not isinstance(item, dict):
            continue
        scores = item.get("scores") or {}
        row = [item.get("parameter")]
        row.extend(
            scores.get(family.get("code"), 0) or "—"
            for family in families
        )
        if include_signals:
            signal_labels = {"profile": "Профиль", "manager_note": "Заметка КМ"}
            row.append(", ".join(signal_labels[signal] for signal in item.get("signals", []) if signal in signal_labels) or "Не указано")
        rows.append(row)
    return rows


def _html_expert_matrix(payload: dict[str, Any]) -> str:
    matrix = _expert_matrix(payload)
    families = [item for item in matrix.get("families", []) if isinstance(item, dict)]
    headers = ["Параметр", *[str(item.get("label") or item.get("code")) for item in families]]
    rows = _expert_matrix_rows(payload)
    descriptions = " · ".join(
        f"<b>{escape(str(item.get('label') or item.get('code')))}:</b> {escape(_text(item.get('description')))}"
        for item in families
        if item.get("description")
    )
    scale = escape(str(matrix.get("scale") or "3 — высокая, 2 — средняя, 1 — низкая, 0 — несущественная"))
    return (
        f'<p class="matrix-scale">{scale}. Это экспертные веса, а не оценка компании или подтверждённая потребность.</p>'
        + _html_table(headers, rows, class_name="wide-table expert-matrix")
        + (f'<p class="matrix-descriptions">{descriptions}</p>' if descriptions else "")
    )


def _company_count(payload: dict[str, Any]) -> int:
    values = _values(payload)
    denominators = values.get("denominators") or {}
    if denominators.get("total_count") is not None:
        return int(denominators["total_count"])
    products = _product_rows(payload)
    if products:
        return max((int(item.get("total") or 0) for item in products), default=0)
    if values.get("dms_counts", {}).get("total_count") is not None:
        return int(values["dms_counts"]["total_count"])
    profiles = values.get("company_profile") or []
    if profiles:
        return len(profiles)
    groups = values.get("distribution") or []
    return sum(int(item.get("total") or 0) for item in groups if isinstance(item, dict)) if groups else 0


def _bundle_rows(field: str, value: Any, *, percent_as_text: bool = True) -> list[list[Any]]:
    if not isinstance(value, dict):
        return [[_SECTION_LABELS.get(field, field), value]]
    rows = []
    for key, item in value.items():
        label = _BUNDLE_KEY_LABELS.get(str(key), str(key).replace("_", " ").capitalize())
        if field == "bundle_summary" and key == "products":
            product_names = {"NBS-DMS": "ДМС", "NBS-NS": "НС"}
            item = " + ".join(product_names.get(str(code), str(code)) for code in item or [])
        elif field == "bundle_summary" and key == "joint_count" and value.get("is_suppressed"):
            item = "Подавлено из-за малой выборки"
        elif field == "bundle_summary" and key == "is_suppressed":
            item = "Да" if item else "Нет"
        elif field == "shares":
            item = _percent(item) if percent_as_text else item
        elif field == "suppression" and key == "is_suppressed":
            item = "Скрыт" if item else "Показан"
        elif field == "suppression" and key == "reason" and item == "LOW_SAMPLE_SIZE":
            item = "Малая выборка"
        rows.append([label, item])
    return rows


def _summary_metrics(payload: dict[str, Any]) -> list[tuple[str, str, str]]:
    values = _values(payload)
    metrics: list[tuple[str, str, str]] = [
        ("Компаний в выборке", str(_company_count(payload)), "после применения фильтров"),
    ]
    products = _product_rows(payload)
    if products:
        for item in products[:3]:
            known = int(item.get("known_count") or 0)
            present = int(item.get("present") or 0)
            metrics.append((
                str(item.get("product") or "Продукт"),
                _percent(item.get("share")),
                f"{present} из {known} с известным статусом",
            ))
    elif values.get("bundle_summary"):
        bundle = values["bundle_summary"]
        metrics.append((
            "Совместное наличие",
            "Скрыто" if bundle.get("is_suppressed") else _text(bundle.get("joint_count")),
            "порог малой выборки" if bundle.get("is_suppressed") else "компаний",
        ))
    recommendations = _recommendations(payload)
    if recommendations:
        metrics.append(("Тем для обсуждения", str(len(recommendations)), "гипотезы, не подтверждённая потребность"))
    return metrics[:5]


def _html_table(headers: list[str], rows: list[list[Any]], *, empty: str = "Нет данных в выбранной выборке", class_name: str = "") -> str:
    cls = f' class="{escape(class_name)}"' if class_name else ""
    head = "".join(f"<th>{escape(header)}</th>" for header in headers)
    if rows:
        body = "".join(
            "<tr>" + "".join(f"<td>{escape(_text(value))}</td>" for value in row[:len(headers)]) + "</tr>"
            for row in rows
        )
    else:
        body = f'<tr><td class="empty" colspan="{max(1, len(headers))}">{escape(empty)}</td></tr>'
    return f"<table{cls}><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def _html_product_summary(payload: dict[str, Any]) -> str:
    rows = _product_rows(payload)
    if not rows:
        return '<p class="empty">Сводка по продуктам не включена или данных нет.</p>'
    cards = []
    table_rows = []
    for item in rows:
        total = max(0, int(item.get("total") or 0))
        present = max(0, int(item.get("present") or 0))
        explicit = max(0, int(item.get("absent") or 0)) + max(0, int(item.get("disconnected") or 0))
        unknown = max(0, int(item.get("unknown") or 0)) + max(0, int(item.get("not_observed") or 0))
        width_present = 100 * present / total if total else 0
        width_explicit = 100 * explicit / total if total else 0
        width_unknown = max(0, 100 - width_present - width_explicit)
        cards.append(
            f'<div class="coverage-row"><div class="coverage-name"><strong>{escape(_text(item.get("product")))}</strong>'
            f'<span>{present} подключено · {explicit} явных разрыва · {unknown} требуют уточнения</span></div>'
            f'<div class="coverage-track"><i class="connected" style="width:{width_present:.2f}%"></i>'
            f'<i class="gap" style="width:{width_explicit:.2f}%"></i><i class="unknown" style="width:{width_unknown:.2f}%"></i></div>'
            f'<b>{escape(_percent(item.get("share")))}</b></div>'
        )
        table_rows.append([
            item.get("product"), item.get("total"), item.get("present"), item.get("absent"),
            item.get("disconnected"), item.get("unknown"), item.get("not_observed"),
            item.get("known_count"), _percent(item.get("share")),
        ])
    return (
        '<div class="legend"><span><i class="connected"></i> Подключён</span><span><i class="gap"></i> Явно не подключён / отключён</span>'
        '<span><i class="unknown"></i> Статус не указан / нет записи</span></div>'
        + "".join(cards)
        + _html_table(
            ["Продукт", "Всего", "Подключён", "Не подключён", "Отключён", "Статус не указан", "Нет записи", "Известных", "Доля среди известных"],
            table_rows,
        )
    )


def _html_distribution(payload: dict[str, Any]) -> str:
    items = _values(payload).get("distribution") or []
    rows = []
    for item in items:
        rows.append([
            item.get("product"), item.get("group"), item.get("total"), item.get("present"),
            item.get("absent"), item.get("disconnected"), item.get("unknown"),
            item.get("not_observed"), item.get("known_count"), _percent(item.get("observed_share")),
        ])
    return _html_table(
        ["Продукт", "Группа", "Всего", "Подключён", "Не подключён", "Отключён", "Статус не указан", "Нет записи", "Известных", "Доля"],
        rows,
        class_name="wide-table",
    )


def _html_recommendations(payload: dict[str, Any]) -> str:
    items = _recommendations(payload)
    if not items:
        return '<p class="empty">По выбранной выборке нет тем для обсуждения с подтверждённым основанием.</p>'
    blocks = []
    for item in items:
        similarity = item.get("similarity_percent")
        group = item.get("similar_group")
        proof = ""
        if similarity is not None and group:
            proof = f'<span class="similarity">{escape(_text(group))} · сходство {escape(_text(similarity))}%</span>'
        peer_count = f"{item.get('support_count', 0)} из {item.get('peer_count', 0)} сопоставимых компаний"
        features = ", ".join(item.get("shared_features") or [])
        if features:
            peer_count += f" · общие признаки: {features}"
        blocks.append(
            '<article class="recommendation-card"><div class="recommendation-top">'
            f'<div><strong>{escape(_text(item.get("company")))}</strong><span>{escape(_text(item.get("product_name")))}</span></div>'
            f'<em>{escape(_status(item.get("current_state")))}</em></div>'
            f'{proof}<p class="recommendation-reason">{escape(_text(item.get("reason")))}</p>'
            f'<p class="peer-evidence">{escape(peer_count)}</p>'
            f'<p><b>Уточнить:</b> {escape(_text(item.get("qualification_question")))}</p>'
            f'<p><b>Следующий шаг:</b> {escape(_text(item.get("next_step")))}</p></article>'
        )
    return "".join(blocks)


def _html_company_brief(item: dict[str, Any]) -> str:
    profile = [
        ("ID", item.get("source_client_id")),
        ("Регион", item.get("region")),
        ("Сегмент", item.get("segment")),
        ("Вид деятельности", item.get("activity_type")),
        ("Численность", item.get("employee_count")),
    ]
    profile_markup = "".join(
        f'<div><span>{escape(label)}</span><strong>{escape(_text(value))}</strong></div>'
        for label, value in profile
    )
    products = "".join(
        f'<span class="status-chip state-{escape(str(product.get("state", "unknown")))}">'
        f'{escape(_text(product.get("name")))} · {escape(_status(product.get("state")))}</span>'
        for product in item.get("products", [])
    ) or '<span class="empty">Продуктовые статусы не выбраны</span>'
    proposals = "".join(
        f'<li><strong>{escape(_text(part.get("product_name")))}</strong> — {escape(_text(part.get("reason")))}'
        f'<br><b>Уточнить:</b> {escape(_text(part.get("qualification_question")))}</li>'
        for part in item.get("recommendations", [])
    ) or "<li>Нет рекомендаций для этой выборки.</li>"
    notes = "".join(
        f'<li><p>{escape(_text(note.get("note")))}</p><small>{escape(_text(note.get("source_name")))}'
        f' · {escape(_text(note.get("locator")))} · {escape(_text(note.get("as_of_date")))}'
        f' · {escape("Загруженный документ" if note.get("data_mode") == "upload" else "Данные среза")}</small></li>'
        for note in item.get("manager_notes", [])
    ) or "<li>В выбранном срезе нет связанной заметки КМ.</li>"
    facts = "".join(
        f'<li><b>{escape(_text(fact.get("kind")))}</b>: '
        f'{escape(", ".join(_text(value) for value in fact.get("values", [])))}</li>'
        for fact in item.get("facts", [])
    ) or "<li>Нет подтверждённых фактов.</li>"
    feedback = "".join(
        f'<li><b>{escape(_FEEDBACK_LABELS.get(str(note.get("choice")), _text(note.get("choice"))))}</b> — '
        f'{escape(_text(note.get("reason")))} · {escape(_text(note.get("created_at")))}</li>'
        for note in item.get("feedback", [])
    ) or "<li>Обратная связь по карточке не сохранена.</li>"
    sources = "".join(
        f'<li>{escape(_text(source.get("source_name")))} · {escape(_text(source.get("locator")))}</li>'
        for source in item.get("sources", [])
    ) or "<li>Источники не сохранены.</li>"
    agent = item.get("agent_analysis") or {}
    agent_markup = (
        f'<p>{escape(_text(agent.get("summary")))}</p>'
        if agent else '<p class="empty">Анализ GigaChat для этой карточки не сохранён.</p>'
    )
    return (
        f'<article class="company-brief"><h3>{escape(_text(item.get("company")))}</h3>'
        f'<div class="profile-grid">{profile_markup}</div><div class="status-list">{products}</div>'
        f'<h4>Темы для обсуждения</h4><ul>{proposals}</ul>'
        f'<h4>Заметки КМ из выбранного среза</h4><ul>{notes}</ul>'
        f'<h4>Подтверждённые факты</h4><ul>{facts}</ul>'
        f'<h4>Вывод агента</h4>{agent_markup}'
        f'<h4>Источники карточки</h4><ul>{sources}</ul>'
        f'<h4>Обратная связь по карточке</h4><ul>{feedback}</ul></article>'
    )


def _render_pdf(payload: dict[str, Any]) -> bytes:
    from weasyprint import HTML

    values = _values(payload)
    selected = _selected(payload)
    snapshot = payload.get("snapshot") or {}
    sections: list[str] = []
    for field in selected:
        if field in {"snapshot", "applied_filters"}:
            continue
        title = _SECTION_LABELS.get(field, field)
        if field == "product_summary":
            content = _html_product_summary(payload)
        elif field == "distribution":
            content = _html_distribution(payload)
        elif field == "product_recommendations":
            content = _html_recommendations(payload)
        elif field == "recommendation_matrix":
            content = _html_expert_matrix(payload)
        elif field == "product_states":
            product_names = {item["code"]: item["name"] for item in payload.get("product_columns", [])}
            grouped: dict[str, dict[str, Any]] = {}
            for row in values.get(field, []):
                company = grouped.setdefault(row["source_client_id"], {
                    "id": row["source_client_id"], "name": row.get("company", ""), "region": row.get("region"),
                    "states": {},
                })
                product_names.setdefault(row["product_code"], row.get("product", row["product_code"]))
                company["states"][row["product_code"]] = _status(row.get("state"))
            codes = list(product_names)
            chunks = [codes[index:index + 6] for index in range(0, len(codes), 6)] or [[]]
            tables = []
            for index, chunk in enumerate(chunks, 1):
                rows = [[company["id"], company["name"], company["region"], *[
                    company["states"].get(code, "Нет записи") for code in chunk
                ]] for company in grouped.values()]
                tables.append(
                    (f"<h4>Продукты {index} из {len(chunks)}</h4>" if len(chunks) > 1 else "")
                    + _html_table(
                        ["ID", "Компания", "Регион", *[product_names[code] for code in chunk]],
                        rows,
                        class_name="wide-table",
                    )
                )
            content = "".join(tables)
        elif field == "product_intersections":
            rows = [[
                item.get("first_product"), item.get("second_product"), item.get("both_present"),
                item.get("first_present_second_absent"), item.get("first_present_second_disconnected"),
                item.get("second_present_first_absent"), item.get("second_present_first_disconnected"),
                item.get("explicit_gap_count"), item.get("first_present_second_unknown"),
                item.get("first_present_second_not_observed"), item.get("second_present_first_unknown"),
                item.get("second_present_first_not_observed"),
            ] for item in values.get(field, [])]
            content = _html_table(
                ["Продукт A", "Продукт B", "Оба есть", "A есть · B не подключён", "A есть · B отключён",
                 "B есть · A не подключён", "B есть · A отключён", "Явных разрывов", "A есть · B статус не указан",
                 "A есть · B нет записи", "B есть · A статус не указан", "B есть · A нет записи"],
                rows,
                class_name="wide-table",
            )
        elif field == "company_profile":
            columns = payload.get("company_fields", [])
            content = _html_table(
                [_COMPANY_FIELD_LABELS.get(column, column) for column in columns],
                [[_text(item.get(column)) for column in columns] for item in values.get(field, [])],
                class_name="wide-table",
            )
        elif field == "manager_notes":
            rows = [[
                item.get("client_name"), item.get("source_client_id"), item.get("note"),
                item.get("source_name"), item.get("locator"),
                "Загруженный документ" if item.get("data_mode") == "upload" else "Данные среза",
                item.get("as_of_date"),
            ] for item in values.get(field, [])]
            content = _html_table(["Компания", "ID", "Заметка КМ", "Источник", "Локатор", "Тип источника", "Дата"], rows, class_name="wide-table")
        elif field == "card_feedback":
            rows = [[
                item.get("client_name"), item.get("source_client_id"),
                _FEEDBACK_LABELS.get(str(item.get("choice")), _text(item.get("choice"))),
                item.get("reason"), item.get("created_at"), item.get("demo_role"),
            ] for item in values.get(field, [])]
            content = _html_table(["Компания", "ID", "Решение", "Комментарий", "Дата", "Роль"], rows, class_name="wide-table")
        elif field == "company_briefs":
            content = "".join(_html_company_brief(item) for item in values.get(field, []))
            if not content:
                content = '<p class="empty">В выбранной выборке нет компаний.</p>'
        elif field == "bundle_summary":
            item = values.get(field) or {}
            count = "Подавлено из-за малого размера выборки" if item.get("is_suppressed") else _text(item.get("joint_count"))
            products = item.get("products") or []
            product_names = {"NBS-DMS": "ДМС", "NBS-NS": "НС"}
            pair = " + ".join(product_names.get(str(code), str(code)) for code in products)
            content = (
                f'<div class="bundle-callout"><strong>{escape(count)}</strong>'
                f'<span>компаний с совместным наличием {escape(pair or "выбранных продуктов")}</span></div>'
            )
        elif field == "dms_counts":
            counts = values.get(field) or {}
            content = _html_table(["Подключён", "Не подключён", "Отключён", "Статус не указан", "Нет записи", "Известных", "Всего"], [[
                counts.get("present"), counts.get("absent"), counts.get("disconnected"), counts.get("unknown"),
                counts.get("not_observed"), counts.get("known_count"), counts.get("total_count"),
            ]])
        elif field == "dms_share":
            content = f'<div class="bundle-callout"><strong>{escape(_percent(values.get(field)))}</strong><span>доля подключения среди известных статусов ДМС</span></div>'
        elif field == "shares":
            content = _html_table(
                ["Показатель", "Доля"], _bundle_rows(field, values.get(field)),
            )
        else:
            value = values.get(field)
            if isinstance(value, list):
                rows = [[_text(item)] for item in value]
                content = _html_table(["Значение"], rows)
            elif isinstance(value, dict):
                content = _html_table(["Показатель", "Значение"], _bundle_rows(field, value))
            else:
                content = f'<p class="bundle-callout">{escape(_text(value))}</p>'
        wide = "wide-table" in content
        sections.append(f'<section class="report-section{" wide" if wide else ""}"><h2>{escape(title)}</h2>{content}</section>')

    metric_cards = "".join(
        f'<article><span>{escape(label)}</span><strong>{escape(value)}</strong><small>{escape(note)}</small></article>'
        for label, value, note in _summary_metrics(payload)
    )
    filters = payload.get("display_filters") or ["Все компании выбранного среза"]
    filter_markup = "".join(f"<li>{escape(str(item))}</li>" for item in filters)
    date_line = f"Срез на {_text(snapshot.get('snapshot_date'))} · версия {_text(snapshot.get('version'))}"
    if not snapshot:
        date_line = "Срез и версия — в метаданных исходного отчёта"
    html = f"""<!doctype html><html lang="ru"><meta charset="utf-8"><style>
      @page {{ size: A4 portrait; margin: 15mm 14mm 17mm; @top-left {{ content: "АНАЛИТИЧЕСКИЙ ОТЧЁТ · SYNTHETIC DATA"; color: #60738a; font: 7pt "DejaVu Sans", sans-serif; }} @bottom-right {{ content: "Страница " counter(page); color: #60738a; font: 8pt "DejaVu Sans", sans-serif; }} }}
      @page wide {{ size: A4 landscape; margin: 13mm 12mm 16mm; @top-left {{ content: "АНАЛИТИЧЕСКИЙ ОТЧЁТ · SYNTHETIC DATA"; color: #60738a; font: 7pt "DejaVu Sans", sans-serif; }} @bottom-right {{ content: "Страница " counter(page); color: #60738a; font: 8pt "DejaVu Sans", sans-serif; }} }}
      * {{ box-sizing: border-box; }} body {{ margin: 0; color: #182b43; font-family: "DejaVu Sans", "Liberation Sans", sans-serif; font-size: 9pt; line-height: 1.45; }}
      .hero {{ padding: 22px 24px; color: white; background: #123b5e; border-radius: 12px; }}
      .brand {{ color: #a7d6c6; font-size: 8pt; font-weight: 700; letter-spacing: 1.4px; }}
      h1 {{ max-width: 700px; margin: 9px 0 7px; color: white; font-size: 25pt; line-height: 1.18; }}
      .hero-meta {{ margin: 0; color: #d7e5ef; font-size: 9pt; }}
      .badge {{ display: inline-block; margin-top: 15px; padding: 5px 8px; border: 1px solid #8cc4b1; border-radius: 20px; color: #e4f6ef; font-size: 7pt; font-weight: 700; letter-spacing: .7px; }}
      .intro {{ margin: 14px 0 8px; color: #536981; }}
      .kpis {{ display: flex; flex-wrap: wrap; gap: 8px; margin: 14px 0 18px; }}
      .kpis article {{ flex: 1 1 120px; min-height: 68px; padding: 10px 12px; border: 1px solid #dfe7ee; border-radius: 8px; background: #f7fafc; }}
      .kpis span, .kpis small {{ display: block; color: #6a7c90; font-size: 7pt; }} .kpis strong {{ display: block; margin: 4px 0 2px; color: #145a78; font-size: 17pt; }}
      .filters {{ margin: 8px 0 0; padding: 0; list-style: none; }} .filters li {{ display: inline-block; margin: 3px 4px 3px 0; padding: 4px 7px; border-radius: 12px; background: #edf3f7; color: #50677d; font-size: 7pt; }}
      .report-section {{ margin-top: 21px; break-before: auto; }} .report-section h2 {{ margin: 0 0 9px; padding-bottom: 6px; border-bottom: 1.5px solid #2b806b; color: #173d5b; font-size: 15pt; }}
      .report-section h3 {{ margin: 12px 0 5px; font-size: 11pt; }} .report-section h4 {{ margin: 10px 0 4px; color: #315a74; font-size: 9pt; }}
      .wide {{ page: wide; }} table {{ width: 100%; margin: 8px 0 12px; border-collapse: collapse; font-size: 7.4pt; }}
      th {{ padding: 6px 5px; background: #173f60; color: #fff; text-align: left; font-size: 7pt; }}
      td {{ padding: 5px; border-bottom: 1px solid #e1e8ee; vertical-align: top; overflow-wrap: anywhere; }}
      tbody tr:nth-child(even) {{ background: #f5f8fa; }} tr {{ break-inside: avoid; }} .empty {{ color: #77889a; font-style: italic; }}
      .coverage-row {{ display: flex; align-items: center; gap: 10px; margin: 9px 0; break-inside: avoid; }}
      .coverage-name {{ display: flex; flex: 0 0 34%; justify-content: space-between; gap: 7px; }} .coverage-name strong {{ color: #254860; }} .coverage-name span {{ color: #718196; font-size: 7pt; }}
      .coverage-track {{ display: flex; flex: 1; height: 11px; overflow: hidden; border-radius: 8px; background: #e8edf1; }}
      .coverage-track i {{ display: block; height: 100%; }} .connected {{ background: #16866c; }} .gap {{ background: #d38c37; }} .unknown {{ background: #9aa8b8; }}
      .coverage-row > b {{ width: 42px; color: #174e67; text-align: right; }} .legend {{ display: flex; gap: 13px; margin: 7px 0; color: #62758a; font-size: 7pt; }}
      .legend i {{ display: inline-block; width: 8px; height: 8px; margin-right: 3px; border-radius: 2px; }}
      .recommendation-card {{ margin: 9px 0; padding: 11px 13px; border: 1px solid #dce6ed; border-left: 4px solid #16866c; border-radius: 7px; background: #fbfcfd; break-inside: avoid; }}
      .recommendation-top {{ display: flex; justify-content: space-between; gap: 10px; }} .recommendation-top div {{ display: flex; gap: 7px; align-items: baseline; }}
      .recommendation-top strong {{ color: #193d59; }} .recommendation-top div span {{ color: #16866c; font-weight: 700; }} .recommendation-top em {{ color: #657990; font-size: 7pt; font-style: normal; }}
      .similarity {{ display: inline-block; margin: 5px 0; color: #31715f; font-size: 7pt; font-weight: 700; }}
      .recommendation-card p {{ margin: 5px 0 0; }} .peer-evidence {{ color: #738498; font-size: 7pt; }}
      .company-brief {{ margin: 12px 0; padding: 12px; border: 1px solid #dce6ed; border-radius: 8px; break-inside: auto; }}
      .company-brief h3 {{ margin: 0 0 8px; color: #173f60; font-size: 13pt; }}
      .profile-grid {{ display: flex; flex-wrap: wrap; gap: 6px; }} .profile-grid div {{ min-width: 95px; padding: 6px 8px; background: #f3f7fa; border-radius: 5px; }}
      .profile-grid span, .profile-grid strong {{ display: block; }} .profile-grid span {{ color: #708197; font-size: 6.5pt; }} .profile-grid strong {{ color: #294a62; font-size: 8pt; }}
      .status-list {{ display: flex; flex-wrap: wrap; gap: 5px; margin: 9px 0; }} .status-chip {{ padding: 4px 7px; border-radius: 10px; background: #edf3f5; color: #315f57; font-size: 7pt; }}
       .company-brief ul {{ margin: 3px 0 7px; padding-left: 18px; }} .company-brief li {{ margin: 3px 0; }} .company-brief small {{ color: #708197; }}
       .matrix-scale, .matrix-descriptions {{ color: #60758A; font-size: 7pt; }} .matrix-descriptions {{ margin-top: 9px; }}
      .bundle-callout {{ padding: 14px; border-radius: 8px; background: #eef5f5; color: #305f58; }} .bundle-callout strong {{ margin-right: 7px; font-size: 20pt; }}
      .closing {{ margin-top: 22px; padding-top: 9px; border-top: 1px solid #d9e3eb; color: #687b90; font-size: 7pt; }}
    </style><body>
      <header class="hero"><span class="brand">ПСБ · АНАЛИТИКА ПОРТФЕЛЯ</span>
      <h1>{escape(str(payload.get("title", "Отчёт по продуктам портфеля")))}</h1>
      <p class="hero-meta">{escape(date_line)} · {escape(str(payload.get("source_kind", "coverage")).upper())}</p>
      <span class="badge">SYNTHETIC DATA · СИНТЕТИЧЕСКИЕ ДАННЫЕ</span></header>
      <p class="intro">Срез содержит {_company_count(payload)} компаний. Отчёт построен по выбранным фильтрам; состояния «статус не указан» и «нет записи» не трактуются как отсутствие продукта.</p>
      <div class="kpis">{metric_cards}</div>
      <section><h2>Параметры выборки</h2><ul class="filters">{filter_markup}</ul></section>
      {''.join(sections)}
      <p class="closing">{escape(str(payload.get("conclusion", "Описательная аналитика по выбранным данным. Не является прогнозом или индивидуальной рекомендацией.")))}</p>
    </body></html>"""
    return HTML(string=html).write_pdf()


def _pptx_rgb(value: str):
    from pptx.dml.color import RGBColor
    return RGBColor.from_string(value)


def _pptx_text(slide: Any, x: float, y: float, width: float, height: float, text: Any, *, size: float = 11,
               color: str = "253C52", bold: bool = False, align: Any = None, vertical: Any = None) -> Any:
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.util import Inches, Pt

    shape = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(width), Inches(height))
    frame = shape.text_frame
    frame.clear()
    frame.word_wrap = True
    frame.margin_left = Inches(0.04)
    frame.margin_right = Inches(0.04)
    frame.margin_top = Inches(0.025)
    frame.margin_bottom = Inches(0.025)
    if vertical is not None:
        frame.vertical_anchor = vertical
    paragraph = frame.paragraphs[0]
    paragraph.text = _text(text, "")
    paragraph.font.name = "Aptos"
    paragraph.font.size = Pt(size)
    paragraph.font.bold = bold
    paragraph.font.color.rgb = _pptx_rgb(color)
    if align is not None:
        paragraph.alignment = align
    return shape


def _pptx_rect(slide: Any, x: float, y: float, width: float, height: float, color: str, *, radius: bool = True):
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.util import Inches

    shape = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE,
        Inches(x), Inches(y), Inches(width), Inches(height),
    )
    shape.fill.solid()
    shape.fill.fore_color.rgb = _pptx_rgb(color)
    shape.line.fill.background()
    return shape


def _pptx_slide(presentation: Any, title: str, section: str = "") -> Any:
    from pptx.util import Inches

    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = _pptx_rgb("F7F9FB")
    _pptx_rect(slide, 0, 0, 13.333, 0.12, "167C68", radius=False)
    if section:
        _pptx_text(slide, 0.62, 0.32, 4.5, 0.22, section.upper(), size=8, color="16866C", bold=True)
    _pptx_text(slide, 0.62, 0.62, 12.05, 0.56, title, size=22, color="173C58", bold=True)
    _pptx_text(slide, 0.62, 7.16, 8.5, 0.16, "SYNTHETIC DATA · СИНТЕТИЧЕСКИЕ ДАННЫЕ", size=7, color="718195")
    _pptx_text(slide, 11.6, 7.16, 1.1, 0.16, f"{len(presentation.slides):02d}", size=7, color="718195", align=None)
    return slide


def _pptx_card(slide: Any, x: float, y: float, width: float, title: str, value: str, note: str) -> None:
    _pptx_rect(slide, x, y, width, 1.05, "FFFFFF")
    _pptx_text(slide, x + 0.12, y + 0.1, width - 0.24, 0.18, title, size=8, color="6A7E91", bold=True)
    _pptx_text(slide, x + 0.12, y + 0.32, width - 0.24, 0.38, value, size=22, color="176C60", bold=True)
    _pptx_text(slide, x + 0.12, y + 0.76, width - 0.24, 0.2, note, size=7, color="718195")


def _pptx_cell(cell: Any, value: Any, *, header: bool, font_size: float = 8) -> None:
    from pptx.enum.text import MSO_ANCHOR
    from pptx.util import Inches, Pt

    cell.text = _text(value)
    cell.margin_left = Inches(0.06)
    cell.margin_right = Inches(0.06)
    cell.margin_top = Inches(0.04)
    cell.margin_bottom = Inches(0.04)
    cell.vertical_anchor = MSO_ANCHOR.MIDDLE if header else MSO_ANCHOR.TOP
    cell.fill.solid()
    cell.fill.fore_color.rgb = _pptx_rgb("173F60" if header else "F1F5F8")
    cell.text_frame.word_wrap = True
    for paragraph in cell.text_frame.paragraphs:
        paragraph.font.name = "Aptos"
        paragraph.font.size = Pt(font_size)
        paragraph.font.bold = header
        paragraph.font.color.rgb = _pptx_rgb("FFFFFF" if header else "253C52")


def _pptx_table_pages(presentation: Any, title: str, headers: list[str], rows: list[list[Any]], *,
                      widths: list[float] | None = None, page_size: int = 11, note: str = "") -> None:
    from pptx.util import Inches

    chunks = [rows[index:index + page_size] for index in range(0, len(rows), page_size)] or [[]]
    total_width = 12.05
    if not headers:
        headers = ["Значение"]
    if not widths or len(widths) != len(headers):
        widths = [total_width / len(headers)] * len(headers)
    else:
        factor = total_width / sum(widths)
        widths = [width * factor for width in widths]
    for page_index, chunk in enumerate(chunks, 1):
        slide = _pptx_slide(presentation, title, f"Данные · страница {page_index} из {len(chunks)}")
        if note:
            _pptx_text(slide, 0.66, 1.18, 12, 0.28, note, size=8, color="718195")
        actual = chunk or [["Нет данных в выбранной выборке", *[""] * (len(headers) - 1)]]
        height = 5.7
        table = slide.shapes.add_table(
            len(actual) + 1, len(headers), Inches(0.62), Inches(1.55), Inches(total_width), Inches(height),
        ).table
        for column_index, width in enumerate(widths):
            table.columns[column_index].width = Inches(width)
            _pptx_cell(table.cell(0, column_index), headers[column_index], header=True, font_size=8)
        table.rows[0].height = Inches(0.48)
        row_height = min(0.72, max(0.42, (height - 0.48) / max(1, len(actual))))
        for row_index, row in enumerate(actual, 1):
            table.rows[row_index].height = Inches(row_height)
            for column_index in range(len(headers)):
                _pptx_cell(table.cell(row_index, column_index), row[column_index] if column_index < len(row) else None,
                           header=False, font_size=7.5)


def _pptx_summary_slide(presentation: Any, payload: dict[str, Any]) -> None:
    slide = _pptx_slide(presentation, "Главное по выборке", "Краткий обзор")
    metrics = _summary_metrics(payload)
    gap = 0.18
    card_width = (12.05 - gap * (len(metrics) - 1)) / max(1, len(metrics))
    for index, (label, value, note) in enumerate(metrics):
        _pptx_card(slide, 0.62 + index * (card_width + gap), 1.55, card_width, label, value, note)
    _pptx_text(slide, 0.68, 3.0, 5.8, 0.35, "Охват выбранного отчёта", size=15, color="173C58", bold=True)
    selected_names = [_SECTION_LABELS.get(field, field) for field in _selected(payload)]
    for index, name in enumerate(selected_names[:10]):
        _pptx_text(slide, 0.76, 3.48 + index * 0.32, 5.9, 0.24, f"•  {name}", size=10, color="38556D")
    filters = payload.get("display_filters") or ["Все компании выбранного среза"]
    _pptx_text(slide, 7.05, 3.0, 5.3, 0.35, "Фильтры выборки", size=15, color="173C58", bold=True)
    for index, line in enumerate(filters[:9]):
        _pptx_text(slide, 7.12, 3.48 + index * 0.36, 5.15, 0.3, f"•  {line}", size=9, color="38556D")
    _pptx_text(slide, 0.68, 6.65, 12.0, 0.3,
               "Описательные данные по выбранному срезу. Доля рассчитывается только по известным состояниям.",
               size=8, color="718195")


def _pptx_product_chart(presentation: Any, payload: dict[str, Any]) -> None:
    from pptx.util import Inches

    items = _product_rows(payload)
    if not items:
        return
    slide = _pptx_slide(presentation, "Покрытие по продуктам", "Состояния в портфеле")
    legend = [("present", "Подключён"), ("absent", "Не подключён"), ("disconnected", "Отключён"),
              ("unknown", "Статус не указан"), ("not_observed", "Нет записи")]
    x = 0.72
    for state, label in legend:
        _pptx_rect(slide, x, 1.35, 0.12, 0.12, _STATE_COLORS[state], radius=False)
        _pptx_text(slide, x + 0.17, 1.29, 1.55, 0.24, label, size=7, color="60758A")
        x += 2.45
    for index, item in enumerate(items[:10]):
        y = 1.88 + index * 0.43
        total = max(1, int(item.get("total") or 0))
        _pptx_text(slide, 0.72, y - 0.02, 2.55, 0.25, item.get("product"), size=9, color="26465F", bold=True)
        track_x, track_width = 3.4, 7.85
        _pptx_rect(slide, track_x, y, track_width, 0.18, "E8EDF2", radius=False)
        offset = 0.0
        for state, _ in legend:
            count = max(0, int(item.get(state) or 0))
            width = track_width * count / total
            if width > 0.01:
                _pptx_rect(slide, track_x + offset, y, width, 0.18, _STATE_COLORS[state], radius=False)
                offset += width
        _pptx_text(slide, 11.45, y - 0.05, 1.15, 0.28, _percent(item.get("share")), size=10, color="176C60", bold=True)
    _pptx_text(slide, 0.72, 6.45, 12.0, 0.45,
               "Доля = подключённые / (подключённые + не подключённые + отключённые). Неизвестные статусы и отсутствие записи вынесены отдельно.",
               size=8, color="718195")


def _pptx_distribution(presentation: Any, payload: dict[str, Any]) -> None:
    items = _values(payload).get("distribution") or []
    if not items:
        return
    per_slide = 10
    for start in range(0, len(items), per_slide):
        chunk = items[start:start + per_slide]
        slide = _pptx_slide(presentation, "Распределение по группам", f"Срез · строки {start + 1}–{start + len(chunk)}")
        for index, item in enumerate(chunk):
            y = 1.5 + index * 0.48
            label = f"{item.get('product') or 'Продукт'} · {item.get('group') or 'Группа'}"
            _pptx_text(slide, 0.72, y, 4.1, 0.27, label, size=8.5, color="26465F", bold=True)
            total = max(1, int(item.get("known_count") or 0))
            share = item.get("observed_share")
            _pptx_rect(slide, 4.95, y + 0.04, 5.45, 0.15, "E8EDF2", radius=False)
            if isinstance(share, (int, float)):
                _pptx_rect(slide, 4.95, y + 0.04, 5.45 * max(0, min(1, share)), 0.15, "16866C", radius=False)
            _pptx_text(slide, 10.55, y - 0.02, 2.05, 0.28,
                       f"{_percent(share)} · {item.get('present', 0)}/{total}", size=8.5, color="426178")


def _pptx_recommendations(presentation: Any, payload: dict[str, Any]) -> None:
    items = _recommendations(payload)
    for start in range(0, len(items), 4):
        chunk = items[start:start + 4]
        slide = _pptx_slide(presentation, "Темы для обсуждения", f"Гипотезы · {start + 1}–{start + len(chunk)}")
        for index, item in enumerate(chunk):
            y = 1.4 + index * 1.27
            _pptx_rect(slide, 0.68, y, 11.95, 1.08, "FFFFFF")
            _pptx_text(slide, 0.84, y + 0.08, 3.25, 0.24, item.get("company"), size=10, color="173F60", bold=True)
            _pptx_text(slide, 4.05, y + 0.08, 2.3, 0.24, item.get("product_name"), size=10, color="16866C", bold=True)
            similarity = item.get("similarity_percent")
            group = item.get("similar_group")
            proof = f"{group} · сходство {similarity}%" if group and similarity is not None else f"{item.get('support_count', 0)} из {item.get('peer_count', 0)} похожих"
            _pptx_text(slide, 6.45, y + 0.08, 5.95, 0.24, proof, size=8, color="718195")
            _pptx_text(slide, 0.84, y + 0.36, 11.45, 0.32, item.get("reason"), size=8.5, color="38556D")
            _pptx_text(slide, 0.84, y + 0.73, 11.45, 0.24,
                       f"Уточнить: {_text(item.get('qualification_question'))}", size=8, color="567286")


def _chunks(text: str, limit: int) -> list[str]:
    text = str(text or "").strip()
    if not text:
        return []
    parts = []
    while len(text) > limit:
        split_at = text.rfind(" ", 0, limit)
        if split_at < limit // 2:
            split_at = limit
        parts.append(text[:split_at].strip())
        text = text[split_at:].strip()
    if text:
        parts.append(text)
    return parts


def _pptx_company_briefs(presentation: Any, payload: dict[str, Any]) -> None:
    for item in _values(payload).get("company_briefs", []):
        slide = _pptx_slide(presentation, str(item.get("company", "Досье компании")), "Досье компании")
        _pptx_text(slide, 0.72, 1.36, 5.8, 0.26,
                   f"{item.get('source_client_id')} · {item.get('region')} · {item.get('segment')}", size=9, color="708197")
        _pptx_rect(slide, 0.68, 1.78, 5.85, 1.18, "FFFFFF")
        profile = [
            f"Деятельность: {_text(item.get('activity_type'))}",
            f"Численность: {_text(item.get('employee_count'))}",
            "Продукты: " + "; ".join(f"{part.get('name')}: {_status(part.get('state'))}" for part in item.get("products", [])),
        ]
        _pptx_text(slide, 0.84, 1.92, 5.5, 0.9, "\n".join(profile), size=9, color="38556D")
        _pptx_rect(slide, 6.75, 1.78, 5.88, 1.18, "FFFFFF")
        agent = item.get("agent_analysis") or {}
        agent_summary = agent.get("summary") or "Анализ агента не сохранён."
        _pptx_text(slide, 6.92, 1.92, 5.5, 0.9, f"Вывод агента: {agent_summary}", size=8.5, color="38556D")
        proposals = item.get("recommendations") or []
        y = 3.18
        _pptx_text(slide, 0.72, y, 5.7, 0.25, "Темы для обсуждения", size=12, color="173F60", bold=True)
        proposal_text = "\n".join(
            f"• {part.get('product_name')}: {part.get('reason')}\n  Уточнить: {part.get('qualification_question')}"
            for part in proposals[:3]
        ) or "Предложений нет."
        _pptx_text(slide, 0.78, y + 0.32, 5.7, 2.1, proposal_text, size=8.5, color="38556D")
        notes = item.get("manager_notes") or []
        facts = item.get("facts") or []
        right_text = []
        for fact in facts[:4]:
            if fact.get("kind") != "note":
                right_text.append(f"{fact.get('kind')}: {', '.join(_text(value) for value in fact.get('values', []))}")
        for note in notes:
            data_label = "загруженный документ" if note.get("data_mode") == "upload" else "данные среза"
            excerpt = _chunks(note.get("note") or "", 180)
            right_text.append(f"Заметка КМ · {data_label}: {excerpt[0] if excerpt else 'Без текста'}")
        right_text.extend(
            f"Источник карточки: {source.get('source_name')} · {source.get('locator') or 'локатор не указан'}"
            for source in item.get("sources", [])[:3]
        )
        right_text.extend(
            f"Обратная связь: {_FEEDBACK_LABELS.get(str(feedback_item.get('choice')), _text(feedback_item.get('choice')))}"
            f" · {_text(feedback_item.get('reason'))}"
            for feedback_item in item.get("feedback", [])[:2]
        )
        _pptx_text(slide, 6.8, y, 5.65, 0.25, "Заметки и факты", size=12, color="173F60", bold=True)
        _pptx_text(slide, 6.86, y + 0.32, 5.6, 2.1, "\n\n".join(right_text) or "Связанных заметок и фактов нет.", size=7.8, color="38556D")

        note_chunks: list[tuple[str, str, str]] = []
        for note in notes:
            mode = "загруженный документ" if note.get("data_mode") == "upload" else "данные среза"
            note_chunks.extend(
                (chunk, mode, str(note.get("source_name") or "источник не указан"))
                for chunk in _chunks(note.get("note") or "", 550)
            )
        for index in range(0, len(note_chunks), 2):
            extra = _pptx_slide(presentation, f"Заметки КМ · {item.get('company')}", "Продолжение досье")
            current_chunks = note_chunks[index:index + 2]
            text = "\n\n".join(
                f"[{mode} · {source_name}]\n{chunk}" for chunk, mode, source_name in current_chunks
            )
            _pptx_text(extra, 0.75, 1.42, 11.8, 5.35, text, size=10, color="38556D")


def _render_pptx(payload: dict[str, Any]) -> bytes:
    from pptx import Presentation
    from pptx.enum.text import PP_ALIGN
    from pptx.util import Inches, Pt

    presentation = Presentation()
    presentation.slide_width = Inches(13.333)
    presentation.slide_height = Inches(7.5)
    cover = presentation.slides.add_slide(presentation.slide_layouts[6])
    cover.background.fill.solid()
    cover.background.fill.fore_color.rgb = _pptx_rgb("123B5E")
    _pptx_rect(cover, 0, 0, 13.333, 0.16, "54B79E", radius=False)
    _pptx_text(cover, 0.78, 0.62, 4.5, 0.3, "ПСБ · АНАЛИТИКА ПОРТФЕЛЯ", size=10, color="A7D6C6", bold=True)
    _pptx_text(cover, 0.78, 1.55, 11.6, 1.5, payload.get("title", "Отчёт по продуктам портфеля"),
               size=30, color="FFFFFF", bold=True)
    snapshot = payload.get("snapshot") or {}
    _pptx_text(cover, 0.82, 3.3, 10.7, 0.38,
               f"Срез {_text(snapshot.get('snapshot_date'))} · версия {_text(snapshot.get('version'))}",
               size=15, color="D5E4EE")
    _pptx_text(cover, 0.82, 3.82, 11.5, 0.8,
               "Выборка: " + " · ".join(payload.get("display_filters") or ["Все компании выбранного среза"]),
               size=11, color="C1D3E0")
    _pptx_rect(cover, 0.82, 5.75, 3.0, 0.46, "DDF2EB")
    _pptx_text(cover, 0.95, 5.85, 2.75, 0.22, "SYNTHETIC DATA · СИНТЕТИЧЕСКИЕ ДАННЫЕ",
               size=8, color="155943", bold=True, align=PP_ALIGN.CENTER)
    _pptx_text(cover, 0.82, 6.82, 11, 0.3,
               "Описательная аналитика. Не является прогнозом или индивидуальной рекомендацией.",
               size=8, color="B8CBD9")

    _pptx_summary_slide(presentation, payload)
    selected = _selected(payload)
    values = _values(payload)
    if "product_summary" in selected:
        _pptx_product_chart(presentation, payload)
        rows = [[
            item.get("product"), item.get("total"), item.get("present"), item.get("absent"),
            item.get("disconnected"), item.get("unknown"), item.get("not_observed"),
            item.get("known_count"), _percent(item.get("share")),
        ] for item in _product_rows(payload)]
        _pptx_table_pages(
            presentation, "Сводка по продуктам",
            ["Продукт", "Всего", "Подключён", "Не подключён", "Отключён", "Статус не указан", "Нет записи", "Известных", "Доля"],
            rows, widths=[2.5, .7, 1, 1.1, .9, 1.3, .9, .9, .7],
        )
    if "distribution" in selected:
        _pptx_distribution(presentation, payload)
        rows = [[item.get("product"), item.get("group"), item.get("total"), item.get("present"),
                 item.get("absent"), item.get("disconnected"), item.get("unknown"), item.get("not_observed"),
                 item.get("known_count"), _percent(item.get("observed_share"))]
                for item in values.get("distribution", [])]
        _pptx_table_pages(presentation, "Распределение по группам",
                          ["Продукт", "Группа", "Всего", "Подключён", "Не подключён", "Отключён", "Статус не указан", "Нет записи", "Известных", "Доля"],
                          rows, widths=[1.6, 1.7, .55, .8, 1, .7, 1.05, .75, .75, .55], page_size=11)
    if "product_recommendations" in selected:
        _pptx_recommendations(presentation, payload)
    if "recommendation_matrix" in selected:
        matrix = _expert_matrix(payload)
        families = [item for item in matrix.get("families", []) if isinstance(item, dict)]
        headers = ["Параметр", *[str(item.get("label") or item.get("code")) for item in families]]
        _pptx_table_pages(
            presentation,
            "Экспертная матрица значимости",
            headers,
            _expert_matrix_rows(payload),
            widths=[3.2, *[1.45] * len(families)],
            page_size=12,
            note=f"{matrix.get('scale', '3 — высокая, 2 — средняя, 1 — низкая, 0 — несущественная')}. Справочные веса, не оценка компании.",
        )
    if "product_states" in selected:
        products = {item["code"]: item["name"] for item in payload.get("product_columns", [])}
        companies: dict[str, dict[str, Any]] = {}
        for row in values.get("product_states", []):
            products.setdefault(row["product_code"], row.get("product", row["product_code"]))
            companies.setdefault(row["source_client_id"], {
                "name": row.get("company"), "region": row.get("region"), "states": {},
            })["states"][row["product_code"]] = _status(row.get("state"))
        codes = list(products)
        company_rows = list(companies.items())
        for pstart in range(0, len(codes), 8):
            chunk_codes = codes[pstart:pstart + 8]
            for cstart in range(0, max(1, len(company_rows)), 12):
                chunk_companies = company_rows[cstart:cstart + 12]
                rows = [[source_id, item["name"], item["region"], *[
                    item["states"].get(code, "Нет записи") for code in chunk_codes
                ]] for source_id, item in chunk_companies]
                _pptx_table_pages(
                    presentation, "Матрица продуктов · компания × продукт",
                    ["ID", "Компания", "Регион", *[products[code] for code in chunk_codes]],
                    rows, widths=[1.2, 2.2, 1.4, *[1.1] * len(chunk_codes)], page_size=12,
                    note=f"Продукты {pstart + 1}–{pstart + len(chunk_codes)} из {len(codes)} · записи {cstart + 1}–{cstart + len(chunk_companies)} из {len(company_rows)}",
                )
                if not company_rows:
                    break
    if "product_intersections" in selected:
        rows = [[item.get("first_product"), item.get("second_product"), item.get("both_present"),
                 item.get("explicit_gap_count"), item.get("first_present_second_unknown"),
                 item.get("first_present_second_not_observed"), item.get("second_present_first_unknown"),
                 item.get("second_present_first_not_observed")]
                for item in values.get("product_intersections", [])]
        _pptx_table_pages(presentation, "Пересечения продуктов",
                          ["Продукт A", "Продукт B", "Оба есть", "Явный разрыв", "A есть · B неизвестен",
                           "A есть · B без записи", "B есть · A неизвестен", "B есть · A без записи"],
                          rows, widths=[2, 2, 1, 1.2, 1.6, 1.4, 1.6, 1.4], page_size=11,
                          note="«Нет записи» и «Статус не указан» не считаются отсутствием.")
    if "company_profile" in selected:
        fields = payload.get("company_fields", [])
        rows = [[item.get(field) for field in fields] for item in values.get("company_profile", [])]
        _pptx_table_pages(presentation, "Профили компаний",
                          [_COMPANY_FIELD_LABELS.get(field, field) for field in fields], rows,
                          page_size=10)
    if "manager_notes" in selected:
        notes = values.get("manager_notes", [])
        for index, note in enumerate(notes):
            pieces = _chunks(note.get("note") or "", 1100) or ["Заметка не содержит текста."]
            for part_index, piece in enumerate(pieces, 1):
                slide = _pptx_slide(presentation, f"Заметка КМ · {note.get('client_name')}", "Источник среза")
                _pptx_text(slide, 0.72, 1.35, 11.8, 0.3,
                           f"{note.get('source_client_id')} · {note.get('source_name')} · {note.get('as_of_date')} · часть {part_index}/{len(pieces)}",
                           size=8, color="718195")
                _pptx_rect(slide, 0.68, 1.82, 11.95, 4.85, "FFFFFF")
                _pptx_text(slide, 0.88, 2.02, 11.5, 4.42, piece, size=11, color="38556D")
    if "card_feedback" in selected:
        rows = [[item.get("client_name"), item.get("source_client_id"),
                 _FEEDBACK_LABELS.get(str(item.get("choice")), _text(item.get("choice"))),
                 item.get("reason"), item.get("created_at"), item.get("demo_role")]
                for item in values.get("card_feedback", [])]
        _pptx_table_pages(presentation, "Обратная связь по карточкам",
                          ["Компания", "ID", "Решение", "Комментарий", "Дата", "Роль"], rows,
                          widths=[2.5, 1.2, 1.7, 4.2, 1.7, 1.2], page_size=8)
    if "company_briefs" in selected:
        _pptx_company_briefs(presentation, payload)
    if "dms_counts" in selected:
        item = values.get("dms_counts") or {}
        rows = [[item.get("present"), item.get("absent"), item.get("disconnected"),
                 item.get("unknown"), item.get("not_observed"), item.get("known_count"), item.get("total_count")]]
        _pptx_table_pages(presentation, "Состояния ДМС",
                          ["Подключён", "Не подключён", "Отключён", "Статус не указан", "Нет записи", "Известных", "Всего"], rows)
    if "dms_share" in selected:
        _pptx_table_pages(presentation, "Доля ДМС среди известных состояний",
                          ["Показатель", "Доля"], [["Подключение", _percent(values.get("dms_share"))]],
                          widths=[5, 7])
    for field in ("bundle_summary", "denominators", "unknown_counts", "shares", "low_n", "suppression"):
        if field in selected:
            item = values.get(field)
            rows = _bundle_rows(field, item)
            _pptx_table_pages(presentation, _SECTION_LABELS.get(field, field), ["Показатель", "Значение"], rows,
                              widths=[4, 8])
    output = BytesIO()
    presentation.save(output)
    return output.getvalue()


def _excel_safe(value: Any) -> Any:
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True)
    if isinstance(value, str):
        value = value[:32767]
        if value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
    return value


def _render_xlsx(payload: dict[str, Any]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.chart import BarChart, Reference
    from openpyxl.formatting.rule import ColorScaleRule
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.worksheet.table import Table, TableStyleInfo
    from openpyxl.utils import get_column_letter

    values = _values(payload)
    selected = _selected(payload)
    workbook = Workbook()
    summary = workbook.active
    summary.title = "Обзор"
    summary.sheet_view.showGridLines = False
    summary.freeze_panes = "A5"
    summary.sheet_properties.pageSetUpPr.fitToPage = True
    summary.page_setup.orientation = "landscape"
    summary.page_setup.fitToWidth = 1
    summary.page_setup.fitToHeight = 1
    summary.print_title_rows = "1:4"
    summary.sheet_view.zoomScale = 90
    summary.merge_cells("A1:H1")
    summary["A1"] = _excel_safe(payload.get("title", "Отчёт по продуктам портфеля"))
    summary["A1"].font = Font(name="Aptos Display", size=21, bold=True, color="FFFFFF")
    summary["A1"].fill = PatternFill("solid", fgColor="173C5C")
    summary["A1"].alignment = Alignment(vertical="center")
    summary.row_dimensions[1].height = 38
    summary.merge_cells("A2:H2")
    summary["A2"] = "SYNTHETIC DATA · СИНТЕТИЧЕСКИЕ ДАННЫЕ · аналитическая выборка"
    summary["A2"].font = Font(name="Aptos", size=9, bold=True, color="1E765F")
    summary.row_dimensions[2].height = 20
    summary.merge_cells("A4:H4")
    summary["A4"] = "ПАСПОРТ ОТЧЁТА"
    summary["A4"].font = Font(name="Aptos", size=10, bold=True, color="FFFFFF")
    summary["A4"].fill = PatternFill("solid", fgColor="236C82")
    snapshot = payload.get("snapshot") or {}
    filters = payload.get("display_filters") or ["Все компании выбранного среза"]
    passport = [
        ("Дата среза", snapshot.get("snapshot_date")),
        ("Версия среза", snapshot.get("version")),
        ("Компаний в выборке", _company_count(payload)),
        ("Формат", "Excel · аналитическая книга"),
        ("Фильтры", " | ".join(str(item) for item in filters)),
        ("Разделы", " · ".join(_SECTION_LABELS.get(field, field) for field in selected)),
    ]
    for row_index, (label, value) in enumerate(passport, 5):
        summary.cell(row_index, 1, label)
        summary.cell(row_index, 1).font = Font(name="Aptos", size=9, bold=True, color="526B80")
        summary.merge_cells(start_row=row_index, start_column=2, end_row=row_index, end_column=8)
        cell = summary.cell(row_index, 2, _excel_safe(value))
        cell.font = Font(name="Aptos", size=9, color="233E56")
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        summary.row_dimensions[row_index].height = 28 if row_index >= 9 else 21
    kpi_header = 12
    summary.merge_cells(start_row=kpi_header, start_column=1, end_row=kpi_header, end_column=8)
    summary.cell(kpi_header, 1, "КЛЮЧЕВЫЕ ПОКАЗАТЕЛИ")
    summary.cell(kpi_header, 1).font = Font(name="Aptos", size=10, bold=True, color="FFFFFF")
    summary.cell(kpi_header, 1).fill = PatternFill("solid", fgColor="236C82")
    metrics = _summary_metrics(payload)
    for index, (label, value, note) in enumerate(metrics, kpi_header + 1):
        summary.cell(index, 1, label)
        summary.cell(index, 1).font = Font(name="Aptos", size=10, bold=True, color="1D5265")
        summary.cell(index, 2, _excel_safe(value))
        summary.cell(index, 2).font = Font(name="Aptos Display", size=14, bold=True, color="14765F")
        summary.merge_cells(start_row=index, start_column=3, end_row=index, end_column=8)
        summary.cell(index, 3, _excel_safe(note))
        summary.cell(index, 3).font = Font(name="Aptos", size=9, color="667B90")
        summary.cell(index, 3).alignment = Alignment(wrap_text=True)
        summary.row_dimensions[index].height = 27
    foot = kpi_header + len(metrics) + 2
    summary.merge_cells(start_row=foot, start_column=1, end_row=foot, end_column=8)
    summary.cell(foot, 1, "Правило чтения: «Статус не указан» и «Нет записи» — разные состояния; ни одно не доказывает отсутствие продукта.")
    summary.cell(foot, 1).font = Font(name="Aptos", size=9, italic=True, color="6A7E91")
    summary.cell(foot, 1).alignment = Alignment(wrap_text=True)
    summary.row_dimensions[foot].height = 30
    for col, width in {"A": 30, "B": 20, "C": 20, "D": 16, "E": 16, "F": 16, "G": 16, "H": 16}.items():
        summary.column_dimensions[col].width = width
    border = Border(bottom=Side(style="hair", color="DCE5EE"))
    for row in summary.iter_rows(min_row=4, max_row=foot, min_col=1, max_col=8):
        for cell in row:
            cell.border = border

    def add_sheet(name: str, table_name: str, title: str, subtitle: str, headers: list[str],
                  rows: list[list[Any]], widths: list[int] | None = None) -> Any:
        sheet = workbook.create_sheet(name[:31])
        sheet.sheet_view.showGridLines = False
        sheet.sheet_view.zoomScale = 85
        sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max(1, len(headers)))
        sheet.cell(1, 1, _excel_safe(title))
        sheet.cell(1, 1).font = Font(name="Aptos Display", size=17, bold=True, color="FFFFFF")
        sheet.cell(1, 1).fill = PatternFill("solid", fgColor="173C5C")
        sheet.cell(1, 1).alignment = Alignment(vertical="center")
        sheet.row_dimensions[1].height = 34
        sheet.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max(1, len(headers)))
        sheet.cell(2, 1, _excel_safe(subtitle or "SYNTHETIC DATA · СИНТЕТИЧЕСКИЕ ДАННЫЕ"))
        sheet.cell(2, 1).font = Font(name="Aptos", size=9, color="627990")
        sheet.row_dimensions[2].height = 22
        if not headers:
            headers = ["Значение"]
        header_row = 4
        for column, header in enumerate(headers, 1):
            cell = sheet.cell(header_row, column, _excel_safe(header))
            cell.font = Font(name="Aptos", size=9, bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="236C82")
            cell.alignment = Alignment(wrap_text=True, vertical="center")
        sheet.row_dimensions[header_row].height = 34
        if rows:
            for row in rows:
                sheet.append([_excel_safe(value) for value in row[:len(headers)]])
            table_ref = f"A{header_row}:{get_column_letter(len(headers))}{header_row + len(rows)}"
            table = Table(displayName=re.sub(r"[^A-Za-z0-9_]", "", table_name)[:200], ref=table_ref)
            table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True, showColumnStripes=False)
            sheet.add_table(table)
        else:
            sheet.cell(header_row + 1, 1, "Нет данных в выбранной выборке")
            sheet.cell(header_row + 1, 1).font = Font(name="Aptos", italic=True, color="75869A")
            if len(headers) > 1:
                sheet.merge_cells(start_row=header_row + 1, start_column=1, end_row=header_row + 1, end_column=len(headers))
        for column in range(1, len(headers) + 1):
            if widths and column <= len(widths):
                width = widths[column - 1]
            else:
                width = min(42, max(14, max((len(str(row[column - 1] or "")) for row in rows), default=14) * 0.9))
            sheet.column_dimensions[get_column_letter(column)].width = width
        for row_index in range(header_row + 1, header_row + len(rows) + 1):
            values_for_row = rows[row_index - header_row - 1]
            max_length = max((len(str(value or "")) for value in values_for_row), default=0)
            line_count = max((str(value or "").count("\n") + 1 for value in values_for_row), default=1)
            sheet.row_dimensions[row_index].height = min(120, max(24, line_count * 14, min(90, max_length / 2.0)))
            for cell in sheet[row_index]:
                cell.font = Font(name="Aptos", size=9, color="263F55")
                cell.alignment = Alignment(wrap_text=True, vertical="top")
        sheet.freeze_panes = f"A{header_row + 1}"
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_setup.orientation = "landscape"
        sheet.page_setup.fitToWidth = 1
        sheet.page_setup.fitToHeight = 0
        sheet.print_title_rows = f"1:{header_row}"
        sheet.auto_filter.ref = f"A{header_row}:{get_column_letter(len(headers))}{max(header_row + 1, header_row + len(rows))}"
        sheet.oddHeader.center.text = "&B" + _SECTION_LABELS.get(name, title)
        sheet.oddFooter.right.text = "Страница &P из &N"
        return sheet

    if "product_summary" in selected:
        items = _product_rows(payload)
        rows = [[item.get("product"), item.get("code"), item.get("kind"), item.get("category"), item.get("total"),
                 item.get("present"), item.get("absent"), item.get("disconnected"), item.get("unknown"),
                 item.get("not_observed"), item.get("known_count"), item.get("share")] for item in items]
        sheet = add_sheet("Сводка продуктов", "ProductSummary", "Сводка по продуктам",
                          "Состояния по выбранной выборке · доля подключения считается только среди известных статусов",
                          ["Продукт", "Код", "Тип", "Категория", "Всего", "Подключён", "Не подключён", "Отключён",
                           "Статус не указан", "Нет записи", "Известных", "Доля среди известных"],
                          rows, [30, 25, 16, 22, 12, 12, 16, 12, 17, 12, 14, 22])
        for row_index in range(5, 5 + len(rows)):
            sheet.cell(row_index, 12).number_format = "0.0%"
        if rows:
            chart = BarChart()
            chart.type = "bar"
            chart.style = 10
            chart.grouping = "stacked"
            chart.overlap = 100
            chart.title = "Состояния выбранных продуктов"
            chart.y_axis.title = "Продукт"
            chart.x_axis.title = "Компаний"
            chart.height = 7.2
            chart.width = 15.5
            data = Reference(sheet, min_col=6, max_col=10, min_row=4, max_row=4 + len(rows))
            categories = Reference(sheet, min_col=1, min_row=5, max_row=4 + len(rows))
            chart.add_data(data, titles_from_data=True)
            chart.set_categories(categories)
            for series, color in zip(chart.series, ("13866A", "D08A35", "B84D56", "8064A2", "9AA8B8")):
                series.graphicalProperties.solidFill = color
                series.graphicalProperties.line.solidFill = color
            sheet.add_chart(chart, "N4")
            sheet.conditional_formatting.add(
                f"L5:L{4 + len(rows)}",
                ColorScaleRule(start_type="num", start_value=0, start_color="F1D9D9",
                               mid_type="num", mid_value=0.5, mid_color="F8EDC7",
                               end_type="num", end_value=1, end_color="C9E8DA"),
            )

    if "distribution" in selected:
        rows = [[item.get("product"), item.get("group"), item.get("total"), item.get("present"), item.get("absent"),
                 item.get("disconnected"), item.get("unknown"), item.get("not_observed"), item.get("known_count"),
                 item.get("observed_share")] for item in values.get("distribution", [])]
        sheet = add_sheet("По группам", "CoverageByGroup", "Распределение по продуктам и группам",
                          "Группы строятся по региону; неизвестные состояния показаны отдельно",
                          ["Продукт", "Регион / группа", "Всего", "Подключён", "Не подключён", "Отключён",
                           "Статус не указан", "Нет записи", "Известных", "Доля среди известных"],
                          rows, [30, 26, 12, 12, 16, 12, 17, 12, 14, 22])
        for row_index in range(5, 5 + len(rows)):
            sheet.cell(row_index, 10).number_format = "0.0%"

    if "product_recommendations" in selected:
        rows = [[item.get("source_client_id"), item.get("company"), item.get("segment"), item.get("activity_type"),
                 item.get("product_name"), _status(item.get("current_state")), item.get("similar_group"),
                 item.get("similarity_percent"), item.get("support_count"), item.get("peer_count"),
                 ", ".join(item.get("shared_features") or []), ", ".join(item.get("peer_ids") or []),
                 item.get("reason"), item.get("qualification_question"), item.get("next_step")]
                for item in _recommendations(payload)]
        sheet = add_sheet("Для обсуждения", "ClientOpportunities", "Темы для обсуждения",
                          "Проверяемые гипотезы для разговора · это не подтверждённая потребность",
                          ["ID", "Компания", "Сегмент", "Деятельность", "Продукт", "Статус в срезе", "Похожая группа",
                           "Сходство, %", "Поддерживающих", "Сопоставимых", "Общие признаки", "Примеры ID",
                           "Основание", "Вопрос для проверки", "Следующий шаг"],
                          rows, [18, 34, 16, 24, 28, 20, 32, 15, 16, 15, 30, 32, 68, 55, 55])
        if rows:
            for row_index in range(5, 5 + len(rows)):
                cell = sheet.cell(row_index, 8)
                if cell.value is not None:
                    cell.number_format = '0"%"'

    if "recommendation_matrix" in selected:
        matrix = _expert_matrix(payload)
        families = [item for item in matrix.get("families", []) if isinstance(item, dict)]
        rows = _expert_matrix_rows(payload)
        sheet = add_sheet(
            "Экспертная матрица",
            "ExpertRecommendationMatrix",
            "Экспертная матрица значимости",
            f"{matrix.get('scale', '3 — высокая, 2 — средняя, 1 — низкая, 0 — несущественная')} · справочные веса",
            ["Параметр", *[str(item.get("label") or item.get("code")) for item in families]],
            rows,
            [32, *[20] * len(families)],
        )
        score_fills = {"3": "D9EEE6", "2": "E5EEF8", "1": "FFF1D8", "—": "F0F3F6"}
        for row_index in range(5, 5 + len(rows)):
            for column_index in range(2, 2 + len(families)):
                cell = sheet.cell(row_index, column_index)
                fill = score_fills.get(str(cell.value))
                if fill:
                    cell.fill = PatternFill("solid", fgColor=fill)

    if "product_states" in selected:
        names: dict[str, str] = {item["code"]: item["name"] for item in payload.get("product_columns", [])}
        companies: dict[str, dict[str, Any]] = {}
        for item in values.get("product_states", []):
            names.setdefault(item["product_code"], item.get("product", item["product_code"]))
            companies.setdefault(item["source_client_id"], {
                "name": item.get("company"), "region": item.get("region"), "states": {},
            })["states"][item["product_code"]] = _status(item.get("state"))
        codes = list(names)
        rows = [[source_id, company["name"], company["region"], *[
            company["states"].get(code, "Нет записи") for code in codes
        ]] for source_id, company in sorted(companies.items())]
        sheet = add_sheet("Матрица продуктов", "ProductStateMatrix", "Матрица статусов · компания × продукт",
                          "Состояния из выбранного среза; «Нет записи» не означает «Не подключён»",
                          ["ID компании", "Компания", "Регион", *[names[code] for code in codes]],
                          rows, [18, 38, 24, *[22] * len(codes)])
        for row_index in range(5, 5 + len(rows)):
            for col_index in range(4, 4 + len(codes)):
                cell = sheet.cell(row_index, col_index)
                state_color = {
                    "Подключён": "E0F1EA", "Не подключён": "FFF1DD", "Отключён": "F8E3E4",
                    "Статус не указан": "EEE8F5", "Нет записи": "EEF1F4",
                }.get(cell.value)
                if state_color:
                    cell.fill = PatternFill("solid", fgColor=state_color)

    if "product_intersections" in selected:
        rows = [[item.get("first_product"), item.get("second_product"), item.get("both_present"),
                 item.get("first_present_second_absent"), item.get("first_present_second_disconnected"),
                 item.get("second_present_first_absent"), item.get("second_present_first_disconnected"),
                 item.get("explicit_gap_count"), item.get("first_present_second_unknown"),
                 item.get("first_present_second_not_observed"), item.get("second_present_first_unknown"),
                 item.get("second_present_first_not_observed")]
                for item in values.get("product_intersections", [])]
        add_sheet("Пересечения", "ProductIntersections", "Пересечения продуктовых состояний",
                  "Явный разрыв считается по «Не подключён» и «Отключён»; неизвестные состояния отдельно",
                  ["Продукт A", "Продукт B", "Оба есть", "A есть · B не подключён", "A есть · B отключён",
                   "B есть · A не подключён", "B есть · A отключён", "Явные разрывы", "A есть · B неизвестен",
                   "A есть · B без записи", "B есть · A неизвестен", "B есть · A без записи"],
                  rows, [30, 30, 14, 22, 19, 22, 19, 17, 20, 18, 20, 18])

    if "company_profile" in selected:
        fields = payload.get("company_fields", [])
        rows = [[item.get(field) for field in fields] for item in values.get("company_profile", [])]
        add_sheet("Профили компаний", "CompanyProfiles", "Поля профиля компаний",
                  "Профиль выбранной выборки", [_COMPANY_FIELD_LABELS.get(field, field) for field in fields],
                  rows, [30 if field in {"client_name", "activity_type"} else 20 for field in fields])

    if "manager_notes" in selected:
        rows = [[item.get("client_name"), item.get("source_client_id"), item.get("note"), item.get("source_name"),
                 item.get("locator"), "Загруженный документ" if item.get("data_mode") == "upload" else "Данные среза",
                 item.get("as_of_date"), item.get("observed_at")]
                for item in values.get("manager_notes", [])]
        add_sheet("Заметки КМ", "SnapshotManagerNotes", "Заметки менеджера из среза",
                  "Только связанные подтверждённые фрагменты исходных данных",
                  ["Компания", "ID", "Заметка КМ", "Источник", "Локатор", "Тип источника", "Дата среза", "Зафиксировано"],
                  rows, [36, 18, 90, 30, 30, 24, 18, 28])

    if "card_feedback" in selected:
        rows = [[item.get("client_name"), item.get("source_client_id"),
                 _FEEDBACK_LABELS.get(str(item.get("choice")), _text(item.get("choice"))),
                 item.get("reason"), item.get("demo_role"), item.get("created_at")]
                for item in values.get("card_feedback", [])]
        add_sheet("Обратная связь", "CardFeedback", "Обратная связь по карточкам",
                  "Решение и комментарий пользователя по результату карточки",
                  ["Компания", "ID", "Решение", "Комментарий", "Роль", "Сохранено"],
                  rows, [36, 18, 28, 80, 20, 28])

    if "company_briefs" in selected:
        rows = []
        for item in values.get("company_briefs", []):
            rows.append([
                item.get("source_client_id"), item.get("company"), item.get("region"), item.get("segment"),
                item.get("activity_type"), item.get("employee_count"),
                "\n".join(f"{part.get('name')}: {_status(part.get('state'))}" for part in item.get("products", [])),
                "\n".join(f"{part.get('product_name')}: {part.get('reason')}\nУточнить: {part.get('qualification_question')}"
                          for part in item.get("recommendations", [])),
                "\n\n".join(str(note.get("note", "")) for note in item.get("manager_notes", [])),
                "\n".join(f"{fact.get('kind')}: {', '.join(_text(value) for value in fact.get('values', []))}"
                          for fact in item.get("facts", [])),
                "\n".join(f"{source.get('source_name')}: {source.get('locator') or 'локатор не указан'}"
                          for source in item.get("sources", [])),
                "\n".join(
                    f"{_FEEDBACK_LABELS.get(str(feedback_item.get('choice')), _text(feedback_item.get('choice')))}: "
                    f"{feedback_item.get('reason') or ''}"
                    for feedback_item in item.get("feedback", [])
                ),
                (item.get("agent_analysis") or {}).get("summary", "Анализ агента не сохранён."),
            ])
        add_sheet("Досье компаний", "CompanyBriefs", "Досье компаний",
                  "Профиль, продуктовые статусы, заметки КМ, факты, источники и вывод агента",
                  ["ID", "Компания", "Регион", "Сегмент", "Деятельность", "Численность", "Продукты в срезе",
                   "Темы для обсуждения", "Заметки КМ", "Подтверждённые факты", "Источники", "Обратная связь", "Вывод агента"],
                  rows, [18, 36, 24, 18, 30, 14, 52, 75, 85, 60, 55, 65, 75])

    if "dms_counts" in selected:
        item = values.get("dms_counts") or {}
        add_sheet("Состояния ДМС", "DmsCounts", "Состояния ДМС",
                  "Сводка по выбранной выборке",
                  ["Подключён", "Не подключён", "Отключён", "Статус не указан", "Нет записи", "Известных", "Всего"],
                  [[item.get("present"), item.get("absent"), item.get("disconnected"), item.get("unknown"),
                    item.get("not_observed"), item.get("known_count"), item.get("total_count")]], [18, 20, 16, 22, 14, 16, 14])
    if "dms_share" in selected:
        add_sheet("Доля ДМС", "DmsShare", "Доля ДМС среди известных состояний",
                  "Подключённые / (подключённые + не подключённые + отключённые)",
                  ["Доля"], [[values.get("dms_share")]], [22])
        workbook["Доля ДМС"]["A5"].number_format = "0.0%"

    for field in ("bundle_summary", "denominators", "unknown_counts", "shares", "low_n", "suppression"):
        if field not in selected:
            continue
        value = values.get(field)
        rows = _bundle_rows(field, value, percent_as_text=False)
        add_sheet(_SECTION_LABELS.get(field, field)[:31], re.sub(r"[^A-Za-z0-9_]", "", field.title()),
                  _SECTION_LABELS.get(field, field), "Сводка синтетического анализа",
                  ["Показатель", "Значение"], rows, [38, 80])
        if field == "shares":
            sheet = workbook[_SECTION_LABELS.get(field, field)[:31]]
            for row_index in range(5, 5 + len(rows)):
                sheet.cell(row_index, 2).number_format = "0.0%"

    output = BytesIO()
    workbook.save(output)
    return output.getvalue()
