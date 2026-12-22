"""Expert recommendation matrix and peer similarity helpers from KM materials.

The source workbook and matrix use two recommendation narratives:
* "КОМУ — ЧТО — ПОЧЕМУ" — a company-specific argument grounded in an
  observable parameter, fact or manager note;
* "КТО ПОХОЖ НА ГРУППУ КАКУЮ (СХОДСТВО СКОЛЬКО В %) — ПРЕДЛОЖИ ЧТО" —
  a peer-group argument with an explicit similarity estimate.

The matrix assigns 3 (high), 2 (medium), 1 (low) or 0 (insignificant) to
each parameter for six product families.  Similarity is a deterministic
heuristic over the profile fields available in the slice, weighted by the
same matrix; it is not a statistical probability.
"""

from __future__ import annotations

import re
from typing import Any

FAMILY_LABELS: dict[str, str] = {
    "rko": "РКО",
    "dms": "ДМС",
    "insurance": "Страхование",
    "ved": "ВЭД",
    "acquiring": "Эквайринг",
    "payroll": "Зарплатный проект",
}
FAMILY_ORDER: tuple[str, ...] = ("rko", "dms", "insurance", "ved", "acquiring", "payroll")
FAMILY_DESCRIPTIONS: dict[str, str] = {
    "rko": "расчётный счёт (основной)",
    "dms": "ДМС",
    "insurance": "НС и остальные страховые продукты",
    "ved": "валютный контроль, международный факторинг, таможенная карта, аккредитивы",
    "acquiring": "ТЭ, ИЭ, QR-оплата, ПСБ Бизнес пэй",
    "payroll": "Зарплатный проект",
}

_VED_CODES = frozenset({
    "BANK-CURRENCY-CONTROL",
    "BANK-FACTORING-INTERNATIONAL",
    "BANK-CUSTOMS-CARD",
    "BANK-LETTERS-OF-CREDIT",
})
_ACQUIRING_CODES = frozenset({
    "BANK-TE",
    "BANK-IE",
    "BANK-QR-PAYMENT",
    "BANK-PSB-BUSINESS-PAY",
})

# Matrix "Экспертная оценка значимости параметров для продуктовой рекомендации".
# 0 means "—" (несущественный параметр) in the source diagram.
EXPERT_MATRIX: tuple[tuple[str, dict[str, int]], ...] = (
    ("Численность персонала", {"rko": 1, "dms": 3, "insurance": 2, "ved": 0, "acquiring": 0, "payroll": 3}),
    ("ФОТ", {"rko": 2, "dms": 3, "insurance": 1, "ved": 0, "acquiring": 0, "payroll": 3}),
    ("Выручка", {"rko": 3, "dms": 2, "insurance": 2, "ved": 2, "acquiring": 3, "payroll": 2}),
    ("Платёжные обороты", {"rko": 3, "dms": 0, "insurance": 0, "ved": 2, "acquiring": 2, "payroll": 1}),
    ("ВЭД", {"rko": 2, "dms": 0, "insurance": 2, "ved": 3, "acquiring": 0, "payroll": 0}),
    ("Автопарк", {"rko": 0, "dms": 0, "insurance": 3, "ved": 0, "acquiring": 0, "payroll": 0}),
    ("Недвижимость и ОС", {"rko": 1, "dms": 0, "insurance": 3, "ved": 0, "acquiring": 0, "payroll": 0}),
    ("Торговые точки", {"rko": 2, "dms": 1, "insurance": 2, "ved": 0, "acquiring": 3, "payroll": 1}),
    ("География бизнеса", {"rko": 2, "dms": 3, "insurance": 2, "ved": 2, "acquiring": 2, "payroll": 2}),
    ("Рост численности", {"rko": 1, "dms": 3, "insurance": 1, "ved": 0, "acquiring": 0, "payroll": 3}),
    ("Отрасль", {"rko": 2, "dms": 2, "insurance": 3, "ved": 2, "acquiring": 3, "payroll": 2}),
    ("Количество контрагентов", {"rko": 3, "dms": 0, "insurance": 1, "ved": 2, "acquiring": 1, "payroll": 0}),
)
MATRIX_PARAMETERS: tuple[str, ...] = tuple(parameter for parameter, _ in EXPERT_MATRIX)
SCORE_LABELS: dict[int, str] = {3: "высокая", 2: "средняя", 1: "низкая", 0: "несущественная"}
_DEFAULT_WEIGHTS = {"Отрасль": 2, "География бизнеса": 2, "Численность персонала": 2}
_SEGMENT_WEIGHT = 1
_EMPLOYEE_SIMILARITY_THRESHOLD = 0.7


