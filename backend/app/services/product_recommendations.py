"""Explainable product opportunities from explicit portfolio states and peer profiles.

A conversation topic needs observable support: the client has an explicit
``absent`` or ``disconnected`` state for the product, and at least one
comparable company (same segment or activity type) has the product connected.
When the client already has connected products, a comparable peer must also
share at least one connected product; for a profile without connected products
the comparison still works by segment and activity type. Unknown/missing states
are never treated as sales gaps.
"""

from typing import Any

from app.services.product_catalog import product_guide
from app.services.recommendation_framework import build_similar_groups


def recommend_products(
    client: dict[str, Any],
    peers: list[dict[str, Any]],
    selected_codes: list[str],
) -> list[dict[str, Any]]:
    """Return candidates with observable support; unknown/missing states are never sales gaps."""
    states = client["product_states"]
    present = {code for code in selected_codes if states.get(code, {}).get("state") == "present"}
    opportunities: list[dict[str, Any]] = []

    for code in selected_codes:
        current = states.get(code)
        if not current or current.get("state") not in {"absent", "disconnected"}:
            continue
        comparable: list[tuple[dict[str, Any], set[str]]] = []
        supporting: list[tuple[dict[str, Any], set[str]]] = []
        for peer in peers:
            if peer["client_id"] == client["client_id"]:
                continue
            same_segment = bool(client.get("segment") and client.get("segment") == peer.get("segment"))
            same_activity = bool(client.get("activity_type") and client.get("activity_type") == peer.get("activity_type"))
            if not (same_segment or same_activity):
                continue
            peer_present = {item for item in selected_codes if peer["product_states"].get(item, {}).get("state") == "present"}
            shared = present & peer_present
            if present and not shared:
                continue
            comparable.append((peer, shared))
            if peer["product_states"].get(code, {}).get("state") == "present":
                supporting.append((peer, shared))
        if not supporting:
            continue
        shared_codes = sorted(set().union(*(shared for _, shared in supporting)))
        shared_names = [states[item]["name"] for item in shared_codes]
        profile_basis = [label for label, field in (("сегмент", "segment"), ("вид деятельности", "activity_type")) if client.get(field)]
        groups = build_similar_groups(client, peers, code, limit=None)
        best_group = next((group for group in groups if group["present_count"] > 0), None)
        if best_group is not None:
            percent = best_group["similarity_percent"]
            group_counts = (
                f"продукт подключён у {best_group['present_count']} "
                f"из {best_group['comparable_count']} компаний группы"
            )
            if percent >= 50:
                group_prefix = f"Похожа на группу «{best_group['group_short']}» (сходство {percent}%): {group_counts}"
            else:
                group_prefix = f"В сопоставимой группе «{best_group['group_short']}» (сходство {percent}%) {group_counts}"
            if present:
                reason = f"{group_prefix}; с клиентом пересекается портфель: {', '.join(shared_names)}."
            else:
                reason = f"{group_prefix}; у клиента в срезе он не подключён."
        elif present:
            reason = (
                f"У {len(supporting)} из {len(comparable)} сопоставимых компаний продукт подключён; "
                f"с клиентом пересекается портфель: {', '.join(shared_names)}."
            )
        else:
            basis = " и ".join(profile_basis) if profile_basis else "профилю"
            reason = (
                f"У {len(supporting)} из {len(comparable)} сопоставимых компаний (по признаку «{basis}») "
                "продукт подключён; у клиента в срезе он не подключён."
            )
        opportunities.append({
            "product_code": code,
            "product_name": current["name"],
            "current_state": current["state"],
            "shared_products": shared_names,
            "peer_count": len(comparable),
            "support_count": len(supporting),
            "peer_ids": [peer["source_client_id"] for peer, _ in supporting[:5]],
            "similarity_percent": best_group["similarity_percent"] if best_group else None,
            "similar_group": best_group["group"] if best_group else None,
            "shared_features": best_group["shared_features"] if best_group else [],
            "reason": reason,
            "profile_basis": profile_basis,
            "next_step": "Проверить потребность и актуальность статуса с менеджером клиента.",
            "qualification_question": product_guide(code)[1],
        })
    opportunities.sort(key=lambda item: (-item["support_count"], -len(item["shared_products"]), item["product_name"]))
    return opportunities[:3]
