"""Conditional gate that keeps experimental AI output separate from verified facts."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

_RU_NUMBER_WORDS = {
    1: "один",
    2: "два",
    3: "три",
    4: "четыре",
    5: "пять",
    6: "шесть",
    7: "семь",
    8: "восемь",
    9: "девять",
    10: "десять",
    11: "одиннадцать",
    12: "двенадцать",
    13: "тринадцать",
    14: "четырнадцать",
    15: "пятнадцать",
    16: "шестнадцать",
    17: "семнадцать",
    18: "восемнадцать",
    19: "девятнадцать",
    20: "двадцать",
}


def _value_is_present(value: str | int | float, excerpt: str, kind: str) -> bool:
    if str(value).casefold() in excerpt.casefold():
        return True
    number_word = _RU_NUMBER_WORDS.get(value) if kind == "employee_count" and isinstance(value, int) else None
    return bool(number_word and re.search(rf"\b{number_word}\b", excerpt.casefold()))


def _evaluation_passed(evaluation: Mapping[str, Any]) -> bool:
    baseline = evaluation.get("baseline")
    candidate = evaluation.get("candidate")
    if not isinstance(baseline, Mapping) or not isinstance(candidate, Mapping):
        return False
    try:
        complete = candidate.get("case_count", 0) > 0 and candidate.get("evaluated_case_count") == candidate.get("case_count")
        criterion = (
            candidate["completeness"] > baseline["completeness"]
            and candidate["attribution_accuracy"] >= baseline["attribution_accuracy"]
            and candidate["unsupported_claims"] == 0
            and complete
        )
        return evaluation.get("decision") == "accepted" and evaluation.get("criterion_presented") is True and criterion
    except (KeyError, TypeError):
        return False


def make_ai_card_result(
    *,
    evaluation: Mapping[str, Any],
    data_mode: str,
    model_version: str,
    claim: Mapping[str, Any],
    source_note: str,
) -> dict[str, Any] | None:
    """Return an explicitly unverified result only after the presented criterion passes."""
    if data_mode != "synthetic" or not _evaluation_passed(evaluation):
        return None
    if not isinstance(model_version, str) or not model_version.strip() or len(model_version) > 200:
        return None
    if not isinstance(claim, Mapping):
        return None
    kind, value, excerpt = claim.get("kind"), claim.get("value"), claim.get("excerpt")
    if not isinstance(kind, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,79}", kind):
        return None
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        return None
    if not isinstance(excerpt, str) or not excerpt or excerpt not in source_note:
        return None
    if not _value_is_present(value, excerpt, kind):
        return None
    return {
        "kind": kind,
        "value": value,
        "model_version": model_version.strip(),
        "exact_excerpt": excerpt,
        "evidence_status": "ai_unverified",
    }