def product_family(code: str | None) -> str | None:
    if not code:
        return None
    if code == "NBS-DMS":
        return "dms"
    if code == "NBS-NS" or code.startswith("NBS-INS-"):
        return "insurance"
    if code == "BANK-CONTEXT-SETTLEMENT":
        return "rko"
    if code == "BANK-PAYROLL":
        return "payroll"
    if code in _VED_CODES:
        return "ved"
    if code in _ACQUIRING_CODES:
        return "acquiring"
    return None


def matrix_score(parameter: str, family: str | None) -> int:
    if not family:
        return 0
    for name, scores in EXPERT_MATRIX:
        if name == parameter:
            return scores.get(family, 0)
    raise KeyError(parameter)


def priority_parameters(code: str, *, min_score: int = 1) -> list[dict[str, Any]]:
    family = product_family(code)
    if not family:
        return []
    order = {parameter: index for index, parameter in enumerate(MATRIX_PARAMETERS)}
    items = [
        {"parameter": parameter, "significance": score, "level": SCORE_LABELS[score]}
        for parameter, scores in EXPERT_MATRIX
        if (score := scores[family]) >= min_score
    ]
    items.sort(key=lambda item: (-item["significance"], order[item["parameter"]]))
    return items


def expert_matrix_payload(
    factors: dict[str, Any] | None = None,
    *,
    product_codes: list[str] | None = None,
    product_columns: list[dict[str, str]] | None = None,
    only_signalled_parameters: bool = False,
) -> dict[str, Any]:
    """Serialize selected family weights and optional product-specific columns."""
    factors = factors or {}
    profile_parameters = {
        item.get("parameter")
        for item in factors.get("observable_in_slice") or []
        if isinstance(item, dict)
    }
    note_parameters = {
        item.get("parameter")
        for item in factors.get("mentioned_in_manager_note") or []
        if isinstance(item, dict)
    }
    if product_codes is None:
        selected_families = FAMILY_ORDER
    else:
        product_families = {product_family(code) for code in product_codes}
        selected_families = tuple(family for family in FAMILY_ORDER if family in product_families)
    columns: list[dict[str, Any]] = [
        {
            "code": family,
            "label": FAMILY_LABELS[family],
            "description": FAMILY_DESCRIPTIONS[family],
            "family_code": family,
        }
        for family in selected_families
    ]

    seen_product_codes: set[str] = set()
    for item in product_columns or []:
        code = str(item.get("code") or "").strip()
        if not code or code in seen_product_codes:
            continue
        seen_product_codes.add(code)
        family = product_family(code)
        columns.append({
            "code": code,
            "label": str(item.get("label") or (FAMILY_LABELS[family] if family else code)),
            "description": (
                f"Оценка по семейству «{FAMILY_LABELS[family]}»: {FAMILY_DESCRIPTIONS[family]}"
                if family else "Для этого продукта в экспертной матрице нет весов."
            ),
            "family_code": family,
        })

    parameters = []
    for parameter, scores in EXPERT_MATRIX:
        signals = [
            signal
            for signal, known_parameters in (
                ("profile", profile_parameters),
                ("manager_note", note_parameters),
            )
            if parameter in known_parameters
        ]
        if only_signalled_parameters and not signals:
            continue
        parameters.append({
            "parameter": parameter,
            "scores": {
                column["code"]: scores[column["family_code"]] if column["family_code"] else None
                for column in columns
            },
            "signals": signals,
        })

    return {
        "scale": "3 — высокая значимость, 2 — средняя, 1 — низкая, 0 — несущественная",
        "families": columns,
        "parameters": parameters,
    }


def recommendation_matrix_prompt() -> str:
    lines = [
        "Экспертная оценка значимости параметров для продуктовой рекомендации "
        "(3 — высокая, 2 — средняя, 1 — низкая, «—» — несущественная):",
        "Параметр | " + " | ".join(FAMILY_LABELS[family] for family in FAMILY_ORDER),
    ]
    for parameter, scores in EXPERT_MATRIX:
        lines.append(
            parameter + " | " + " | ".join(str(scores[family]) if scores[family] else "—" for family in FAMILY_ORDER)
        )
    lines.append(
        "Семейства продуктов: "
        + "; ".join(f"{FAMILY_LABELS[family]} — {FAMILY_DESCRIPTIONS[family]}" for family in FAMILY_ORDER)
        + "."
    )
    return "\n".join(lines)


