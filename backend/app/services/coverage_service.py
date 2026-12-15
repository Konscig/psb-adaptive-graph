"""Synthetic DMS coverage aggregation with explicit unknown state handling."""

from collections import defaultdict
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.filters import (
    FilterValidationError,
    canonicalize_filters,
    filters_fingerprint,
)
from app.persistence.models import (
    ClientProductState,
    ClientSnapshotProfile,
    DataSnapshot,
    Product,
    SyntheticClient,
)

GROUP_FIELDS = {
    "region": "region",
    "regional_center": "region",
    "segment": "segment",
    "city": "city",
    "activity_type": "activity_type",
}
_FIELD_FILTERS = (
    ("regional_centers", "region"),
    ("cities", "city"),
    ("segments", "segment"),
    ("activity_types", "activity_type"),
)


class CoverageError(ValueError):
    """A coverage request references an invalid snapshot or data filter."""

    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


@dataclass(frozen=True)
class CoverageSelection:
    clients: list[dict[str, Any]]
    applied_filters: dict[str, Any]
    filters_hash: str
    excluded_by_unknown: dict[str, int]


def select_coverage_clients(
    session: Session,
    snapshot_id: UUID | str,
    *,
    filters: dict[str, Any] | None = None,
    group_by: str | None = None,
    group: str | None = None,
    allow_unavailable_filter_values: bool = False,
) -> CoverageSelection:
    """Load and filter synthetic profiles for a single immutable snapshot."""
    try:
        parsed_snapshot_id = UUID(str(snapshot_id))
    except (ValueError, TypeError, AttributeError) as exc:
        raise CoverageError("SNAPSHOT_NOT_FOUND", "Snapshot was not found", 404) from exc
    snapshot = session.get(DataSnapshot, parsed_snapshot_id)
    if snapshot is None:
        raise CoverageError("SNAPSHOT_NOT_FOUND", "Snapshot was not found", 404)
    if group_by is not None and group_by not in GROUP_FIELDS:
        raise FilterValidationError("INVALID_GROUP_BY", "Unsupported group_by value")

    canonical = canonicalize_filters(filters)
    raw_rows = _load_client_rows(session, parsed_snapshot_id)
    _validate_filter_values(
        session,
        raw_rows,
        canonical,
        allow_unavailable_values=allow_unavailable_filter_values,
    )
    context_filters = [
        (item["state"], _context_tokens_for_filter(session, item["product_id"]))
        for item in canonical.get("context_products", [])
    ]
    excluded_by_unknown: defaultdict[str, int] = defaultdict(int)
    selected: list[dict[str, Any]] = []
    include_unknown = canonical["match_unknown_attributes"]

    for row in raw_rows:
        matches = True
        for filter_field, profile_field in _FIELD_FILTERS:
            choices = canonical.get(filter_field, [])
            if not choices:
                continue
            value = row[profile_field]
            if value is None:
                if not include_unknown:
                    excluded_by_unknown[profile_field] += 1
                    matches = False
            elif value not in choices:
                matches = False

        if canonical.get("is_active") is not None:
            value = row["is_active"]
            if value is None:
                if not include_unknown:
                    excluded_by_unknown["is_active"] += 1
                    matches = False
            elif value is not canonical["is_active"]:
                matches = False

        states = canonical.get("dms_states", [])
        if states and row["dms_state"] not in states:
            if row["dms_state"] == "unknown" and not include_unknown:
                excluded_by_unknown["dms_state"] += 1
            matches = False

        bounds = canonical.get("employee_count")
        if bounds is not None:
            value = row["employee_count"]
            if value is None:
                if not include_unknown:
                    excluded_by_unknown["employee_count"] += 1
                    matches = False
            elif (bounds["min"] is not None and value < bounds["min"]) or (
                bounds["max"] is not None and value > bounds["max"]
            ):
                matches = False

        if context_filters:
            actual = row["bank_product_context"]
            if actual is None:
                if not include_unknown:
                    excluded_by_unknown["context_products"] += 1
                    matches = False
            else:
                any_context_match = any(
                    ("present" if tokens.intersection(actual) else "absent") == requested_state
                    for requested_state, tokens in context_filters
                )
                if not any_context_match:
                    matches = False

        if not matches:
            continue
        if group is not None:
            if group_by is None:
                raise FilterValidationError("INVALID_GROUP", "group requires group_by")
            group_field = GROUP_FIELDS[group_by]
            value = row[group_field]
            if group == "Не указано":
                if value not in (None, "", "Не указано"):
                    continue
            elif value != group:
                continue
        selected.append(row)

    return CoverageSelection(
        clients=selected,
        applied_filters=canonical,
        filters_hash=filters_fingerprint(canonical),
        excluded_by_unknown=dict(sorted(excluded_by_unknown.items())),
    )


