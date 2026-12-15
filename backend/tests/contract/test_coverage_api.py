from datetime import date

from sqlalchemy import select

from app.persistence.models import (
    ClientProductState,
    ClientSnapshotProfile,
    DataSnapshot,
    Product,
    SystemEvent,
    SyntheticClient,
)
from app.services.synthetic_seed import generate_seed_package, load_seed_package


def load_demo(db_session):
    load_seed_package(db_session, generate_seed_package(seed=20261130))
    return db_session.scalar(
        select(DataSnapshot).where(DataSnapshot.snapshot_date == date(2026, 11, 30))
    )


def request_headers():
    return {"host": "127.0.0.1", "origin": "http://127.0.0.1:8000"}


def test_graph_returns_summary_legend_filters_and_hash(api_client, db_session):
    snapshot = load_demo(db_session)
    profile = db_session.scalar(
        select(ClientSnapshotProfile).where(ClientSnapshotProfile.snapshot_id == snapshot.snapshot_id)
    )

    response = api_client.get(
        "/api/v1/coverage/graph",
        params={
            "snapshot_id": str(snapshot.snapshot_id),
            "region": profile.region,
            "dms_state": "absent",
            "group_by": "region",
            "level": "clients",
        },
        headers=request_headers(),
    )

    assert response.status_code == 200
    body = response.json()
    assert {"nodes", "edges", "aggregates", "legend", "applied_filters", "filters_hash", "excluded_by_unknown", "truncated"} <= body.keys()
    assert body["applied_filters"]["regional_centers"] == [profile.region]
    assert len(body["filters_hash"]) == 64
    assert all(
        next(item["state"] for item in node["product_states"] if item["code"] == "NBS-DMS") == "absent"
        for node in body["nodes"] if node["type"] == "client"
    )
    assert all(edge["type"] != "uses_product" for edge in body["edges"])
    assert {item["state"] for item in body["legend"]} >= {"present", "absent", "disconnected", "unknown"}
    events = list(db_session.scalars(select(SystemEvent).where(SystemEvent.event_type == "coverage.run")))
    assert {item.phase for item in events} == {"started", "succeeded"}
    started = next(item for item in events if item.phase == "started")
    succeeded = next(item for item in events if item.phase == "succeeded")
    assert started.operation_id == succeeded.operation_id
    assert succeeded.previous_event_id == started.event_id
    assert all(item.parameters_json.get("filters_hash") in {None, body["filters_hash"]} for item in events)


def test_graph_search_filters_companies_case_insensitively_and_recomputes_summaries(api_client, db_session):
    snapshot = load_demo(db_session)
    response = api_client.get(
        "/api/v1/coverage/graph",
        params={
            "snapshot_id": str(snapshot.snapshot_id),
            "group_by": "regional_center",
            "level": "clients",
            "q": "синтетическая компания 01",
            "product_code": "NBS-DMS",
        },
        headers=request_headers(),
    )
    assert response.status_code == 200
    body = response.json()
    clients = [node for node in body["nodes"] if node["type"] == "client"]
    assert [node["source_client_id"] for node in clients] == ["DEMO-001"]
    assert all(item["total"] == 1 for item in body["product_summaries"])


def test_graph_sorts_companies_with_connected_products_first(api_client, db_session):
    snapshot = load_demo(db_session)
    response = api_client.get(
        "/api/v1/coverage/graph",
        params={
            "snapshot_id": str(snapshot.snapshot_id),
            "group_by": "regional_center",
            "level": "clients",
            "product_code": "NBS-DMS",
        },
        headers=request_headers(),
    )
    assert response.status_code == 200
    clients = [node for node in response.json()["nodes"] if node["type"] == "client"]
    counts = [node["connected_product_count"] for node in clients]
    assert counts == sorted(counts, reverse=True)
    has_products = [count > 0 for count in counts]
    assert has_products == sorted(has_products, reverse=True)


def test_client_search_matches_display_name_client_id_and_synthetic_inn(api_client, db_session):
    snapshot = load_demo(db_session)
    client = db_session.scalar(select(SyntheticClient).where(SyntheticClient.source_client_id == "DEMO-001"))

    by_id = api_client.get(
        "/api/v1/clients",
        params={"snapshot_id": str(snapshot.snapshot_id), "q": client.source_client_id},
        headers=request_headers(),
    )
    by_inn = api_client.get(
        "/api/v1/clients",
        params={"snapshot_id": str(snapshot.snapshot_id), "q": client.inn},
        headers=request_headers(),
    )
    by_name = api_client.get(
        "/api/v1/clients",
        params={"snapshot_id": str(snapshot.snapshot_id), "q": "Синтетическая компания 01"},
        headers=request_headers(),
    )

    assert by_id.status_code == by_inn.status_code == by_name.status_code == 200
    assert by_id.json()["items"][0]["source_client_id"] == "DEMO-001"
    assert by_inn.json()["items"][0]["source_client_id"] == "DEMO-001"
    assert by_name.json()["items"][0]["source_client_id"] == "DEMO-001"


def test_graph_above_two_thousand_nodes_returns_truncated_aggregates(api_client, db_session):
    snapshot = load_demo(db_session)
    template = db_session.scalar(
        select(ClientSnapshotProfile).where(ClientSnapshotProfile.snapshot_id == snapshot.snapshot_id)
    )
    dms = db_session.scalar(select(Product).where(Product.code == "NBS-DMS"))
    template_state = db_session.scalar(
        select(ClientProductState).where(
            ClientProductState.profile_id == template.profile_id,
            ClientProductState.product_id == dms.product_id,
        )
    )
    for index in range(13, 2012):
        client = SyntheticClient(source_client_id=f"DEMO-{index:03d}", inn=None)
        db_session.add(client)
        db_session.flush()
        profile = ClientSnapshotProfile(
            snapshot_id=snapshot.snapshot_id,
            client_id=client.client_id,
            display_name=f"Синтетическая компания {index:04d}",
            region=template.region,
            segment=template.segment,
            city=template.city,
            activity_type=template.activity_type,
            employee_count=template.employee_count,
            attributes_json={},
        )
        db_session.add(profile)
        db_session.flush()
        db_session.add(
            ClientProductState(
                profile_id=profile.profile_id,
                product_id=dms.product_id,
                is_present=template_state.is_present,
                connected_at=template_state.connected_at,
                disconnected_at=template_state.disconnected_at,
                data_mode="synthetic",
            )
        )
    db_session.flush()

    response = api_client.get(
        "/api/v1/coverage/graph",
        params={"snapshot_id": str(snapshot.snapshot_id), "level": "clients"},
        headers=request_headers(),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["truncated"] is True
    assert body["aggregated"] is True
    assert len([node for node in body["nodes"] if node["type"] == "client"]) == 0
    assert sum(item["total"] for item in body["aggregates"]) == 2011
