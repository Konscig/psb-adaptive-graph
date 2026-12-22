from app.services.recommendation_framework import (
    MATRIX_PARAMETERS,
    build_similar_groups,
    expert_matrix_payload,
    matrix_score,
    priority_parameters,
    product_family,
    recommendation_factors,
    recommendation_matrix_prompt,
    similarity_percent,
)


def _person(
    client_id,
    *,
    activity="Машиностроение",
    segment="СБ",
    region="Санкт-Петербургский",
    city="Санкт-Петербург",
    employee_count=310,
    dms_state="absent",
):
    return {
        "client_id": client_id,
        "source_client_id": client_id.upper(),
        "activity_type": activity,
        "segment": segment,
        "region": region,
        "city": city,
        "employee_count": employee_count,
        "product_states": {"NBS-DMS": {"name": "ДМС", "state": dms_state}},
    }


def test_matrix_matches_client_scheme_and_maps_catalog_families():
    assert len(MATRIX_PARAMETERS) == 12
    assert matrix_score("Численность персонала", "dms") == 3
    assert matrix_score("Численность персонала", "acquiring") == 0
    assert matrix_score("Количество контрагентов", "rko") == 3
    assert matrix_score("Автопарк", "insurance") == 3
    assert matrix_score("ВЭД", "ved") == 3
    assert matrix_score("Торговые точки", "acquiring") == 3
    assert product_family("NBS-DMS") == "dms"
    assert product_family("NBS-NS") == "insurance"
    assert product_family("NBS-INS-11") == "insurance"
    assert product_family("BANK-CONTEXT-SETTLEMENT") == "rko"
    assert product_family("BANK-PAYROLL") == "payroll"
    assert product_family("BANK-CURRENCY-CONTROL") == "ved"
    assert product_family("BANK-TE") == "acquiring"
    assert product_family("BANK-GUARANTEE") is None
    assert [item["parameter"] for item in priority_parameters("NBS-DMS")[:4]] == [
        "Численность персонала", "ФОТ", "География бизнеса", "Рост численности",
    ]
    prompt = recommendation_matrix_prompt()
    assert "Автопарк" in prompt
    assert "Зарплатный проект" in prompt
    assert "3 — высокая" in prompt


def test_recommendation_factors_expose_parameters_from_profile_and_manager_note():
    profile = {
        "activity_type": "Машиностроение",
        "city": "Санкт-Петербург",
        "region": "Санкт-Петербургский",
        "employee_count": 310,
    }
    note = (
        "Встреча с HR-директором 14.10.2026: фактический штат 310 чел. (рост сборочного участка), "
        "имущество и автопарк в РЕСО. Корпоративный ДМС ранее не оформляли, готовы рассмотреть расчёт "
        "программы со стоматологией на Q1 2027."
    )
    factors = recommendation_factors(profile, [], [note])
    observed = {item["parameter"]: item["value"] for item in factors["observable_in_slice"]}
    assert observed["Отрасль"] == "Машиностроение"
    assert "Санкт-Петербург" in observed["География бизнеса"]
    assert observed["Численность персонала"] == "310"
    mentioned = {item["parameter"] for item in factors["mentioned_in_manager_note"]}
    assert {"Рост численности", "Автопарк", "Недвижимость и ОС", "Численность персонала"} <= mentioned
    assert {"ФОТ", "Выручка", "Платёжные обороты", "ВЭД", "Торговые точки", "Количество контрагентов"} <= set(
        factors["not_observed_in_slice"]
    )


def test_expert_matrix_payload_serializes_weights_and_company_signals():
    factors = {
        "observable_in_slice": [{"parameter": "Отрасль"}],
        "mentioned_in_manager_note": [{"parameter": "ФОТ"}],
    }

    matrix = expert_matrix_payload(factors)

    assert len(matrix["families"]) == 6
    assert len(matrix["parameters"]) == 12
    assert matrix["parameters"][0] == {
        "parameter": "Численность персонала",
        "scores": {"rko": 1, "dms": 3, "insurance": 2, "ved": 0, "acquiring": 0, "payroll": 3},
        "signals": [],
    }
    by_parameter = {item["parameter"]: item for item in matrix["parameters"]}
    assert by_parameter["Отрасль"]["signals"] == ["profile"]
    assert by_parameter["ФОТ"]["signals"] == ["manager_note"]


