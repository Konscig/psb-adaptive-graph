import json
from types import SimpleNamespace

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


def test_public_search_uses_labeled_official_cache_when_network_fails(monkeypatch):
    monkeypatch.setattr(agent_tools, "build_opener", lambda *args: (_ for _ in ()).throw(OSError("offline")))
    result = agent_tools._public_search("банковская гарантия", "BANK-GUARANTEE")
    assert result["status"] == "cached_official_source"
    assert result["live_search_status"] == "search_unavailable"
    assert result["results"][0]["url"].startswith("https://www.psbank.ru/")


def test_graph_records_model_selected_tool_and_validates_proposals(monkeypatch):
    context = _context(states={"NBS-DMS": {"state": "present"}})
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
    ]
    facts, _ = company_agent._facts_and_sources(context, [])
    assert facts == [
        {"label": "Город", "value": "Листоград", "source_ids": []},
        {"label": "Численность сотрудников", "value": "143", "source_ids": []},
    ]
    assert "нет записи о подключении" in company_agent._human_text("not_observed", context.catalog)
