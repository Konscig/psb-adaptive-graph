from app.services.product_recommendations import recommend_products


def _client(client_id, settlement, dms, *, segment="средний", activity="производство"):
    return {
        "client_id": client_id,
        "source_client_id": client_id,
        "segment": segment,
        "activity_type": activity,
        "product_states": {
            "BANK-CONTEXT-SETTLEMENT": {"name": "Расчётный счёт", "state": settlement},
            "NBS-DMS": {"name": "ДМС", "state": dms},
        },
    }


def test_recommends_explicitly_absent_product_when_comparable_peer_has_it():
    client = _client("A", "present", "absent")
    peer = _client("B", "present", "present")
    result = recommend_products(client, [client, peer], ["BANK-CONTEXT-SETTLEMENT", "NBS-DMS"])
    assert len(result) == 1
    assert result[0]["product_name"] == "ДМС"
    assert result[0]["support_count"] == 1
    assert result[0]["peer_ids"] == ["B"]
    assert result[0]["reason"].startswith("Похожа на группу")
    assert "сходство 100%" in result[0]["reason"]
    assert result[0]["similarity_percent"] == 100
    assert result[0]["similar_group"]
    assert set(result[0]["shared_features"]) == {"отрасль", "сегмент"}


def test_unknown_and_missing_status_are_not_sales_opportunities():
    peer = _client("B", "present", "present")
    for state in ("unknown", "not_observed"):
        client = _client("A", "present", state)
        assert recommend_products(client, [client, peer], ["BANK-CONTEXT-SETTLEMENT", "NBS-DMS"]) == []


def test_unrelated_peer_does_not_create_opportunity():
    client = _client("A", "present", "absent")
    peer = _client("B", "present", "present", segment="крупный", activity="торговля")
    assert recommend_products(client, [client, peer], ["BANK-CONTEXT-SETTLEMENT", "NBS-DMS"]) == []


def test_recommendation_without_connected_products_uses_profile_match():
    client = _client("A", "absent", "absent")
    peer = _client("B", "present", "present")
    result = recommend_products(client, [client, peer], ["BANK-CONTEXT-SETTLEMENT", "NBS-DMS"])
    assert {item["product_code"] for item in result} == {"BANK-CONTEXT-SETTLEMENT", "NBS-DMS"}
    assert all("не подключён" in item["reason"] for item in result)


def test_low_similarity_group_is_not_presented_as_a_close_match():
    client = _client("A", "present", "absent")
    client.update({"region": "Северный", "city": "Город-А", "employee_count": 100})
    peer = _client("B", "present", "present")
    peer.update({"region": "Южный", "city": "Город-Б", "employee_count": 900})
    result = recommend_products(client, [client, peer], ["BANK-CONTEXT-SETTLEMENT", "NBS-DMS"])
    assert len(result) == 1
    assert result[0]["similarity_percent"] < 50
    assert result[0]["reason"].startswith("В сопоставимой группе")
    assert "сходство" in result[0]["reason"]
