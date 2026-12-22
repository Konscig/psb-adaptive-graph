import json
from threading import Event
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.api.v1 import cards as cards_api
from app.services import agent_tools, company_agent


def _context(states=None):
    client = {"client_id": "client-1", "source_client_id": "DEMO-001", "display_name": "Компания",
              "segment": "средний", "activity_type": "торговля", "product_states": states or {}}
    card = SimpleNamespace(client_id="client-1", snapshot_id="snapshot-1",
                           card_payload={"snapshot_date": "2026-11-30", "facts": []})
    catalog = [{"code": "BANK-GUARANTEE", "name": "БГ", "kind": "bank", "category": "Банковские"},
               {"code": "NBS-DMS", "name": "ДМС", "kind": "nbs", "category": "Страхование"}]
    return SimpleNamespace(card=card, company=client, clients=[client], catalog=catalog)


def test_direct_status_does_not_turn_missing_record_into_absence(monkeypatch):
    context = _context()
    monkeypatch.setattr(company_agent.AgentContext, "load", lambda *args: context)
    monkeypatch.setattr(company_agent, "execute_tool", lambda *args: {"products": [1, 2]})
    monkeypatch.setattr(company_agent, "_completion", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("LLM must not decide factual status")))

    result = company_agent.run_company_agent(None, context.card, question="Подключена ли банковская гарантия?")

    assert "Записи о продукте нет" in result["summary"]
    assert "наличие и отсутствие не подтверждены" in result["summary"]
    assert result["model"] == "Данные среза"
    assert result["trace"][0]["tool"] == "get_product_catalog_and_states"


def test_company_agent_stops_when_its_generation_is_cancelled(monkeypatch):
    context = _context()
    monkeypatch.setattr(company_agent.AgentContext, "load", lambda *args: context)
    cancelled = Event()
    cancelled.set()

    with pytest.raises(company_agent.AgentCancelled):
        company_agent.run_company_agent(None, context.card, cancel_event=cancelled)


def test_generation_cancellation_is_race_safe_before_and_during_registration():
    card_id = uuid4()
    early_generation_id = uuid4()
    active_generation_id = uuid4()

    assert cards_api._request_generation_cancel(card_id, early_generation_id)
    early_event = cards_api._register_generation_event(card_id, early_generation_id)
    assert early_event.is_set()
    cards_api._finish_generation_event(card_id, early_generation_id, early_event)

    active_event = cards_api._register_generation_event(card_id, active_generation_id)
    assert cards_api._request_generation_cancel(card_id, active_generation_id)
    assert active_event.is_set()
    cards_api._finish_generation_event(card_id, active_generation_id, active_event)


def test_public_search_uses_labeled_official_cache_when_network_fails(monkeypatch):
    monkeypatch.setattr(agent_tools, "build_opener", lambda *args: (_ for _ in ()).throw(OSError("offline")))
    result = agent_tools._public_search("банковская гарантия", "BANK-GUARANTEE")
    assert result["status"] == "cached_official_source"
    assert result["live_search_status"] == "search_unavailable"
    assert result["results"][0]["url"].startswith("https://www.psbank.ru/")


