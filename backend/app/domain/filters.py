"""Canonical filters shared by synthetic coverage and analysis flows."""

import hashlib
import json
from typing import Any


FILTER_FIELDS = {
    "regional_centers",
    "cities",
    "segments",
    "activity_types",
    "is_active",
    "dms_states",
    "context_products",
    "product_codes",
    "employee_count",
    "match_unknown_attributes",
}
_DMS_STATES = {"present", "absent", "disconnected", "unknown"}
_CONTEXT_STATES = {"present", "absent", "unknown"}


class FilterValidationError(ValueError):
    """A filter request is malformed or refers to an unavailable value."""

    def __init__(self, code: str, message: str, *, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


def canonicalize_filters(raw_filters: dict[str, Any] | None = None) -> dict[str, Any]:
    """Normalize filter shape, empty fields, ordering, and default behavior."""
    raw_filters = raw_filters or {}
    unknown = sorted(set(raw_filters) - FILTER_FIELDS)
    if unknown:
        raise FilterValidationError("INVALID_FILTERS", f"Unknown filter field: {unknown[0]}")

    result: dict[str, Any] = {}
    for field in ("regional_centers", "cities", "segments", "activity_types"):
        values = raw_filters.get(field) or []
        if not isinstance(values, list) or any(not isinstance(value, str) for value in values):
            raise FilterValidationError("INVALID_FILTERS", f"{field} must be a list of strings")
        normalized = sorted({value.strip() for value in values if value.strip()})
        if normalized:
            result[field] = normalized

    is_active = raw_filters.get("is_active")
    if is_active is not None:
        if not isinstance(is_active, bool):
            raise FilterValidationError("INVALID_FILTERS", "is_active must be a boolean or null")
        result["is_active"] = is_active

    dms_states = raw_filters.get("dms_states") or []
    if not isinstance(dms_states, list) or any(not isinstance(state, str) or state not in _DMS_STATES for state in dms_states):
        raise FilterValidationError("INVALID_FILTERS", "dms_states contains an unsupported state")
    if dms_states:
        result["dms_states"] = sorted(set(dms_states))

    context_products = raw_filters.get("context_products") or []
    if not isinstance(context_products, list):
        raise FilterValidationError("INVALID_FILTERS", "context_products must be a list")
    normalized_context: list[dict[str, str]] = []
    for item in context_products:
        if not isinstance(item, dict) or set(item) - {"product_id", "state"}:
            raise FilterValidationError("INVALID_FILTERS", "Each context product needs product_id and state")
        product_id, state = item.get("product_id"), item.get("state")
        if not isinstance(product_id, str) or not product_id.strip() or not isinstance(state, str) or state not in _CONTEXT_STATES:
            raise FilterValidationError("INVALID_FILTERS", "Context product or state is invalid")
        normalized_context.append({"product_id": product_id.strip(), "state": state})
    normalized_context = sorted(
        {json.dumps(item, sort_keys=True, ensure_ascii=False): item for item in normalized_context}.values(),
        key=lambda item: (item["product_id"], item["state"]),
    )
    if normalized_context:
        result["context_products"] = normalized_context

    product_codes = raw_filters.get("product_codes") or []
    if not isinstance(product_codes, list) or any(not isinstance(code, str) or not code.strip() for code in product_codes):
        raise FilterValidationError("INVALID_FILTERS", "product_codes must be a list of product codes")
    normalized_codes = sorted({code.strip() for code in product_codes})
    if normalized_codes:
        result["product_codes"] = normalized_codes

    employee_count = raw_filters.get("employee_count")
    if employee_count is not None:
        if not isinstance(employee_count, dict) or set(employee_count) - {"min", "max"}:
            raise FilterValidationError("INVALID_FILTERS", "employee_count must contain min and max")
        minimum, maximum = employee_count.get("min"), employee_count.get("max")
        for bound in (minimum, maximum):
            if bound is not None and (isinstance(bound, bool) or not isinstance(bound, int) or bound < 0):
                raise FilterValidationError("INVALID_FILTERS", "Employee count bounds must be non-negative integers")
        if minimum is not None and maximum is not None and minimum > maximum:
            raise FilterValidationError("INVALID_FILTERS", "employees_min cannot exceed employees_max")
        if minimum is not None or maximum is not None:
            result["employee_count"] = {"min": minimum, "max": maximum}

    include_unknown = raw_filters.get("match_unknown_attributes", False)
    if not isinstance(include_unknown, bool):
        raise FilterValidationError("INVALID_FILTERS", "match_unknown_attributes must be a boolean")
    result["match_unknown_attributes"] = include_unknown
    return result


def filters_fingerprint(filters: dict[str, Any]) -> str:
    canonical = json.dumps(filters, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
