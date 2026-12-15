"""Versioned deterministic employee-count extraction baseline."""

from __future__ import annotations

import re

RULES_VERSION = "employee-count-rules-v1"

_PATTERNS = (
    re.compile(r"численность\s*[—:-]?\s*(?P<value>\d+)\s*(?P<unit>сотрудник\w*|человек|чел\.)", re.IGNORECASE),
    re.compile(r"команда\s+из\s+(?P<value>\d+)\s+(?P<unit>человек\w*|специалист\w*)", re.IGNORECASE),
    re.compile(r"штат(?:\s+организации)?\s+(?:составляет\s+)?(?P<value>\d+)\s+(?P<unit>работник\w*|единиц\w*)", re.IGNORECASE),
    re.compile(r"(?P<value>\d+)\s+занятых\s+позиц\w*", re.IGNORECASE),
    re.compile(r"(?P<value>\d+)\s*(?P<unit>сотрудник\w*|человек|чел\.)", re.IGNORECASE),
)


def extract(note: str) -> list[dict[str, object]]:
    """Return employee-count facts with exact matching excerpts."""
    found: dict[tuple[str, int], dict[str, object]] = {}
    for pattern in _PATTERNS:
        for match in pattern.finditer(note):
            value = int(match.group("value"))
            excerpt = match.group(0).strip()
            found.setdefault(("employee_count", value), {
                "kind": "employee_count",
                "value": value,
                "excerpt": excerpt,
            })
    return list(found.values())
