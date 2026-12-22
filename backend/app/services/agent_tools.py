"""Typed, read-only tools available to the company agent and Swagger preview routes."""

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.persistence.models import EvidenceCard
from app.services.coverage_service import select_coverage_clients
from app.services.product_catalog import load_product_catalog, product_guide
from app.services.product_recommendations import recommend_products
from app.services.recommendation_framework import (
    FAMILY_LABELS,
    build_similar_groups,
    product_family,
    recommendation_factors,
)


class ToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoArguments(ToolInput):
    pass


class ProductCodeInput(ToolInput):
    product_code: str = Field(pattern=r"^(BANK|NBS)-[A-Z0-9-]+$", description="Код продукта из каталога")


class FactSource(BaseModel):
    source_name: str | None = None
    locator: str | None = None
    excerpt: str | None = None
    as_of_date: str | None = None


class CompanyProfileOutput(BaseModel):
    company: str
    source_client_id: str
    profile: dict[str, Any]
    facts: list[dict[str, Any]]
    manager_notes: list[str] = Field(default_factory=list)
    verified_sources: list[FactSource]
    information_gaps: list[str]
    contradictions: list[dict[str, Any]]
    recommendations: list[dict[str, Any]] = Field(default_factory=list)
    recommendation_factors: dict[str, Any] = Field(default_factory=dict)


class CatalogProduct(BaseModel):
    code: str
    name: str
    kind: str
    category: str | None = None
    description: str
    client_state: Literal["present", "absent", "disconnected", "unknown", "not_observed"]
    connected_at: str | None = None
    disconnected_at: str | None = None
    expert_family: str | None = None


class ProductCatalogOutput(BaseModel):
    meaning: str
    catalog_size: int = 0
    products: list[CatalogProduct]


class PeerComparisonOutput(BaseModel):
    product_code: str
    comparable_count: int
    present_count: int
    examples: list[str]
    state_counts: dict[str, int] = Field(default_factory=dict)
    observed_count: int = 0
    similar_groups: list[dict[str, Any]] = Field(default_factory=list)
    similarity_note: str = ""
    note: str = ""


class PublicResult(BaseModel):
    title: str
    url: str
    snippet: str


class PublicSearchOutput(BaseModel):
    product_code: str
    status: Literal["found", "cached_official_source", "no_official_results", "search_unavailable"]
    results: list[PublicResult]
    note: str | None = None
    live_search_status: str | None = None


TOOL_CONTRACTS: dict[str, tuple[type[ToolInput], type[BaseModel], str]] = {
    "get_company_profile": (NoArguments, CompanyProfileOutput, "Профиль этой компании, подтверждённые факты, источники, пробелы, рассчитанные темы для обсуждения и recommendation_factors: какие параметры экспертной матрицы видны в профиле и заметке менеджера. Используй для вопросов о компании, отрасли и основаниях."),
    "get_product_catalog_and_states": (NoArguments, ProductCatalogOutput, "Все банковские и небанковские продукты банка как JSON с описаниями, семейством экспертной матрицы и отдельным состоянием у клиента. Каталог не означает подключение."),
    "compare_similar_companies": (ProductCodeInput, PeerComparisonOutput, "Для указанного продукта: сколько похожих компаний имеют запись о каждом состоянии, сколько подтверждённо подключены и какие similar_groups выделяются (сходство в %, общие признаки). not_observed и unknown не равны отсутствию."),
    "search_public_product": (ProductCodeInput, PublicSearchOutput, "Ищет официальную страницу продукта ПСБ. В сеть передаётся только название продукта, без данных компании. Может вернуть ранее проверенную ссылку."),
}


def tool_definitions() -> list[dict[str, Any]]:
    return [{"type": "function", "function": {"name": name, "description": description,
            "parameters": input_model.model_json_schema()}}
            for name, (input_model, _, description) in TOOL_CONTRACTS.items()]


def tool_catalog() -> list[dict[str, Any]]:
    return [{"name": name, "description": description, "input_schema": input_model.model_json_schema(),
             "output_schema": output_model.model_json_schema()}
            for name, (input_model, output_model, description) in TOOL_CONTRACTS.items()]


@dataclass
class AgentContext:
    session: Session
    card: EvidenceCard
    company: dict[str, Any]
    clients: list[dict[str, Any]]
    catalog: list[dict[str, Any]]

    @classmethod
    def load(cls, session: Session, card: EvidenceCard) -> "AgentContext":
        clients = select_coverage_clients(session, card.snapshot_id, filters={"product_codes": []}).clients
        company = next((item for item in clients if item["client_id"] == card.client_id), None)
        if company is None:
            raise ValueError("Компания не найдена в срезе")
        return cls(session, card, company, clients, list(load_product_catalog()))


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


@lru_cache(maxsize=1)
def _checked_public_sources() -> dict:
    path = Path(__file__).resolve().parents[3] / "data" / "products" / "v1" / "public_sources.json"
    return json.loads(path.read_text(encoding="utf-8"))["products"]


