from datetime import date

from sqlalchemy import select

from app.persistence.models import (
    AnalysisRun,
    ClientSnapshotProfile,
    DataSnapshot,
    EvidenceCard,
    EvidenceItem,
    SyntheticClient,
)
from app.services.card_service import generate_cards
from app.services.synthetic_seed import generate_seed_package, load_seed_package


def seeded_latest_snapshot(db_session):
    load_seed_package(db_session, generate_seed_package(seed=20261130))
    return db_session.scalar(
        select(DataSnapshot).where(DataSnapshot.snapshot_date == date(2026, 11, 30))
    )


def test_cards_include_verified_facts_and_keep_product_state_separate(db_session):
    snapshot = seeded_latest_snapshot(db_session)

    result = generate_cards(db_session, snapshot.snapshot_id)
    by_client = {card["source_client_id"]: card for card in result["cards"]}

    assert result["skipped_present"] == 6
    assert set(by_client) == {"DEMO-001", "DEMO-002", "DEMO-003", "DEMO-004", "DEMO-011", "DEMO-012"}
    assert by_client["DEMO-001"]["card_status"] == "consider"
    assert by_client["DEMO-001"]["product_state"] == "absent"
    assert by_client["DEMO-002"]["card_status"] == "consider"
    assert by_client["DEMO-002"]["product_state"] == "unknown"
    assert by_client["DEMO-003"]["card_status"] == "caution"
    assert by_client["DEMO-003"]["card_payload"]["contradictions"]
    assert by_client["DEMO-004"]["card_status"] == "insufficient_data"
    assert by_client["DEMO-004"]["card_payload"]["facts"] == []
    assert all(
        evidence["link_status"] == "verified" and evidence["exact_excerpt"]
        for card in by_client.values()
        for fact in card["card_payload"]["facts"]
        for evidence in fact["evidence"]
    )


def test_unverified_evidence_is_visible_but_never_becomes_a_confirmed_fact(db_session):
    snapshot = seeded_latest_snapshot(db_session)
    profile = db_session.scalar(
        select(ClientSnapshotProfile)
        .join(SyntheticClient, SyntheticClient.client_id == ClientSnapshotProfile.client_id)
        .where(
            ClientSnapshotProfile.snapshot_id == snapshot.snapshot_id,
            SyntheticClient.source_client_id == "DEMO-001",
        )
    )
    verified = db_session.scalar(select(EvidenceItem).where(EvidenceItem.profile_id == profile.profile_id))
    db_session.add(
        EvidenceItem(
            profile_id=profile.profile_id,
            source_observation_id=verified.source_observation_id,
            data_mode="synthetic",
            evidence_kind="employee_count",
            exact_excerpt="Unverified synthetic claim: 999 employees.",
            locator="unverified:test",
            as_of_date=verified.as_of_date,
            link_status="uncertain",
            link_basis="test ambiguity",
            excerpt_sha256="b" * 64,
            metadata_json={"fact_value": 999},
        )
    )
    db_session.flush()

    result = generate_cards(db_session, snapshot.snapshot_id)
    card = next(item for item in result["cards"] if item["source_client_id"] == "DEMO-001")
    facts = card["card_payload"]["facts"]

    assert [evidence["value"] for fact in facts for evidence in fact["evidence"]] == [125]
    assert card["card_payload"]["uncertain_evidence"][0]["link_status"] == "uncertain"
    assert "999" not in str(facts)


def test_card_reruns_are_deterministic_and_reuse_the_saved_run(db_session):
    snapshot = seeded_latest_snapshot(db_session)

    first = generate_cards(db_session, snapshot.snapshot_id)
    second = generate_cards(db_session, snapshot.snapshot_id)

    assert first["run_id"] == second["run_id"]
    assert first["result_hash"] == second["result_hash"]
    assert first["cards"] == second["cards"]
    assert len(list(db_session.scalars(select(AnalysisRun).where(AnalysisRun.run_kind == "card")))) == 1
    assert len(list(db_session.scalars(select(EvidenceCard)))) == len(first["cards"])
