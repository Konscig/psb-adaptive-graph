"""Metrics and input isolation for offline synthetic-note extraction experiments."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

_CASE_KEYS = frozenset({"case_id", "data_mode", "note", "expected_facts"})
_FACT_KEYS = frozenset({"kind", "value", "excerpt"})
_CASE_ID = re.compile(r"^[a-z0-9-]{1,80}$")


def validate_case(case: Mapping[str, Any]) -> None:
    """Reject mixed-mode, private, or otherwise unexpected evaluation inputs."""
    if not isinstance(case, Mapping) or set(case) != _CASE_KEYS:
        raise ValueError("Evaluation cases must contain only case_id, data_mode, note, and expected_facts")
    if case["data_mode"] != "synthetic":
        raise ValueError("AI evaluation accepts synthetic cases only")
    if not isinstance(case["case_id"], str) or not _CASE_ID.fullmatch(case["case_id"]):
        raise ValueError("Evaluation case_id is invalid")
    if not isinstance(case["note"], str) or not case["note"].strip() or len(case["note"]) > 4000:
        raise ValueError("Evaluation note must contain 1 to 4000 characters")
    expected = case["expected_facts"]
    if not isinstance(expected, list):
        raise ValueError("expected_facts must be a list")
    for fact in expected:
        if not isinstance(fact, Mapping) or set(fact) != _FACT_KEYS:
            raise ValueError("Expected facts must contain only kind, value, and excerpt")
        if not isinstance(fact["kind"], str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,79}", fact["kind"]):
            raise ValueError("Expected fact kind is invalid")
        if not isinstance(fact["value"], (str, int, float)) or isinstance(fact["value"], bool):
            raise ValueError("Expected fact value must be a scalar")
        excerpt = fact["excerpt"]
        if not isinstance(excerpt, str) or not excerpt or excerpt not in case["note"]:
            raise ValueError("Expected excerpt must be present verbatim in its synthetic note")


def make_candidate_input(case: Mapping[str, Any]) -> dict[str, str]:
    """Return the minimal allowlisted model input; labels never reach the model."""
    validate_case(case)
    return {
        "case_id": case["case_id"],
        "data_mode": "synthetic",
        "note": case["note"],
    }


def _fact_key(fact: Mapping[str, Any]) -> tuple[str, str]:
    return str(fact.get("kind", "")).casefold(), str(fact.get("value", "")).strip().casefold()


def _score(cases: Sequence[Mapping[str, Any]], outputs: Mapping[str, Sequence[Mapping[str, Any]]]) -> dict[str, Any]:
    expected_total = 0
    correctly_extracted = 0
    extracted_total = 0
    attributable_total = 0
    unsupported = 0
    for case in cases:
        expected_facts = case["expected_facts"]
        expected_total += len(expected_facts)
        expected_by_key: dict[tuple[str, str], list[Mapping[str, Any]]] = {}
        for fact in expected_facts:
            expected_by_key.setdefault(_fact_key(fact), []).append(fact)
        seen_correct: set[tuple[str, str]] = set()
        predictions = outputs.get(case["case_id"], ())
        for prediction in predictions:
            if not isinstance(prediction, Mapping):
                unsupported += 1
                extracted_total += 1
                continue
            extracted_total += 1
            key = _fact_key(prediction)
            matching = expected_by_key.get(key, [])
            if matching:
                seen_correct.add(key)
            excerpt = prediction.get("excerpt")
            attributed = any(
                isinstance(excerpt, str)
                and excerpt == expected["excerpt"]
                and excerpt in case["note"]
                for expected in matching
            )
            if attributed:
                attributable_total += 1
            else:
                unsupported += 1
        correctly_extracted += len(seen_correct)

    return {
        "case_count": len(cases),
        "evaluated_case_count": sum(case["case_id"] in outputs for case in cases),
        "expected_facts": expected_total,
        "extracted_facts": extracted_total,
        "correctly_extracted_facts": correctly_extracted,
        "completeness": correctly_extracted / expected_total if expected_total else 1.0,
        "attributed_facts": attributable_total,
        "attribution_accuracy": attributable_total / extracted_total if extracted_total else 1.0,
        "unsupported_claims": unsupported,
    }


def compare_extractions(
    cases: Sequence[Mapping[str, Any]],
    baseline_outputs: Mapping[str, Sequence[Mapping[str, Any]]],
    candidate_outputs: Mapping[str, Sequence[Mapping[str, Any]]],
) -> dict[str, Any]:
    """Score a candidate against rules using the same independent synthetic cases."""
    if not cases:
        raise ValueError("The evaluation dataset must not be empty")
    identifiers: set[str] = set()
    for case in cases:
        validate_case(case)
        if case["case_id"] in identifiers:
            raise ValueError("Evaluation case identifiers must be unique")
        identifiers.add(case["case_id"])

    baseline = _score(cases, baseline_outputs)
    candidate = _score(cases, candidate_outputs)
    complete = (
        baseline["evaluated_case_count"] == len(cases)
        and candidate["evaluated_case_count"] == len(cases)
    )
    criterion = {
        "completeness_above_baseline": candidate["completeness"] > baseline["completeness"],
        "attribution_not_below_baseline": candidate["attribution_accuracy"] >= baseline["attribution_accuracy"],
        "zero_unsupported_claims": candidate["unsupported_claims"] == 0,
        "all_cases_completed": complete,
    }
    decision = "inconclusive" if not complete else "accepted" if all(criterion.values()) else "rejected"
    return {
        "baseline": baseline,
        "candidate": candidate,
        "criterion": criterion,
        "decision": decision,
    }
