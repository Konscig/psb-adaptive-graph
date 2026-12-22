from datetime import date
from uuid import UUID, uuid4

from sqlalchemy import select

from app.persistence.models import CardFeedback, DataSnapshot, EvidenceCard, SystemEvent
from app.services.synthetic_seed import generate_seed_package, load_seed_package


def load_latest_snapshot(db_session):
    load_seed_package(db_session, generate_seed_package(seed=20261130))
    return db_session.scalar(
        select(DataSnapshot).where(DataSnapshot.snapshot_date == date(2026, 11, 30))
    )


def local_headers():
    return {"host": "127.0.0.1", "origin": "http://127.0.0.1:8000"}


def test_card_run_detail_and_feedback_preserve_facts(api_client, db_session):
    snapshot = load_latest_snapshot(db_session)
    run_response = api_client.post(
        "/api/v1/card-runs",
        headers={**local_headers(), "Content-Type": "application/json"},
        json={"snapshot_id": str(snapshot.snapshot_id), "filters": {}, "rules_version": "1"},
    )

    assert run_response.status_code == 201
    run = run_response.json()
    card_summary = next(card for card in run["cards"] if card["source_client_id"] == "DEMO-001")
    detail_response = api_client.get(f"/api/v1/cards/{card_summary['card_id']}", headers=local_headers())
    assert detail_response.status_code == 200
    before = detail_response.json()

    missing_reason = api_client.post(
        f"/api/v1/cards/{card_summary['card_id']}/feedback",
        headers={**local_headers(), "Content-Type": "application/json"},
        json={"choice": "accepted", "reason": "   ", "demo_role": "analysis"},
    )
    assert missing_reason.status_code == 422
    assert list(db_session.scalars(select(CardFeedback))) == []

    response = api_client.post(
        f"/api/v1/cards/{card_summary['card_id']}/feedback",
        headers={**local_headers(), "Content-Type": "application/json"},
        json={"choice": "postponed", "reason": "Проверю источник с клиентом", "demo_role": "analysis"},
    )
    after = api_client.get(f"/api/v1/cards/{card_summary['card_id']}", headers=local_headers()).json()

    assert response.status_code == 201
    assert response.json()["choice"] == "postponed"
    assert response.json()["reason"] == "Проверю источник с клиентом"
    assert after["card_status"] == before["card_status"]
    assert after["card_payload"]["facts"] == before["card_payload"]["facts"]
    feedback = db_session.scalar(select(CardFeedback))
    assert feedback.client_id == db_session.get(EvidenceCard, UUID(card_summary["card_id"])).client_id
    events = list(db_session.scalars(select(SystemEvent).where(SystemEvent.event_type == "cards.feedback")))
    assert {event.phase for event in events} == {"started", "succeeded"}
    assert all("Проверю источник" not in str(event.parameters_json) for event in events)


def test_card_run_skips_confirmed_dms_and_returns_non_personalized_statuses(api_client, db_session):
    snapshot = load_latest_snapshot(db_session)
    response = api_client.post(
        "/api/v1/card-runs",
        headers={**local_headers(), "Content-Type": "application/json"},
        json={"snapshot_id": str(snapshot.snapshot_id), "filters": {}, "rules_version": "1"},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["skipped_present"] == 0
    assert body["card_count"] == 12
    assert {card["card_status"] for card in body["cards"]} == {"consider", "caution", "insufficient_data"}
    assert {card["product_state"] for card in body["cards"]} >= {"absent", "present", "unknown", "disconnected"}
    assert "purchase_likelihood" not in str(body).lower()
    connected_counts = [card["connected_product_count"] for card in body["cards"]]
    assert connected_counts == sorted(connected_counts, reverse=True)
    flags = [count > 0 or bool(card["is_active"]) for count, card in zip(connected_counts, body["cards"], strict=True)]
    assert flags == sorted(flags, reverse=True)


def test_agent_analysis_cancel_can_arrive_before_the_analysis_request(api_client, db_session):
    snapshot = load_latest_snapshot(db_session)
    run_response = api_client.post(
        "/api/v1/card-runs",
        headers={**local_headers(), "Content-Type": "application/json"},
        json={"snapshot_id": str(snapshot.snapshot_id), "filters": {}, "rules_version": "1"},
    )
    card_id = run_response.json()["cards"][0]["card_id"]
    generation_id = uuid4()

    cancel_response = api_client.post(
        f"/api/v1/cards/{card_id}/agent-analysis/cancel?generation_id={generation_id}",
        headers=local_headers(),
    )
    analysis_response = api_client.post(
        f"/api/v1/cards/{card_id}/agent-analysis",
        headers={**local_headers(), "X-Generation-ID": str(generation_id)},
    )

    assert cancel_response.status_code == 200
    assert cancel_response.json()["cancel_requested"] is True
    assert analysis_response.status_code == 409
    assert analysis_response.json()["error"]["code"] == "AGENT_CANCELLED"
