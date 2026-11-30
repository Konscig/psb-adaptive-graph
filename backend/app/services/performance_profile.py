"""Reproducible in-memory profiling of synthetic coverage key actions."""

from datetime import UTC, datetime
import platform
import random
import sys
import time
from typing import Any

from app.domain.data_mode import is_valid_synthetic_inn
from app.services.coverage_service import aggregate_clients
from app.services.graph_aggregation import aggregate_large_graph

_REGIONS = tuple(f"Тестовый регион {index:02d}" for index in range(1, 13))
_STATES = ("present", "absent", "disconnected", "unknown")


def _synthetic_inn(index: int) -> str:
    first_nine = f"{index % 1_000_000_000:09d}"
    weights = (2, 4, 10, 3, 5, 9, 4, 6, 8)
    check_digit = (sum(int(digit) * weight for digit, weight in zip(first_nine, weights, strict=True)) % 11) % 10
    value = f"DEMO-{first_nine}{check_digit}"
    if not is_valid_synthetic_inn(value):
        raise AssertionError("Synthetic profile generated an invalid INN")
    return value


def _timed(action) -> tuple[Any, float]:
    started = time.perf_counter()
    result = action()
    return result, round((time.perf_counter() - started) * 1000, 3)


def generate_profile_rows(count: int, *, seed: int) -> list[dict[str, Any]]:
    """Build deterministic synthetic rows in the shape consumed by coverage aggregation."""
    rng = random.Random(seed)
    rows: list[dict[str, Any]] = []
    for index in range(1, count + 1):
        state = _STATES[(index - 1) % len(_STATES)]
        rows.append(
            {
                "client_id": f"profile-{index:09d}",
                "source_client_id": f"DEMO-{index:09d}",
                "inn": _synthetic_inn(index),
                "display_name": f"Синтетическая организация {index:09d}",
                "region": _REGIONS[(index - 1) % len(_REGIONS)],
                "segment": ("малый", "средний", "крупный")[(index - 1) % 3],
                "city": f"Тестовый город {(index - 1) % 48 + 1:02d}",
                "activity_type": f"Отрасль {(index - 1) % 9 + 1:02d}",
                "employee_count": 1 + rng.randrange(10_000),
                "is_active": True,
                "bank_product_context": ["synthetic-settlement-account"] if index % 2 else [],
                "dms_state": state,
            }
        )
    return rows


def _build_client_graph(rows: list[dict[str, Any]]) -> dict[str, Any]:
    aggregates = aggregate_clients(rows, group_by="region")
    group_nodes = {
        item["group"]: {
            "id": f"group:{index}",
            "type": "group",
            "label": item["group"],
            "total": item["total"],
        }
        for index, item in enumerate(aggregates)
    }
    dms_id = "product:NBS-DMS"
    nodes: list[dict[str, Any]] = list(group_nodes.values())
    nodes.append({"id": dms_id, "type": "product", "label": "ДМС"})
    edges: list[dict[str, str]] = []
    for row in rows:
        client_id = f"client:{row['source_client_id']}"
        nodes.append({"id": client_id, "type": "client", "dms_state": row["dms_state"]})
        edges.append({"source": client_id, "target": group_nodes[row["region"]]["id"], "type": "member_of"})
        if row["dms_state"] == "present":
            edges.append({"source": client_id, "target": dms_id, "type": "uses_product"})
    return {"nodes": nodes, "edges": edges, "aggregates": aggregates}


def profile_synthetic_sizes(sizes: list[int] | None = None, *, seed: int = 20261130) -> dict[str, Any]:
    """Measure deterministic in-memory key actions without setting performance gates."""
    sizes = sizes or [1_000, 10_000, 100_000]
    if not sizes or any(size < 1 for size in sizes):
        raise ValueError("Profile sizes must be positive integers")
    runs = []
    for count in sizes:
        rows, generation_ms = _timed(lambda: generate_profile_rows(count, seed=seed))
        aggregates, aggregate_ms = _timed(lambda: aggregate_clients(rows, group_by="region"))
        search_term = f"DEMO-{count:09d}"
        matches, search_ms = _timed(
            lambda: [
                {"source_client_id": row["source_client_id"], "display_name": row["display_name"]}
                for row in rows
                if search_term.casefold() in row["source_client_id"].casefold()
                or search_term.casefold() in row["display_name"].casefold()
            ]
        )
        graph, graph_build_ms = _timed(lambda: _build_client_graph(rows))
        bounded_graph, bounding_ms = _timed(lambda: aggregate_large_graph(graph))
        runs.append(
            {
                "client_count": count,
                "dms_state_counts": {
                    state: sum(row["dms_state"] == state for row in rows) for state in _STATES
                },
                "group_count": len(aggregates),
                "search_matches": len(matches),
                "key_action_timings_ms": {
                    "fixture_generation": generation_ms,
                    "coverage_aggregation": aggregate_ms,
                    "prepared_row_search": search_ms,
                    "client_graph_build": graph_build_ms,
                    "graph_payload_bounding": bounding_ms,
                },
                "graph_before_bounding": {
                    "node_count": len(graph["nodes"]),
                    "edge_count": len(graph["edges"]),
                },
                "graph_after_bounding": {
                    "node_count": len(bounded_graph["nodes"]),
                    "edge_count": len(bounded_graph["edges"]),
                    "aggregated": bounded_graph["aggregated"],
                },
            }
        )
    return {
        "profile_version": "1",
        "created_at": datetime.now(UTC).isoformat(),
        "seed": seed,
        "method": "in-memory deterministic synthetic rows; calls the application's aggregate_clients and aggregate_large_graph",
        "environment": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "processor": platform.processor() or "unknown",
            "machine": platform.machine(),
            "cpu_count": __import__("os").cpu_count(),
        },
        "thresholds": "No performance pass thresholds are defined except LCP p75 <= 2.5 seconds on the agreed demo machine.",
        "runs": runs,
    }
