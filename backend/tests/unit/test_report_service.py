from types import SimpleNamespace

from app.services.report_service import _product_distribution


def test_product_distribution_keeps_unknown_and_missing_states_out_of_known_share():
    clients = [
        {"region": "Уральский", "product_states": {"NBS-DMS": {"state": "present"}}},
        {"region": "Уральский", "product_states": {"NBS-DMS": {"state": "absent"}}},
        {"region": "Уральский", "product_states": {"NBS-DMS": {"state": "unknown"}}},
        {"region": "Центральный", "product_states": {}},
    ]

    rows = _product_distribution(
        clients,
        ["NBS-DMS"],
        {"NBS-DMS": SimpleNamespace(name="ДМС")},
        group_by="region",
    )

    assert rows == [
        {
            "product_code": "NBS-DMS",
            "product": "ДМС",
            "group": "Уральский",
            "present": 1,
            "absent": 1,
            "disconnected": 0,
            "unknown": 1,
            "not_observed": 0,
            "total": 3,
            "known_count": 2,
            "unknown_count": 1,
            "not_observed_count": 0,
            "observed_share": 0.5,
        },
        {
            "product_code": "NBS-DMS",
            "product": "ДМС",
            "group": "Центральный",
            "present": 0,
            "absent": 0,
            "disconnected": 0,
            "unknown": 0,
            "not_observed": 1,
            "total": 1,
            "known_count": 0,
            "unknown_count": 0,
            "not_observed_count": 1,
            "observed_share": None,
        },
    ]
