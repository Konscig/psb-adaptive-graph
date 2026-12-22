from datetime import date
from uuid import UUID

from sqlalchemy import select

from app.persistence.models import (
    AnalysisRun,
    ClientSnapshotProfile,
    DataSnapshot,
    DataSource,
    EvidenceCard,
    EvidenceItem,
    SourceObservation,
    SyntheticClient,
)
from app.services.card_service import generate_cards, get_card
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

    assert result["skipped_present"] == 0
    assert len(by_client) == 12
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


def test_card_detail_includes_expert_matrix_with_company_signals(db_session):
    snapshot = seeded_latest_snapshot(db_session)
    run = generate_cards(db_session, snapshot.snapshot_id)

    detail = get_card(db_session, UUID(run["cards"][0]["card_id"]))

    assert detail is not None
    matrix = detail["card_payload"]["recommendation_matrix"]
    assert len(matrix["families"]) == 1
    assert matrix["families"][0]["code"] == "dms"
    assert matrix["parameters"]
    assert all(item["signals"] for item in matrix["parameters"])
    assert any("profile" in item["signals"] for item in matrix["parameters"])


def test_card_detail_adds_gigachat_proposals_to_the_expert_matrix(db_session):
    snapshot = seeded_latest_snapshot(db_session)
    run = generate_cards(db_session, snapshot.snapshot_id)
    card_id = UUID(run["cards"][0]["card_id"])
    card = db_session.get(EvidenceCard, card_id)
    payload = dict(card.card_payload)
    payload["facts"] = [
        *payload.get("facts", []),
        {"kind": "note", "values": ["Компания владеет недвижимостью"]},
    ]
    payload["agent_analysis"] = {
        "proposals": [{"product_code": "NBS-INS-11", "product_name": "Недвижимость"}],
    }
    card.card_payload = payload
    db_session.flush()

    detail = get_card(db_session, card_id)

    assert detail is not None
    matrix = detail["card_payload"]["recommendation_matrix"]
    assert [column["code"] for column in matrix["families"]] == ["dms", "NBS-INS-11"]
    property_parameter = next(item for item in matrix["parameters"] if item["parameter"] == "Недвижимость и ОС")
    assert property_parameter["signals"] == ["manager_note"]
    assert property_parameter["scores"]["NBS-INS-11"] == 3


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


def test_confirmed_upload_evidence_is_available_to_the_synthetic_card(db_session):
    snapshot = seeded_latest_snapshot(db_session)
    profile = db_session.scalar(
        select(ClientSnapshotProfile)
        .join(SyntheticClient, SyntheticClient.client_id == ClientSnapshotProfile.client_id)
        .where(
            ClientSnapshotProfile.snapshot_id == snapshot.snapshot_id,
            SyntheticClient.source_client_id == "DEMO-001",
        )
    )
    source = DataSource(
        data_mode="upload",
        source_name="Подтверждённый файл Витрины",
        source_sha256="c" * 64,
        metadata_json={"snapshot_id": str(snapshot.snapshot_id)},
    )
    db_session.add(source)
    db_session.flush()
    observation = SourceObservation(
        source_id=source.source_id,
        data_mode="upload",
        locator="лист:Срез!A2",
        source_sha256=source.source_sha256,
        excerpt_sha256="d" * 64,
        metadata_json={"upload_origin": "confirmed_document"},
    )
    db_session.add(observation)
    db_session.flush()
    db_session.add(
        EvidenceItem(
            profile_id=profile.profile_id,
            source_observation_id=observation.observation_id,
            data_mode="upload",
            evidence_kind="employee_count",
            exact_excerpt="125 сотрудников",
            locator="лист:Срез!A2",
            as_of_date=snapshot.snapshot_date,
            link_status="verified",
            link_basis="confirmed document extraction",
            excerpt_sha256="e" * 64,
            metadata_json={"fact_value": 125},
        )
    )
    db_session.flush()

    result = generate_cards(db_session, snapshot.snapshot_id)
    card = next(item for item in result["cards"] if item["source_client_id"] == "DEMO-001")
    evidence = next(
        item
        for fact in card["card_payload"]["facts"]
        for item in fact["evidence"]
        if item["exact_excerpt"] == "125 сотрудников"
    )

    assert evidence["data_mode"] == "upload"
    assert evidence["upload_origin"] == "confirmed_document"
    assert evidence["source_name"] == "Подтверждённый файл Витрины"


def test_card_reruns_are_deterministic_and_reuse_the_saved_run(db_session):
    snapshot = seeded_latest_snapshot(db_session)

    first = generate_cards(db_session, snapshot.snapshot_id)
    second = generate_cards(db_session, snapshot.snapshot_id)

    assert first["run_id"] == second["run_id"]
    assert first["result_hash"] == second["result_hash"]
    assert first["cards"] == second["cards"]
    assert len(list(db_session.scalars(select(AnalysisRun).where(AnalysisRun.run_kind == "card")))) == 1
    assert len(list(db_session.scalars(select(EvidenceCard)))) == len(first["cards"])