def test_graph_records_model_selected_tool_and_validates_proposals(monkeypatch):
    context = _context(states={"NBS-DMS": {"state": "present"}, "BANK-GUARANTEE": {"state": "absent"}})
    context.card.card_payload["facts"] = [
        {"kind": "note", "values": ["Клиент уточнил потребность в банковской гарантии."], "evidence": []},
    ]
    monkeypatch.setattr(company_agent.AgentContext, "load", lambda *args: context)
    def fake_tool(_context, name, args):
        if name == "get_company_profile":
            return {"facts": [], "verified_sources": []}
        if name == "get_product_catalog_and_states":
            return {"products": [1, 2]}
        return {"present_count": 2, "comparable_count": 5}
    monkeypatch.setattr(company_agent, "execute_tool", fake_tool)
    calls = iter([
        {"role": "assistant", "content": None, "tool_calls": [{"id": "call-1", "function": {"name": "compare_similar_companies", "arguments": '{"product_code":"BANK-GUARANTEE"}'}}]},
        {"role": "assistant", "content": "Готово"},
    ])
    def fake_completion(messages, *, allow_tools=True, structured=False, available_tools=None):
        if structured:
            return {"content": json.dumps({"summary": "Обсудить обеспечение контрактов и проверить статус гарантии.",
                "proposals": [{"product_code": "NBS-DMS", "reason": "Уже подключённый продукт нельзя предложить повторно.", "question": "Есть ли потребность?"},
                              {"product_code": "BANK-GUARANTEE", "reason": "Торговый профиль может включать контракты с обеспечением.", "question": "Есть ли контракты с требованием гарантии?"}],
                "uncertainties": ["Контракты не подтверждены."]}, ensure_ascii=False)}
        return next(calls)
    monkeypatch.setattr(company_agent, "_completion", fake_completion)

    result = company_agent.run_company_agent(None, context.card)

    assert [item["product_code"] for item in result["proposals"]] == ["BANK-GUARANTEE"]
    assert any(step["tool"] == "compare_similar_companies" and step["initiator"] == "model" for step in result["trace"])
    assert {step["node"] for step in result["trace"]} >= {"prepare", "model", "tools", "finalize"}
    assert len(result["summary"]) <= 280


def test_finalize_does_not_retry_after_agent_unavailable(monkeypatch):
    context = _context()
    monkeypatch.setattr(company_agent.AgentContext, "load", lambda *args: context)
    monkeypatch.setattr(company_agent, "execute_tool", lambda *_: {"facts": [], "verified_sources": [], "products": []})
    calls = []

    def fake_completion(messages, *, allow_tools=True, structured=False, available_tools=None):
        calls.append((allow_tools, structured))
        if structured:
            raise company_agent.AgentUnavailable("provider is down")
        return {"role": "assistant", "content": "not json", "tool_calls": []}

    monkeypatch.setattr(company_agent, "_completion", fake_completion)
    result = company_agent.run_company_agent(None, context.card)
    assert result["status"] == "partial"
    assert sum(1 for allow_tools, structured in calls if structured and not allow_tools) == 1


def test_valid_first_model_json_skips_extra_completion(monkeypatch):
    context = _context()
    monkeypatch.setattr(company_agent.AgentContext, "load", lambda *args: context)
    monkeypatch.setattr(company_agent, "execute_tool", lambda *_: {"facts": [], "verified_sources": [], "products": []})
    calls = []

    def fake_completion(messages, **kwargs):
        calls.append(kwargs)
        return {"role": "assistant", "content": json.dumps({
            "summary": "В профиле нет подтверждённых сведений о лесоповале; деятельность нужно уточнить.",
            "proposals": [], "uncertainties": ["Вид деятельности не подтверждён."]}, ensure_ascii=False)}

    monkeypatch.setattr(company_agent, "_completion", fake_completion)
    result = company_agent.run_company_agent(None, context.card, question="Что известно о лесоповале?")

    assert result["status"] == "succeeded"
    assert len(calls) == 1
    assert result["trace"][-1]["node"] == "finalize"


