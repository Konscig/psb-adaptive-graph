"""Bound graph payload size while preserving exact aggregate summaries."""

from typing import Any

MAX_GRAPH_NODES = 600
MAX_GRAPH_EDGES = 12_000


def aggregate_large_graph(graph: dict[str, Any], *, max_nodes: int = MAX_GRAPH_NODES) -> dict[str, Any]:
    """Replace detailed client nodes with group summaries when the graph is large."""
    if len(graph.get("nodes", [])) <= max_nodes and len(graph.get("edges", [])) <= MAX_GRAPH_EDGES:
        return {**graph, "truncated": False, "aggregated": False}

    nodes = graph.get("nodes", [])
    summary_nodes = [node for node in nodes if node.get("type") in {"group", "product", "bank_product"}]
    # A pathological number of distinct group labels should still produce a bounded response.
    if len(summary_nodes) > max_nodes:
        group_nodes = [node for node in summary_nodes if node.get("type") == "group"]
        other_nodes = [node for node in summary_nodes if node.get("type") != "group"]
        allowed_group_count = max(0, max_nodes - len(other_nodes) - 1)
        summarized_groups = group_nodes[:allowed_group_count]
        overflow_count = len(group_nodes) - len(summarized_groups)
        if overflow_count:
            summarized_groups.append(
                {
                    "id": "group:other",
                    "type": "group",
                    "label": "Другие группы",
                    "aggregated_group_count": overflow_count,
                }
            )
        summary_nodes = summarized_groups + other_nodes

    return {
        **graph,
        "nodes": summary_nodes,
        "edges": [],
        "truncated": True,
        "aggregated": True,
    }