def _public_search(name: str, code: str) -> dict:
    url = "https://www.bing.com/search?format=rss&q=" + quote("site:psbank.ru " + name)
    try:
        request = Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; PSBProductResearch/1.0)"})
        with build_opener(_NoRedirect()).open(request, timeout=5) as response:
            data = response.read(120_001)
        if len(data) > 120_000:
            raise ValueError("search response too large")
        root = ElementTree.fromstring(data)
        items = []
        for item in root.findall("./channel/item"):
            link = item.findtext("link", "").strip()
            host = (urlsplit(link).hostname or "").lower()
            if host == "psbank.ru" or host.endswith(".psbank.ru"):
                items.append({"title": item.findtext("title", "")[:180], "url": link,
                              "snippet": item.findtext("description", "")[:500]})
            if len(items) == 3:
                break
        if items:
            return {"status": "found", "results": items}
        failure = "no_official_results"
    except Exception:
        failure = "search_unavailable"
    cached = _checked_public_sources().get(code, [])
    if cached:
        return {"status": "cached_official_source", "results": cached,
                "note": "Ссылки проверены ранее; актуальность условий не подтверждена сервером.", "live_search_status": failure}
    return {"status": failure, "results": [], "note": "Публичное описание не найдено или поиск недоступен."}


def execute_tool(context: AgentContext, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    if name not in TOOL_CONTRACTS:
        raise ValueError("Неизвестный инструмент")
    input_model, output_model, _ = TOOL_CONTRACTS[name]
    parsed = input_model.model_validate(arguments or {})
    payload = context.card.card_payload or {}
    company = context.company
    states = company.get("product_states", {})
    if name == "get_company_profile":
        notes = [
            str(value) for fact in payload.get("facts", []) if fact.get("kind") == "note"
            for value in fact.get("values", []) if value is not None
        ]
        if not notes:
            notes = [
                str(item.get("exact_excerpt")) for item in payload.get("verified_sources", [])
                if item.get("kind") == "note" and item.get("exact_excerpt")
            ]
        recommendations = payload.get("product_recommendations", [])[:12]
        if len(context.clients) > 1:
            recommendations = recommend_products(
                company, context.clients, [item["code"] for item in context.catalog]
            )[:12]
        result = {"company": company["display_name"], "source_client_id": company["source_client_id"],
                  "profile": payload.get("profile", {}),
                  "facts": [{"kind": fact.get("kind"), "values": fact.get("values", [])} for fact in payload.get("facts", [])],
                  "manager_notes": notes,
                  "verified_sources": [{"source_name": item.get("source_name"), "locator": item.get("locator"),
                                        "excerpt": item.get("exact_excerpt"), "as_of_date": item.get("as_of_date")}
                                       for item in payload.get("verified_sources", [])[:24]],
                  "information_gaps": payload.get("information_gaps", []),
                  "contradictions": payload.get("contradictions", []),
                  "recommendations": recommendations,
                  "recommendation_factors": recommendation_factors(payload.get("profile", {}), payload.get("facts", []), notes)}
    elif name == "get_product_catalog_and_states":
        result = {"meaning": "Каталог банка. Только client_state=present означает записанное подключение у компании.",
                  "catalog_size": len(context.catalog),
                  "products": [{"code": item["code"], "name": item["name"], "kind": item["kind"],
                                "category": item.get("category"), "description": product_guide(item["code"])[0],
                                "client_state": states.get(item["code"], {}).get("state", "not_observed"),
                                "connected_at": states.get(item["code"], {}).get("connected_at"),
                                "disconnected_at": states.get(item["code"], {}).get("disconnected_at"),
                                "expert_family": (FAMILY_LABELS.get(family) if (family := product_family(item["code"])) else None)}
                               for item in context.catalog]}
    else:
        code = parsed.product_code
        catalog_item = next((item for item in context.catalog if item["code"] == code), None)
        if catalog_item is None:
            raise ValueError("Продукта нет в каталоге")
        if name == "compare_similar_companies":
            peers = [
                item for item in context.clients
                if item["client_id"] != context.card.client_id and (
                    (company.get("segment") and item.get("segment") == company.get("segment"))
                    or (company.get("activity_type") and item.get("activity_type") == company.get("activity_type"))
                )
            ]
            state_counts = {state: 0 for state in ("present", "absent", "disconnected", "unknown", "not_observed")}
            present = []
            for item in peers:
                state = item.get("product_states", {}).get(code, {}).get("state", "not_observed")
                if state not in state_counts:
                    state = "unknown"
                state_counts[state] += 1
                if state == "present":
                    present.append(item)
            observed_count = len(peers) - state_counts["not_observed"]
            result = {"product_code": code, "comparable_count": len(peers), "present_count": len(present),
                      "examples": [item["source_client_id"] for item in present[:5]],
                      "state_counts": state_counts, "observed_count": observed_count,
                      "similar_groups": build_similar_groups(company, context.clients, code),
                      "similarity_note": "Сходство — расчётная эвристика по совпадению доступных параметров профиля с весами экспертной матрицы; это не вероятность и не статистическая модель.",
                      "note": "Учитываются записи текущего среза. not_observed и unknown не означают отсутствие продукта."}
        else:
            description = product_guide(code)[0]
            query = description if not description.startswith("Описание и условия") else catalog_item["name"]
            result = {"product_code": code, **_public_search(query, code)}
    return output_model.model_validate(result).model_dump(mode="json")