def calculate_coverage(
    session: Session,
    snapshot_id: UUID | str,
    *,
    filters: dict[str, Any] | None = None,
    group_by: str | None = "region",
    group: str | None = None,
) -> dict[str, Any]:
    """Return exact group counts and observed share over known DMS states."""
    selection = select_coverage_clients(
        session,
        snapshot_id,
        filters=filters,
        group_by=group_by,
        group=group,
    )
    return {
        "aggregates": aggregate_clients(selection.clients, group_by=group_by),
        "applied_filters": selection.applied_filters,
        "filters_hash": selection.filters_hash,
        "excluded_by_unknown": selection.excluded_by_unknown,
    }


def aggregate_clients(clients: list[dict[str, Any]], *, group_by: str | None = "region") -> list[dict[str, Any]]:
    """Summarize matched clients by a descriptive profile field."""
    groups: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
    group_field = GROUP_FIELDS.get(group_by) if group_by is not None else None
    for row in clients:
        label = row.get(group_field) if group_field is not None else None
        groups[str(label) if label else "Не указано" if group_field else "Все клиенты"].append(row)

    aggregates = []
    for label, rows in sorted(groups.items()):
        counts = {state: sum(row["dms_state"] == state for row in rows)
                  for state in ("present", "absent", "disconnected", "unknown", "not_observed")}
        known_count = counts["present"] + counts["absent"] + counts["disconnected"]
        aggregates.append(
            {
                "group": label,
                **counts,
                "total": len(rows),
                "known_count": known_count,
                "unknown_count": counts["unknown"],
                "not_observed_count": counts["not_observed"],
                "observed_share": counts["present"] / known_count if known_count else None,
            }
        )

    return aggregates