_CLAUSE_BREAK = re.compile(r"(?<=[;!?])\s+|,\s+|\n+|(?<=\.)\s+(?=[А-ЯЁA-Z])")
_GROWTH = re.compile(
    r"(?<![а-яёa-z])(?:рост\w*|вырос\w*|увелич\w*|расшир\w*|сокращ\w*|снизил\w*|снижен\w*|реструктуриз\w*)(?![а-яёa-z])",
    re.IGNORECASE,
)
_STAFF = re.compile(
    r"(?<![а-яёa-z])(?:штат\w*|численност\w*|сотрудник\w*|персонал\w*|работник\w*|инженер\w*|специалист\w*)(?![а-яёa-z])",
    re.IGNORECASE,
)
_VED_ACTIVITY = re.compile(r"экспорт|импорт|внешнеэконом|валютн|таможен", re.IGNORECASE)
_NOTE_PARAMETER_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    "ФОТ": (
        re.compile(
            r"(?<![а-яёa-z])(?:фот|фонд\w*\s+оплат\w*\s+труда|фонд\w*\s+заработн\w*\s+плат\w*|зарплатн\w*\s+ведомост\w*)(?![а-яёa-z])",
            re.IGNORECASE,
        ),
    ),
    "Выручка": (re.compile(r"(?<![а-яёa-z])выручк\w*", re.IGNORECASE),),
    "Платёжные обороты": (
        re.compile(r"(?<![а-яёa-z])плат[её]жн\w*\s+оборот\w*", re.IGNORECASE),
        re.compile(
            r"(?<![а-яёa-z])(?:оборот\w*[^,.;]{0,30}сч[её]т\w*|сч[её]т\w*[^,.;]{0,30}оборот\w*)",
            re.IGNORECASE,
        ),
    ),
    "ВЭД": (
        re.compile(
            r"(?<![а-яёa-z])(?:вэд|внешнеэкономическ\w*|экспорт\w*|импорт\w*|валютн\w*|таможен\w*)(?![а-яёa-z])",
            re.IGNORECASE,
        ),
    ),
    "Автопарк": (
        re.compile(
            r"(?<![а-яёa-z])(?:автопарк\w*|автомобил\w*|ос[аa]го|спецтехник\w*|транспортн\w*\s+средств\w*)(?![а-яёa-z])",
            re.IGNORECASE,
        ),
    ),
    "Недвижимость и ОС": (
        re.compile(
            r"(?<![а-яёa-z])(?:недвижимост\w*|имуществ\w*|оборудован\w*|основн\w*\s+средств\w*|ос|помещен\w*|цех\w*|фабрик\w*)(?![а-яёa-z])",
            re.IGNORECASE,
        ),
    ),
    "Торговые точки": (
        re.compile(
            r"(?<![а-яёa-z])(?:торгов\w*\s+точк\w*|терминал\w*|магазин\w*|касс\w*|эквайринг\w*|торгов\w*\s+объект\w*)(?![а-яёa-z])",
            re.IGNORECASE,
        ),
    ),
    "Количество контрагентов": (
        re.compile(r"(?<![а-яёa-z])(?:контрагент\w*|поставщик\w*|покупател\w*)(?![а-яёa-z])", re.IGNORECASE),
    ),
    "Численность персонала": (
        re.compile(r"(?<![а-яёa-z])(?:штат\w*|численност\w*)[^,;.]{0,45}\d+", re.IGNORECASE),
        re.compile(r"(?<![а-яёa-z])\d+\s*(?:чел\.?|сотрудник\w*|работник\w*)", re.IGNORECASE),
    ),
}


def _split_clauses(text: str) -> list[str]:
    return [part.strip() for part in _CLAUSE_BREAK.split(text) if part and part.strip()]


