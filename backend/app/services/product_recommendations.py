"""Explainable product opportunities from explicit portfolio states and peer profiles."""

from typing import Any
import json
import os
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from app.settings import settings
from app.services.product_catalog import product_guide


def recommend_products(
    client: dict[str, Any],
    peers: list[dict[str, Any]],
    selected_codes: list[str],
) -> list[dict[str, Any]]:
    """Return candidates with observable support; unknown/missing states are never sales gaps."""
    states = client["product_states"]
    present = {code for code in selected_codes if states.get(code, {}).get("state") == "present"}
    opportunities: list[dict[str, Any]] = []
    if not present:
        return opportunities

    for code in selected_codes:
        current = states.get(code)
        if not current or current.get("state") not in {"absent", "disconnected"}:
            continue
        comparable: list[tuple[dict[str, Any], set[str]]] = []
        for peer in peers:
            if peer["client_id"] == client["client_id"]:
                continue
            same_segment = bool(client.get("segment") and client.get("segment") == peer.get("segment"))
            same_activity = bool(client.get("activity_type") and client.get("activity_type") == peer.get("activity_type"))
            if not (same_segment or same_activity):
                continue
            peer_present = {item for item in selected_codes if peer["product_states"].get(item, {}).get("state") == "present"}
            shared = present & peer_present
            if shared:
                comparable.append((peer, shared))
        supporting = [(peer, shared) for peer, shared in comparable if peer["product_states"].get(code, {}).get("state") == "present"]
        if not supporting:
            continue
        shared_codes = sorted(set().union(*(shared for _, shared in supporting)))
        shared_names = [states[item]["name"] for item in shared_codes]
        profile_basis = [label for label, field in (("сегмент", "segment"), ("вид деятельности", "activity_type")) if client.get(field)]
        opportunities.append({
            "product_code": code,
            "product_name": current["name"],
            "current_state": current["state"],
            "shared_products": shared_names,
            "peer_count": len(comparable),
            "support_count": len(supporting),
            "peer_ids": [peer["source_client_id"] for peer, _ in supporting[:5]],
            "reason": (
                f"У {len(supporting)} из {len(comparable)} сопоставимых компаний продукт подключён; "
                f"с клиентом пересекается портфель: {', '.join(shared_names)}."
            ),
            "profile_basis": profile_basis,
            "next_step": "Проверить потребность и актуальность статуса с менеджером клиента.",
            "qualification_question": product_guide(code)[1],
        })
    opportunities.sort(key=lambda item: (-item["support_count"], -len(item["shared_products"]), item["product_name"]))
    return opportunities[:3]


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def model_hypotheses(items: list[dict[str, Any]]) -> dict[tuple[str, str], str]:
    """Ask configured GigaChat for a short discovery question, never for a product decision."""
    key = os.environ.get("LLM_API_KEY", "").strip()
    endpoint = settings.document_llm_endpoint.strip()
    if not settings.document_llm_enabled or not key or urlsplit(endpoint).scheme != "https" or not items:
        return {}
    shortlist = items[:24]
    body = json.dumps({
        "model": settings.document_llm_model,
        "temperature": 0,
        "max_tokens": 1800,
        "messages": [
            {"role": "system", "content": "Ты помогаешь менеджеру подготовить уточняющий вопрос о продукте. Вход — синтетические данные. Не утверждай, что клиенту нужен продукт. Не выдумывай факты, требования или свойства продукта. Для каждого item верни JSON {\"items\":[{\"client_id\":\"...\",\"product_code\":\"...\",\"question\":\"короткий конкретный вопрос клиенту\"}]}. Только JSON."},
            {"role": "user", "content": json.dumps(shortlist, ensure_ascii=False)},
        ],
    }, ensure_ascii=False).encode("utf-8")
    try:
        request = Request(endpoint, data=body, method="POST", headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        with build_opener(_NoRedirect()).open(request, timeout=20) as response:
            data = response.read(64_001)
        if len(data) > 64_000:
            return {}
        message = json.loads(data)["choices"][0]["message"]["content"].strip()
        if message.startswith("```json") and message.endswith("```"):
            message = message[7:-3].strip()
        parsed = json.loads(message)
        allowed = {(item["client_id"], item["product_code"]) for item in shortlist}
        return {
            (item["client_id"], item["product_code"]): item["question"].strip()
            for item in parsed.get("items", [])
            if (item.get("client_id"), item.get("product_code")) in allowed
            and isinstance(item.get("question"), str) and 10 <= len(item["question"]) <= 240
        }
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return {}