def _load_client_rows(session: Session, snapshot_id: UUID) -> list[dict[str, Any]]:
    profiles = session.execute(
        select(ClientSnapshotProfile, SyntheticClient)
        .join(SyntheticClient, SyntheticClient.client_id == ClientSnapshotProfile.client_id)
        .where(ClientSnapshotProfile.snapshot_id == snapshot_id)
        .order_by(SyntheticClient.source_client_id)
    ).all()
    products = list(session.scalars(select(Product)))
    products_by_id = {product.product_id: product for product in products}
    state_by_profile: defaultdict[UUID, dict[str, dict[str, Any]]] = defaultdict(dict)
    states = session.execute(
        select(
            ClientProductState.profile_id,
            ClientProductState.product_id,
            ClientProductState.is_present,
            ClientProductState.connected_at,
            ClientProductState.disconnected_at,
        )
        .join(ClientSnapshotProfile, ClientSnapshotProfile.profile_id == ClientProductState.profile_id)
        .where(ClientSnapshotProfile.snapshot_id == snapshot_id)
    )
    for profile_id, product_id, is_present, connected_at, disconnected_at in states:
        product = products_by_id.get(product_id)
        if product is None:
            continue
        if disconnected_at is not None:
            state_name = "disconnected"
        elif is_present is None:
            state_name = "unknown"
        else:
            state_name = "present" if is_present else "absent"
        state_by_profile[profile_id][product.code] = {
            "code": product.code,
            "name": product.name,
            "kind": product.product_kind,
            "category": (product.metadata_json or {}).get("category"),
            "state": state_name,
            "connected_at": connected_at.isoformat() if connected_at else None,
            "disconnected_at": disconnected_at.isoformat() if disconnected_at else None,
        }

    rows = []
    for profile, client in profiles:
        product_states = state_by_profile.get(profile.profile_id, {}).copy()
        attributes = profile.attributes_json or {}
        context = attributes.get("bank_product_context")
        context_tokens = {str(token) for token in context} if isinstance(context, list) else set()
        for product in products:
            if product.product_kind != "bank" or product.code in product_states:
                continue
            aliases = (product.metadata_json or {}).get("context_aliases", [])
            tokens = {str(product.product_id), product.code, *(str(alias) for alias in aliases)}
            if product.code == "BANK-CONTEXT-SETTLEMENT":
                tokens.add("synthetic-settlement-account")
            if context_tokens.intersection(tokens):
                product_states[product.code] = {
                    "code": product.code,
                    "name": product.name,
                    "kind": product.product_kind,
                    "category": (product.metadata_json or {}).get("category"),
                    "state": "present",
                    "connected_at": None,
                    "disconnected_at": None,
                }
        dms_state = product_states.get("NBS-DMS", {}).get("state", "not_observed")
        rows.append(
            {
                "profile_id": profile.profile_id,
                "client_id": client.client_id,
                "source_client_id": client.source_client_id,
                "inn": client.inn,
                "display_name": profile.display_name,
                "region": profile.region,
                "segment": profile.segment,
                "city": profile.city,
                "activity_type": profile.activity_type,
                "employee_count": profile.employee_count,
                "is_active": attributes.get("is_active") if isinstance(attributes.get("is_active"), bool) else None,
                "bank_product_context": set(context) if isinstance(context, list) else None,
                "dms_state": dms_state,
                "dms_connected_at": product_states.get("NBS-DMS", {}).get("connected_at"),
                "dms_disconnected_at": product_states.get("NBS-DMS", {}).get("disconnected_at"),
                "product_states": product_states,
            }
        )
    return rows


def _validate_filter_values(
    session: Session,
    rows: list[dict[str, Any]],
    filters: dict[str, Any],
    *,
    allow_unavailable_values: bool = False,
) -> None:
    dimensions = (
        ("regional_centers", "region"),
        ("cities", "city"),
        ("segments", "segment"),
        ("activity_types", "activity_type"),
    )
    if not allow_unavailable_values:
        for filter_name, row_field in dimensions:
            available = {row[row_field] for row in rows if row[row_field] is not None}
            for value in filters.get(filter_name, []):
                if value not in available:
                    raise FilterValidationError("FILTER_VALUE_NOT_AVAILABLE", f"Unknown {row_field} filter value: {value}")
    for item in filters.get("context_products", []):
        if not _context_tokens_for_filter(session, item["product_id"]):
            raise FilterValidationError("CONTEXT_PRODUCT_NOT_BANK_PRODUCT", "The context filter must refer to a bank product")
    product_codes = filters.get("product_codes", [])
    if product_codes:
        available_codes = set(session.scalars(select(Product.code)))
        for code in product_codes:
            if code not in available_codes:
                raise FilterValidationError("PRODUCT_NOT_AVAILABLE", f"Unknown product code: {code}")


def _context_tokens_for_filter(session: Session, product_ref: str) -> set[str]:
    product = None
    try:
        product = session.get(Product, UUID(product_ref))
    except (ValueError, TypeError):
        pass
    if product is None:
        product = session.scalar(select(Product).where(Product.code == product_ref))
    if product is None or product.product_kind != "bank":
        return set()
    tokens = {str(product.product_id), product.code}
    metadata = product.metadata_json or {}
    aliases = metadata.get("context_aliases", [])
    if isinstance(aliases, list):
        tokens.update(str(alias) for alias in aliases)
    if product.code == "BANK-CONTEXT-SETTLEMENT":
        tokens.add("synthetic-settlement-account")
    return tokens