def test_ungrounded_products_and_negative_note_mentions_are_filtered():
    context = _context(states={
        "NBS-DMS": {"state": "absent"},
        "NBS-NS": {"state": "absent"},
        "BANK-CONTEXT-SETTLEMENT": {"state": "not_observed"},
    })
    context.card.card_payload = {
        "snapshot_date": "2026-12-01",
        "facts": [{"kind": "note", "values": ["Корпоративный ДМС не оформляли, готовы обсудить. НС не приоритет."], "evidence": []}],
        "product_recommendations": [{"product_code": "NBS-NS"}],
    }
    draft = company_agent.AgentDraft(
        summary="По заметке менеджера компания готова обсудить ДМС; НС не приоритет.",
        proposals=[
            {"product_code": "NBS-NS", "reason": "НС не подключён, есть похожие компании.", "question": "Обсудить ли НС?"},
            {"product_code": "NBS-DMS", "reason": "По заметке компания готова обсудить ДМС.", "question": "Когда назначить расчёт ДМС?"},
            {"product_code": "BANK-CONTEXT-SETTLEMENT", "reason": "Базовый расчётный счёт.", "question": "Нужен ли расчётный счёт?"},
        ],
        uncertainties=[],
    )
    result = company_agent._normalise(context, draft, "succeeded", [], "analysis")
    assert [item["product_code"] for item in result["proposals"]] == ["NBS-DMS"]
    assert result["proposals"][0]["reason"].startswith("По заметке")


def test_grounded_note_candidate_is_added_when_model_omits_it():
    context = _context(states={"NBS-DMS": {"state": "absent"}, "NBS-NS": {"state": "absent"}})
    context.card.card_payload = {
        "snapshot_date": "2026-12-01",
        "facts": [{"kind": "note", "values": ["Корпоративный ДМС не оформляли, готовы рассмотреть расчёт на Q1 2027."], "evidence": []}],
        "product_recommendations": [],
    }
    draft = company_agent.AgentDraft(
        summary="Компания обсуждала только общие условия обслуживания.",
        proposals=[], uncertainties=[],
    )
    result = company_agent._normalise(context, draft, "succeeded", [], "analysis")
    assert [item["product_code"] for item in result["proposals"]] == ["NBS-DMS"]
    assert "по заметке менеджера" in result["proposals"][0]["reason"].lower()
    assert "2027" in result["proposals"][0]["reason"]
    assert "2027" not in result["summary"]


def test_summary_mentioning_unplanned_products_falls_back_to_facts_and_proposals():
    context = _context(states={"NBS-DMS": {"state": "absent"}})
    context.card.card_payload = {
        "snapshot_date": "2026-12-01",
        "facts": [
            {"kind": "city", "values": ["Москва"], "evidence": []},
            {"kind": "employee_count", "values": [310], "evidence": []},
            {"kind": "note", "values": ["Готовы рассмотреть расчёт ДМС."], "evidence": []},
        ],
        "product_recommendations": [],
    }
    draft = company_agent.AgentDraft(
        summary="Компания может быть заинтересована в расчётном счёте, лизинге и ДМС.",
        proposals=[], uncertainties=[],
    )
    result = company_agent._normalise(context, draft, "succeeded", [], "analysis")
    assert "расчётном счёте" not in result["summary"]
    assert "310" in result["summary"]
    assert "ДМС" in result["summary"]


def test_hallucinated_date_is_not_returned_in_summary():
    context = _context(states={"NBS-DMS": {"state": "present"}})
    context.card.card_payload = {
        "snapshot_date": "2026-12-01",
        "profile": {"city": "Москва"},
        "facts": [
            {"kind": "employee_count", "values": [410], "evidence": []},
            {"kind": "dms_connected_at", "values": ["2026-09-22"], "evidence": []},
        ],
        "verified_sources": [],
    }
    draft = company_agent.AgentDraft(
        summary="Компания подключила ДМС 2022-09-22 и рассматривает расширение пакета.",
        proposals=[], uncertainties=[],
    )
    result = company_agent._normalise(context, draft, "succeeded", [], "analysis")
    assert "2022" not in result["summary"]
    assert "410" in result["summary"]


def test_long_model_summary_is_bounded_before_validation():
    raw = json.dumps({"summary": "Подтверждённое наблюдение. " * 20, "proposals": [], "uncertainties": []}, ensure_ascii=False)
    draft = company_agent._read_draft(raw)
    assert len(draft.summary) <= 280
    assert draft.summary.endswith(".")