def _clip(value: str, limit: int = 180) -> str:
    compact = " ".join(value.split()).strip(" ,;:")
    if len(compact) <= limit:
        return compact
    return compact[: limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:") + "…"


def _find_note_signals(notes: list[str]) -> list[dict[str, str]]:
    found: dict[str, list[str]] = {}
    for note in notes:
        if not note:
            continue
        for clause in _split_clauses(str(note)):
            for parameter, patterns in _NOTE_PARAMETER_PATTERNS.items():
                if found.get(parameter):
                    continue
                if any(pattern.search(clause) for pattern in patterns):
                    found.setdefault(parameter, []).append(_clip(clause))
            if not found.get("Рост численности") and _GROWTH.search(clause) and _STAFF.search(clause):
                found.setdefault("Рост численности", []).append(_clip(clause))
    ordered: list[dict[str, str]] = []
    for parameter in MATRIX_PARAMETERS:
        for excerpt in found.get(parameter, []):
            ordered.append({"parameter": parameter, "excerpt": excerpt, "source": "заметка менеджера"})
    return ordered


def recommendation_factors(
    profile: dict[str, Any] | None,
    facts: list[dict[str, Any]] | None,
    notes: list[str] | None,
) -> dict[str, Any]:
    profile = profile or {}
    facts = facts or []

    def fact_first(kind: str) -> Any:
        for fact in facts:
            if fact.get("kind") != kind:
                continue
            for value in fact.get("values") or []:
                if value not in (None, ""):
                    return value
        return None

    def profile_or_fact(key: str) -> Any:
        raw = profile.get(key)
        if raw in (None, ""):
            raw = fact_first(key)
        return raw

    observed: list[dict[str, str]] = []
    activity = profile_or_fact("activity_type")
    if activity not in (None, ""):
        observed.append({"parameter": "Отрасль", "value": str(activity), "source": "профиль среза"})
    city = profile_or_fact("city")
    region = profile_or_fact("region")
    geography = ", ".join(dict.fromkeys(str(value) for value in (city, region) if value not in (None, "")))
    if geography:
        observed.append({"parameter": "География бизнеса", "value": geography, "source": "профиль среза"})
    employee_count = profile_or_fact("employee_count")
    if employee_count not in (None, ""):
        observed.append({"parameter": "Численность персонала", "value": str(employee_count), "source": "профиль среза"})
    if activity not in (None, "") and _VED_ACTIVITY.search(str(activity)):
        observed.append({"parameter": "ВЭД", "value": str(activity), "source": "вид деятельности"})

    note_signals = _find_note_signals([str(note) for note in (notes or []) if note not in (None, "")])
    observed_parameters = {item["parameter"] for item in observed}
    note_parameters = {item["parameter"] for item in note_signals}
    missing = [
        parameter for parameter in MATRIX_PARAMETERS
        if parameter not in observed_parameters and parameter not in note_parameters
    ]
    return {
        "scale": "3 — высокая значимость, 2 — средняя, 1 — низкая, «—» — несущественная",
        "observable_in_slice": observed,
        "mentioned_in_manager_note": note_signals,
        "not_observed_in_slice": missing,
        "caution": "Отсутствие параметра в срезе не означает его отсутствия у компании; не выдумывай значение, уточняй в вопросе.",
    }


def _clean(value: Any) -> str | None:
    if value in (None, ""):
        return None
    text = " ".join(str(value).casefold().replace("ё", "е").split())
    return text or None


def _number(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parameter_weight(parameter: str, family: str | None) -> int:
    if family:
        return matrix_score(parameter, family)
    return _DEFAULT_WEIGHTS.get(parameter, 0)


def similarity_percent(
    client: dict[str, Any],
    peer: dict[str, Any],
    product_code: str | None = None,
) -> tuple[int, list[str]]:
    """Return (0..100, matched_feature_labels) for a client/peer pair.

    Weights come from the expert matrix for the product family; segment is a
    small auxiliary feature (weight 1) that is not part of the matrix.
    """
    family = product_family(product_code)
    total = 0.0
    matched = 0.0
    features: list[str] = []

    weight = _parameter_weight("Отрасль", family)
    client_activity, peer_activity = _clean(client.get("activity_type")), _clean(peer.get("activity_type"))
    if weight and client_activity and peer_activity:
        total += weight
        if client_activity == peer_activity:
            matched += weight
            features.append("отрасль")

    weight = _parameter_weight("География бизнеса", family)
    client_city, peer_city = _clean(client.get("city")), _clean(peer.get("city"))
    client_region, peer_region = _clean(client.get("region")), _clean(peer.get("region"))
    if weight and ((client_city and peer_city) or (client_region and peer_region)):
        total += weight
        if client_city and peer_city and client_city == peer_city:
            matched += weight
            features.append("география (город)")
        elif client_region and peer_region and client_region == peer_region:
            matched += weight * 0.5
            features.append("география (регион)")

    weight = _parameter_weight("Численность персонала", family)
    client_count, peer_count = _number(client.get("employee_count")), _number(peer.get("employee_count"))
    if weight and client_count is not None and peer_count is not None:
        total += weight
        same_count = client_count == peer_count or (
            client_count > 0
            and peer_count > 0
            and min(client_count, peer_count) / max(client_count, peer_count) >= _EMPLOYEE_SIMILARITY_THRESHOLD
        )
        if same_count:
            matched += weight
            features.append("численность")

    client_segment, peer_segment = _clean(client.get("segment")), _clean(peer.get("segment"))
    if client_segment and peer_segment:
        total += _SEGMENT_WEIGHT
        if client_segment == peer_segment:
            matched += _SEGMENT_WEIGHT
            features.append("сегмент")

    return (int(round(100 * matched / total)) if total > 0 else 0, features)


_FEATURE_ORDER = ("отрасль", "география (город)", "география (регион)", "численность", "сегмент")


def build_similar_groups(
    client: dict[str, Any],
    peers: list[dict[str, Any]],
    product_code: str,
    *,
    limit: int | None = 4,
) -> list[dict[str, Any]]:
    """Group comparable peers by matching profile traits and product state."""
    groups: dict[tuple[Any, ...], dict[str, Any]] = {}
    for peer in peers:
        if peer.get("client_id") == client.get("client_id"):
            continue
        same_segment = bool(_clean(client.get("segment")) and _clean(client.get("segment")) == _clean(peer.get("segment")))
        same_activity = bool(
            _clean(client.get("activity_type")) and _clean(client.get("activity_type")) == _clean(peer.get("activity_type"))
        )
        if not (same_segment or same_activity):
            continue
        percent, features = similarity_percent(client, peer, product_code)
        city_match = bool(_clean(client.get("city")) and _clean(client.get("city")) == _clean(peer.get("city")))
        region_match = bool(_clean(client.get("region")) and _clean(client.get("region")) == _clean(peer.get("region")))
        geo_type = "город" if city_match else "регион" if region_match else None
        geo_value = peer.get("city") if city_match else peer.get("region") if region_match else None
        key = (
            str(peer.get("segment")) if same_segment else None,
            str(peer.get("activity_type")) if same_activity else None,
            geo_type,
            str(geo_value) if geo_value not in (None, "") else None,
        )
        bucket = groups.get(key)
        if bucket is None:
            long_parts: list[str] = []
            short_parts: list[str] = []
            if same_segment and peer.get("segment") not in (None, ""):
                long_parts.append(f"сегмент {peer.get('segment')}")
                short_parts.append(str(peer.get("segment")))
            if same_activity and peer.get("activity_type") not in (None, ""):
                long_parts.append(f"отрасль {peer.get('activity_type')}")
                short_parts.append(str(peer.get("activity_type")))
            if geo_type and geo_value not in (None, ""):
                long_parts.append(f"{geo_type} {geo_value}")
                short_parts.append(str(geo_value))
            bucket = groups[key] = {
                "group": " · ".join(long_parts),
                "group_short": " · ".join(short_parts),
                "comparable_count": 0,
                "present_count": 0,
                "similarity_values": [],
                "feature_sets": [],
                "example_client_ids": [],
            }
        bucket["comparable_count"] += 1
        state = ((peer.get("product_states") or {}).get(product_code) or {}).get("state", "not_observed")
        if state == "present":
            bucket["present_count"] += 1
            if len(bucket["example_client_ids"]) < 5:
                bucket["example_client_ids"].append(peer.get("source_client_id") or str(peer.get("client_id")))
        bucket["similarity_values"].append(percent)
        bucket["feature_sets"].append(set(features))

    result: list[dict[str, Any]] = []
    for bucket in groups.values():
        common = set.intersection(*bucket["feature_sets"]) if bucket["feature_sets"] else set()
        values = bucket["similarity_values"]
        result.append({
            "group": bucket["group"],
            "group_short": bucket["group_short"],
            "comparable_count": bucket["comparable_count"],
            "present_count": bucket["present_count"],
            "similarity_percent": int(round(sum(values) / len(values))) if values else 0,
            "shared_features": [label for label in _FEATURE_ORDER if label in common],
            "example_client_ids": bucket["example_client_ids"],
        })
    result.sort(
        key=lambda item: (
            -item["present_count"],
            -item["similarity_percent"],
            -item["comparable_count"],
            item["group"],
        )
    )
    return result[:limit] if limit is not None else result