def test_expert_matrix_payload_can_limit_products_and_company_parameters():
    factors = {
        "observable_in_slice": [{"parameter": "Отрасль"}],
        "mentioned_in_manager_note": [{"parameter": "ФОТ"}],
    }

    matrix = expert_matrix_payload(
        factors,
        product_codes=["NBS-DMS", "BANK-TE"],
        only_signalled_parameters=True,
    )

    assert [family["code"] for family in matrix["families"]] == ["dms", "acquiring"]
    assert [item["parameter"] for item in matrix["parameters"]] == ["ФОТ", "Отрасль"]
    assert all(set(item["scores"]) == {"dms", "acquiring"} for item in matrix["parameters"])
    assert all(item["signals"] for item in matrix["parameters"])


def test_expert_matrix_payload_adds_proposed_products_without_replacing_family_columns():
    factors = {
        "mentioned_in_manager_note": [{"parameter": "Недвижимость и ОС"}],
    }

    matrix = expert_matrix_payload(
        factors,
        product_codes=["NBS-DMS", "NBS-NS"],
        product_columns=[
            {"code": "NBS-INS-11", "label": "Недвижимость"},
            {"code": "NBS-INS-11", "label": "Недвижимость"},
            {"code": "BANK-GUARANTEE", "label": "Банковская гарантия"},
        ],
        only_signalled_parameters=True,
    )

    assert [column["code"] for column in matrix["families"]] == [
        "dms", "insurance", "NBS-INS-11", "BANK-GUARANTEE",
    ]
    property_parameter = matrix["parameters"][0]
    assert property_parameter["parameter"] == "Недвижимость и ОС"
    assert property_parameter["scores"]["NBS-INS-11"] == 3
    assert property_parameter["scores"]["BANK-GUARANTEE"] is None


def test_growth_signal_requires_staff_context_in_the_same_clause():
    profile = {"activity_type": "АПК и переработка", "city": "Самара", "region": "Приволжский", "employee_count": 240}
    note = (
        "Заметка КМ от 03.11.2026: на зарплатном проекте в ПСБ обслуживаются 240 сотрудников; "
        "текущий прямой полис ДМС в АльфаСтраховании истекает в марте 2027, клиент недоволен ростом тарифа на 18%."
    )
    mentioned = {item["parameter"] for item in recommendation_factors(profile, [], [note])["mentioned_in_manager_note"]}
    assert "Рост численности" not in mentioned


def test_similarity_uses_matrix_weights_and_returns_shared_features():
    client = _person("a")
    twin = _person("b")
    percent, features = similarity_percent(client, twin, "NBS-DMS")
    assert percent == 100
    assert set(features) == {"отрасль", "география (город)", "численность", "сегмент"}

    other_city = _person("c", city="Екатеринбург", region="Уральский")
    region_percent, _ = similarity_percent(client, other_city, "NBS-DMS")
    assert region_percent < percent

    close_peer = _person("d", employee_count=300)
    small_peer = _person("e", employee_count=100)
    dms_close, _ = similarity_percent(client, close_peer, "NBS-DMS")
    dms_small, _ = similarity_percent(client, small_peer, "NBS-DMS")
    assert dms_close > dms_small
    acquiring_close, _ = similarity_percent(client, close_peer, "BANK-TE")
    acquiring_small, _ = similarity_percent(client, small_peer, "BANK-TE")
    assert acquiring_close == acquiring_small == 100


def test_similar_groups_report_group_similarity_shared_features_and_presence():
    client = _person("a")
    peers = [
        client,
        _person("b", employee_count=300, dms_state="present"),
        _person("c", employee_count=280),
        _person("d", activity="Энергетика", employee_count=500),
        _person("e", segment="КБ", city="Москва", region="Московский", employee_count=700, dms_state="present"),
    ]
    groups = build_similar_groups(client, peers, "NBS-DMS")
    assert groups
    top = groups[0]
    assert "отрасль Машиностроение" in top["group"]
    assert top["comparable_count"] == 2
    assert top["present_count"] == 1
    assert top["similarity_percent"] == 100
    assert top["example_client_ids"] == ["B"]
    assert {"отрасль", "география (город)", "численность", "сегмент"} <= set(top["shared_features"])