def test_confirmed_facts_have_human_labels_without_duplicate_statuses():
    context = _context()
    context.card.card_payload["facts"] = [
        {"kind": "client_name", "values": ["Компания"], "evidence": []},
        {"kind": "city", "values": ["Листоград"], "evidence": []},
        {"kind": "dms_state", "values": ["present"], "evidence": []},
        {"kind": "employee_count", "values": [143], "evidence": []},
        {"kind": "region", "values": ["Северный"], "evidence": []},
        {"kind": "note", "values": ["Готовы обсудить ДМС."], "evidence": []},
    ]
    facts, _ = company_agent._facts_and_sources(context, [])
    assert facts == [
        {"label": "Название компании", "value": "Компания", "source_ids": []},
        {"label": "Город", "value": "Листоград", "source_ids": []},
        {"label": "ДМС", "value": "подключён", "source_ids": []},
        {"label": "Численность сотрудников", "value": "143", "source_ids": []},
        {"label": "Регион", "value": "Северный", "source_ids": []},
        {"label": "Заметка менеджера", "value": "Готовы обсудить ДМС.", "source_ids": []},
    ]
    assert "нет записи о подключении" in company_agent._human_text("not_observed", context.catalog)


def test_product_mentions_respect_clause_scope_and_negation():
    from app.services.product_catalog import load_product_catalog
    catalog = list(load_product_catalog())

    assert company_agent._product_mentions(
        "Действующий корпоративный ДМС по итогам встречи не подтверждён.", catalog,
    )["NBS-DMS"] == "negative"
    assert company_agent._product_mentions("ДМС ранее не оформляли.", catalog)["NBS-DMS"] == "negative"
    assert company_agent._product_mentions("ДМС отсутствует.", catalog)["NBS-DMS"] == "negative"
    mixed = company_agent._product_mentions("ДМС не приоритет, НС интересно.", catalog)
    assert mixed["NBS-DMS"] == "negative" and mixed["NBS-NS"] == "positive"
    mixed = company_agent._product_mentions("ДМС интересно, НС нет.", catalog)
    assert mixed["NBS-DMS"] == "positive" and mixed["NBS-NS"] == "negative"
    intent = company_agent._product_mentions(
        "Корпоративный ДМС не оформляли, готовы рассмотреть расчёт на Q1 2027.", catalog,
    )
    assert intent["NBS-DMS"] == "positive"
    neutral = company_agent._product_mentions(
        "Все страховые договоры, включая прямой ДМС, сосредоточены в РЕСО.", catalog,
    )
    assert neutral["NBS-DMS"] == "unknown"


def test_human_text_removes_duplicate_state_parenthetical():
    from app.services.product_catalog import load_product_catalog
    catalog = list(load_product_catalog())
    assert company_agent._human_text("В срезе ДМС и НС не подключены (absent).", catalog) == "В срезе ДМС и НС не подключены."


def test_direct_status_handles_aliases_and_does_not_match_plain_asset_words():
    from app.services.product_catalog import load_product_catalog
    catalog = list(load_product_catalog())
    context = _context(states={"NBS-NS": {"state": "present"}, "BANK-PAYROLL": {"state": "absent"},
                               "BANK-CONTEXT-SETTLEMENT": {"state": "not_observed"}})
    context.catalog = catalog
    assert company_agent._direct_status(context, "Есть ли у компании НС?") is not None
    assert "НС" in company_agent._direct_status(context, "Есть ли у компании НС?")["summary"]
    assert company_agent._direct_status(context, "Какой статус у зарплатного проекта?") is not None
    assert company_agent._direct_status(context, "Есть ли расчётный счёт?") is not None
    assert company_agent._direct_status(context, "Есть ли РКО?") is not None
    assert company_agent._direct_status(context, "Есть ли у компании недвижимость?") is None


def test_profile_hypothesis_is_allowed_for_unobserved_product_with_caveat():
    context = _context(states={"NBS-DMS": {"state": "present"}, "NBS-NS": {"state": "present"}})
    context.card.card_payload = {
        "snapshot_date": "2026-12-01",
        "profile": {"activity_type": "торговля", "segment": "средний", "employee_count": 120},
        "facts": [], "product_recommendations": [],
    }
    draft = company_agent.AgentDraft(
        summary="Торговая компания; ДМС и НС подключены. Можно обсудить банковскую гарантию.",
        proposals=[
            {"product_code": "BANK-GUARANTEE",
             "reason": "Гипотеза по профилю: торговой компании с 120 сотрудниками могут быть нужны гарантии по контрактам.",
             "question": "Есть ли контракты с требованием обеспечения?"},
            {"product_code": "NBS-DMS", "reason": "Уже подключённый продукт.", "question": "Обсудить повторно?"},
        ],
        uncertainties=[],
    )
    result = company_agent._normalise(context, draft, "succeeded", [], "analysis")
    assert [item["product_code"] for item in result["proposals"]] == ["BANK-GUARANTEE"]
    assert result["proposals"][0]["client_state"] == "not_observed"
    assert "нет записи" in result["proposals"][0]["reason"].lower()


def test_model_unavailable_returns_partial_with_grounded_fallbacks(monkeypatch):
    context = _context(states={"NBS-DMS": {"state": "absent"}, "NBS-NS": {"state": "absent"}})
    context.card.card_payload = {
        "snapshot_date": "2026-12-01",
        "facts": [{"kind": "city", "values": ["Казань"], "evidence": []}],
        "product_recommendations": [{
            "product_code": "NBS-DMS",
            "reason": "У 3 из 5 похожих компаний продукт подключён.",
            "qualification_question": "Есть ли программа ДМС?",
        }],
    }
    monkeypatch.setattr(company_agent.AgentContext, "load", lambda *args: context)
    monkeypatch.setattr(company_agent, "execute_tool", lambda *_: {"facts": [], "verified_sources": [], "products": []})
    monkeypatch.setattr(company_agent, "_completion", lambda *args, **kwargs: (_ for _ in ()).throw(company_agent.AgentUnavailable("429")))
    result = company_agent.run_company_agent(None, context.card)
    assert result["status"] == "partial"
    assert result["model"] == "Данные среза (ИИ временно недоступен)"
    assert [item["product_code"] for item in result["proposals"]] == ["NBS-DMS"]
    assert "Казань" in result["summary"]
    assert any(step["status"] == "unavailable" for step in result["trace"])


def test_compare_does_not_match_missing_segment_or_activity():
    client = {"client_id": "client-1", "source_client_id": "DEMO-001", "display_name": "Компания",
              "segment": None, "activity_type": None, "product_states": {}}
    peer_segment = {"client_id": "client-2", "source_client_id": "DEMO-002", "segment": None,
                    "activity_type": "торговля", "product_states": {}}
    peer_activity = {"client_id": "client-3", "source_client_id": "DEMO-003", "segment": "СБ",
                     "activity_type": None, "product_states": {}}
    card = SimpleNamespace(client_id="client-1", snapshot_id="snapshot-1", card_payload={})
    context = SimpleNamespace(card=card, company=client, clients=[client, peer_segment, peer_activity],
                              catalog=[{"code": "BANK-GUARANTEE", "name": "БГ", "kind": "bank", "category": "Банковские"}])
    result = agent_tools.execute_tool(context, "compare_similar_companies", {"product_code": "BANK-GUARANTEE"})
    assert result["comparable_count"] == 0


def test_peer_comparison_exposes_state_breakdown_instead_of_treating_missing_as_absent():
    client = {"client_id": "client-1", "source_client_id": "DEMO-001", "display_name": "Компания",
              "segment": "СБ", "activity_type": "Машиностроение", "product_states": {}}
    peer_absent = {"client_id": "client-2", "source_client_id": "DEMO-002", "segment": "СБ",
                   "activity_type": "Энергетика", "product_states": {"BANK-GUARANTEE": {"state": "absent"}}}
    peer_missing = {"client_id": "client-3", "source_client_id": "DEMO-003", "segment": "СБ",
                    "activity_type": "Торговля", "product_states": {}}
    peer_present = {"client_id": "client-4", "source_client_id": "DEMO-004", "segment": "КБ",
                    "activity_type": "Машиностроение", "product_states": {"BANK-GUARANTEE": {"state": "present"}}}
    card = SimpleNamespace(client_id="client-1", snapshot_id="snapshot-1", card_payload={})
    context = SimpleNamespace(card=card, company=client, clients=[client, peer_absent, peer_missing, peer_present],
                              catalog=[{"code": "BANK-GUARANTEE", "name": "БГ", "kind": "bank", "category": "Банковские"}])
    result = agent_tools.execute_tool(context, "compare_similar_companies", {"product_code": "BANK-GUARANTEE"})
    assert result["comparable_count"] == 3
    assert result["present_count"] == 1
    assert result["state_counts"] == {"present": 1, "absent": 1, "disconnected": 0, "unknown": 0, "not_observed": 1}
    assert result["observed_count"] == 2
    assert "не означают отсутствие" in result["note"]
    assert result["similar_groups"]
    assert any(group["present_count"] == 1 for group in result["similar_groups"])
    assert "эвристика" in result["similarity_note"]


def test_company_profile_tool_exposes_matrix_factors_and_similar_recommendations():
    company = {
        "client_id": "client-1", "source_client_id": "DEMO-001", "display_name": "Компания",
        "segment": "СБ", "activity_type": "Машиностроение", "city": "Санкт-Петербург",
        "region": "Санкт-Петербургский", "employee_count": 310,
        "product_states": {"NBS-DMS": {"name": "ДМС", "state": "absent"}},
    }
    peer = {
        "client_id": "client-2", "source_client_id": "DEMO-002", "display_name": "Похожая",
        "segment": "СБ", "activity_type": "Машиностроение", "city": "Санкт-Петербург",
        "region": "Санкт-Петербургский", "employee_count": 300,
        "product_states": {"NBS-DMS": {"name": "ДМС", "state": "present"}},
    }
    card = SimpleNamespace(
        client_id="client-1", snapshot_id="snapshot-1",
        card_payload={
            "profile": {key: company[key] for key in ("activity_type", "city", "region", "employee_count")},
            "facts": [{"kind": "note", "values": ["Готовы рассмотреть ДМС; фактический штат 310 чел."]}],
            "product_recommendations": [],
        },
    )
    context = SimpleNamespace(
        card=card, company=company, clients=[company, peer],
        catalog=[{"code": "NBS-DMS", "name": "ДМС", "kind": "nbs", "category": "Страхование"}],
    )
    result = agent_tools.execute_tool(context, "get_company_profile", {})
    assert {item["parameter"] for item in result["recommendation_factors"]["observable_in_slice"]} >= {
        "Отрасль", "География бизнеса", "Численность персонала",
    }
    assert result["recommendations"][0]["similarity_percent"] == 100
    assert result["recommendations"][0]["reason"].startswith("Похожа на группу")


def test_catalog_tool_marks_expert_family():
    context = _context()
    context.catalog = [
        {"code": "NBS-DMS", "name": "ДМС", "kind": "nbs", "category": "Страхование"},
        {"code": "BANK-GUARANTEE", "name": "БГ", "kind": "bank", "category": "Банковские"},
    ]
    result = agent_tools.execute_tool(context, "get_product_catalog_and_states", {})
    assert {item["code"]: item["expert_family"] for item in result["products"]} == {
        "NBS-DMS": "ДМС",
        "BANK-GUARANTEE": None,
    }


def test_agent_prompt_contains_km_recommendation_system():
    guide = company_agent._RECOMMENDATION_GUIDE
    assert "КОМУ — ЧТО — ПОЧЕМУ" in guide
    assert "КТО ПОХОЖ НА ГРУППУ" in guide
    assert "Автопарк" in guide
    assert "Зарплатный проект" in guide
    assert "не выдумывай ФОТ" in guide
