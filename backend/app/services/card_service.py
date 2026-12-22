"""Deterministic synthetic evidence-card generation and retrieval."""

import hashlib
import json
import re
import time
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import __version__
from app.domain.filters import FilterValidationError
from app.persistence.models import (
    AnalysisRun,
    CardEvidence,
    ClientSnapshotProfile,
    DataSnapshot,
    DataSource,
    EvidenceCard,
    EvidenceItem,
    Product,
    SourceObservation,
    SyntheticClient,
)
from app.services.coverage_service import CoverageError, CoverageSelection, select_coverage_clients
from app.services.event_service import record_event
from app.services.product_catalog import load_product_catalog
from app.services.product_recommendations import recommend_products
from app.services.recommendation_framework import expert_matrix_payload, recommendation_factors

RULES_VERSION = "1"
_RULES_VERSION_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,59}$")
_CONCERN_KINDS = frozenset({"warning", "risk", "concern", "restriction"})


class CardServiceError(ValueError):
    """A card run or card lookup cannot be completed."""

    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


def generate_cards(
    session: Session,
    snapshot_id: UUID | str,
    *,
    filters: dict[str, Any] | None = None,
    rules_version: str = RULES_VERSION,
    demo_role: str = "analysis",
) -> dict[str, Any]:
    """Create or reuse a deterministic card run from verified synthetic and uploaded evidence."""
    if not isinstance(rules_version, str) or not _RULES_VERSION_PATTERN.fullmatch(rules_version):
        raise CardServiceError("RULES_VERSION_INVALID", "Rules version is invalid")
    try:
        parsed_snapshot_id = UUID(str(snapshot_id))
    except (ValueError, TypeError, AttributeError) as exc:
        raise CoverageError("SNAPSHOT_NOT_FOUND", "Snapshot was not found", 404) from exc
    snapshot = session.get(DataSnapshot, parsed_snapshot_id)
    if snapshot is None:
        raise CoverageError("SNAPSHOT_NOT_FOUND", "Snapshot was not found", 404)

    selection = select_coverage_clients(session, parsed_snapshot_id, filters=filters)
    peers = select_coverage_clients(
        session, parsed_snapshot_id,
        filters={"product_codes": selection.applied_filters.get("product_codes", [])},
    ).clients
    existing = _find_existing_run(
        session,
        snapshot_id=parsed_snapshot_id,
        filters_hash=selection.filters_hash,
        filters=selection.applied_filters,
        rules_version=rules_version,
    )
    if existing is not None:
        return _serialize_run(session, existing, selection)

    operation_id = uuid4()
    start = time.monotonic()
    run = AnalysisRun(
        run_kind="card",
        input_snapshot_ids=[str(parsed_snapshot_id)],
        input_versions=[
            {
                "snapshot_id": str(snapshot.snapshot_id),
                "snapshot_date": snapshot.snapshot_date.isoformat(),
                "version": snapshot.version,
            }
        ],
        filters_json=selection.applied_filters,
        filters_hash=selection.filters_hash,
        rules_version=rules_version,
        code_version=__version__,
        package_id=snapshot.package_id,
        demo_role=demo_role,
        status="started",
    )
    session.add(run)
    session.flush()
    started = record_event(
        session,
        operation_id=operation_id,
        event_type="cards.generate",
        phase="started",
        demo_role=demo_role,
        snapshot_ids=[parsed_snapshot_id],
        snapshot_versions=run.input_versions,
        analysis_run_id=run.run_id,
        parameters={
            "snapshot_id": str(parsed_snapshot_id),
            "snapshot_version": snapshot.version,
            "filters_hash": selection.filters_hash,
            "data_mode": "synthetic",
        },
    )
    session.commit()

    try:
        cards, skipped_present = _build_cards(
            session,
            selection=selection,
            peers=peers,
            snapshot=snapshot,
            run=run,
            rules_version=rules_version,
        )
        run.result_hash = _result_hash(cards)
        run.status = "succeeded"
        run.completed_at = datetime.now(UTC)
        session.add(run)
        session.flush()
        record_event(
            session,
            operation_id=operation_id,
            previous_event_id=started.event_id,
            event_type="cards.generate",
            phase="succeeded",
            demo_role=demo_role,
            snapshot_ids=[parsed_snapshot_id],
            snapshot_versions=run.input_versions,
            analysis_run_id=run.run_id,
            outcome_code="CARDS_CREATED",
            duration_ms=int((time.monotonic() - start) * 1000),
            parameters={
                "snapshot_id": str(parsed_snapshot_id),
                "snapshot_version": snapshot.version,
                "filters_hash": selection.filters_hash,
                "data_mode": "synthetic",
            },
        )
        session.commit()
        return _serialize_run(session, run, selection, skipped_present=skipped_present)
    except Exception as exc:
        session.rollback()
        failed_run = session.get(AnalysisRun, run.run_id)
        if failed_run is not None:
            failed_run.status = "failed"
            failed_run.error_code = "CARD_RUN_FAILED"
            failed_run.completed_at = datetime.now(UTC)
            record_event(
                session,
                operation_id=operation_id,
                previous_event_id=started.event_id,
                event_type="cards.generate",
                phase="failed",
                demo_role=demo_role,
                snapshot_ids=[parsed_snapshot_id],
                snapshot_versions=run.input_versions,
                analysis_run_id=run.run_id,
                outcome_code="CARD_RUN_FAILED",
                duration_ms=int((time.monotonic() - start) * 1000),
                message_code="CARD_RUN_FAILED",
                parameters={"snapshot_id": str(parsed_snapshot_id), "data_mode": "synthetic"},
            )
            session.commit()
        if isinstance(exc, (CardServiceError, CoverageError, FilterValidationError)):
            raise
        raise CardServiceError("CARD_RUN_FAILED", "Card generation failed", 500) from exc


def list_cards(
    session: Session,
    *,
    snapshot_id: UUID | None = None,
    run_id: UUID | None = None,
    card_status: str | None = None,
    page: int = 1,
    limit: int = 50,
) -> dict[str, Any]:
    query = select(EvidenceCard)
    if snapshot_id is not None:
        query = query.where(EvidenceCard.snapshot_id == snapshot_id)
    if run_id is not None:
        query = query.where(EvidenceCard.run_id == run_id)
    if card_status is not None:
        query = query.where(EvidenceCard.card_status == card_status)
    total = len(list(session.scalars(query)))
    cards = session.scalars(query.order_by(EvidenceCard.created_at.desc(), EvidenceCard.card_id).offset((page - 1) * limit).limit(limit))
    return {
        "items": [_serialize_card_summary(session, card) for card in cards],
        "page": page,
        "limit": limit,
        "total": total,
    }


def get_card(session: Session, card_id: UUID) -> dict[str, Any] | None:
    card = session.get(EvidenceCard, card_id)
    if card is None:
        return None
    result = _serialize_card_summary(session, card)
    payload = dict(card.card_payload or {})
    notes = [
        str(value)
        for fact in payload.get("facts", [])
        if fact.get("kind") == "note"
        for value in fact.get("values", [])
        if value is not None
    ]
    if not notes:
        notes = [
            str(item.get("exact_excerpt"))
            for item in payload.get("verified_sources", [])
            if item.get("kind") == "note" and item.get("exact_excerpt")
        ]
    factors = recommendation_factors(payload.get("profile", {}), payload.get("facts", []), notes)
    product_codes = [
        item["code"]
        for item in payload.get("products", [])
        if isinstance(item, dict) and item.get("code")
    ]
    if not product_codes:
        product_code = (payload.get("product") or {}).get("product_code")
        if product_code:
            product_codes = [product_code]
    analysis = payload.get("agent_analysis") or {}
    product_columns = [
        {
            "code": str(proposal["product_code"]),
            "label": str(proposal.get("product_name") or proposal["product_code"]),
        }
        for proposal in analysis.get("proposals", [])
        if isinstance(proposal, dict) and proposal.get("product_code")
    ]
    payload["recommendation_factors"] = factors
    payload["recommendation_matrix"] = expert_matrix_payload(
        factors,
        product_codes=product_codes,
        product_columns=product_columns,
        only_signalled_parameters=True,
    )
    result["card_payload"] = payload
    return result


def _build_cards(
    session: Session,
    *,
    selection: CoverageSelection,
    peers: list[dict[str, Any]],
    snapshot: DataSnapshot,
    run: AnalysisRun,
    rules_version: str,
) -> tuple[list[dict[str, Any]], int]:
    profiles_by_id = {
        profile.profile_id: profile
        for profile in session.scalars(
            select(ClientSnapshotProfile).where(
                ClientSnapshotProfile.profile_id.in_([client["profile_id"] for client in selection.clients])
            )
        )
    }
    candidate_clients = selection.clients
    skipped_present = 0
    profile_ids = [client["profile_id"] for client in candidate_clients]
    evidence_rows = []
    if profile_ids:
        evidence_rows = session.execute(
            select(EvidenceItem, SourceObservation, DataSource)
            .join(SourceObservation, SourceObservation.observation_id == EvidenceItem.source_observation_id)
            .join(DataSource, DataSource.source_id == SourceObservation.source_id)
            .where(EvidenceItem.profile_id.in_(profile_ids))
            .where(EvidenceItem.data_mode.in_(("synthetic", "upload")))
            .where(SourceObservation.data_mode == EvidenceItem.data_mode)
            .where(DataSource.data_mode == SourceObservation.data_mode)
            .order_by(EvidenceItem.evidence_kind, EvidenceItem.locator, EvidenceItem.evidence_id)
        ).all()
    evidence_by_profile: defaultdict[UUID, list[dict[str, Any]]] = defaultdict(list)
    for evidence, observation, source in evidence_rows:
        evidence_by_profile[evidence.profile_id].append(_serialize_evidence(evidence, observation, source))

    selected_codes = selection.applied_filters.get("product_codes") or ["NBS-DMS"]
    products = {
        product.code: product
        for product in session.scalars(select(Product).where(Product.code.in_(selected_codes)))
    }
    recommendation_codes = [item["code"] for item in load_product_catalog()]
    recommendations_by_client = {
        client["source_client_id"]: recommend_products(client, peers, recommendation_codes)
        for client in candidate_clients
    }
    card_results: list[dict[str, Any]] = []
    for client in candidate_clients:
        profile = profiles_by_id[client["profile_id"]]
        all_evidence = evidence_by_profile.get(profile.profile_id, [])
        verified = [
            item for item in all_evidence
            if item["link_status"] == "verified" and item["exact_excerpt"].strip()
        ]
        uncertain = [item for item in all_evidence if item["link_status"] != "verified"]
        grouped: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
        for item in verified:
            if item["value"] is not None:
                grouped[item["kind"]].append(item)
        facts = []
        contradictions = []
        for kind, sources in sorted(grouped.items()):
            distinct_values = {_canonical(item["value"]) for item in sources}
            fact = {"kind": kind, "values": [item["value"] for item in sources], "evidence": sources}
            facts.append(fact)
            if len(distinct_values) > 1:
                contradictions.append({"kind": kind, "values": [item["value"] for item in sources], "evidence": sources})
        confirmed_concern = any(item["kind"].casefold() in _CONCERN_KINDS for item in verified)
        if contradictions or confirmed_concern:
            card_status = "caution"
        elif facts:
            card_status = "consider"
        else:
            card_status = "insufficient_data"

        gaps = []
        questions = []
        product_states = []
        for code in selected_codes:
            product = products.get(code)
            state = client["product_states"].get(code)
            if state is None:
                state = {
                    "code": code,
                    "name": product.name if product else code,
                    "kind": product.product_kind if product else "unknown",
                    "state": "not_observed",
                    "connected_at": None,
                    "disconnected_at": None,
                }
            product_states.append(state)
            if state["state"] in {"not_observed", "unknown"}:
                gaps.append(f"product_state_{state['state']}:{code}")
        product_recommendations = recommendations_by_client[client["source_client_id"]]
        if not facts:
            gaps.append("verified_client_facts_not_available")
            questions.append("Какие подтверждённые сведения можно проверить до обсуждения продукта?")
        if contradictions:
            gaps.append("conflicting_evidence_needs_review")
            questions.append("Какой из конфликтующих источников актуален?")
        for item in uncertain:
            if item["kind"] not in gaps:
                gaps.append(f"unverified_{item['kind']}")

        attributes = profile.attributes_json or {}
        payload = {
            "snapshot_date": snapshot.snapshot_date.isoformat(),
            "snapshot_version": snapshot.version,
            "profile": {
                "display_name": profile.display_name,
                "inn": client.get("inn"),
                "region": profile.region,
                "segment": profile.segment,
                "city": profile.city,
                "activity_type": profile.activity_type,
                "employee_count": profile.employee_count,
                "bank_product_context": attributes.get("bank_product_context", []),
                "is_active": attributes.get("is_active"),
                "holding_flag": attributes.get("holding_flag"),
            },
            "product": {
                "product_code": selected_codes[0] if selected_codes else "NBS-DMS",
                "name": products[selected_codes[0]].name if selected_codes and selected_codes[0] in products else "Продукт",
                "description": "Состояния показаны по данным выбранного среза.",
            },
            "product_state": product_states[0]["state"] if product_states else "not_observed",
            "products": product_states,
            "product_recommendations": product_recommendations,
            "facts": facts,
            "verified_sources": verified,
            "uncertain_evidence": uncertain,
            "contradictions": contradictions,
            "information_gaps": sorted(set(gaps)),
            "questions": questions,
            "ai_result": None,
            "status_reason": _status_reason(card_status),
            "rules_version": rules_version,
            "data_mode": "synthetic",
        }
        card = EvidenceCard(
            run_id=run.run_id,
            client_id=client["client_id"],
            snapshot_id=snapshot.snapshot_id,
            card_status=card_status,
            card_logic_version=rules_version,
            card_payload=payload,
        )
        session.add(card)
        session.flush()
        for order, item in enumerate(verified):
            if item["evidence_id"] not in {str(evidence.evidence_id) for evidence, _, _ in evidence_rows}:
                continue
            if item["exact_excerpt"] and item["link_status"] == "verified":
                session.add(
                    CardEvidence(
                        card_id=card.card_id,
                        evidence_id=UUID(item["evidence_id"]),
                        evidence_role="supports",
                        display_order=order,
                    )
                )
        card_results.append(
            {
                "card_id": str(card.card_id),
                "client_id": str(client["client_id"]),
                "source_client_id": client["source_client_id"],
                "display_name": profile.display_name,
                "product_state": payload["product_state"],
                "card_status": card_status,
                "card_payload": payload,
            }
        )
    return card_results, skipped_present


def _serialize_evidence(evidence: EvidenceItem, observation: SourceObservation, source: DataSource) -> dict[str, Any]:
    return {
        "evidence_id": str(evidence.evidence_id),
        "kind": evidence.evidence_kind,
        "data_mode": evidence.data_mode,
        "value": (evidence.metadata_json or {}).get("fact_value", (evidence.metadata_json or {}).get("value")),
        "exact_excerpt": evidence.exact_excerpt,
        "locator": evidence.locator or observation.locator,
        "source_name": source.source_name,
        "source_sha256": observation.source_sha256 or source.source_sha256,
        "source_observation_id": str(observation.observation_id),
        "upload_origin": observation.upload_origin,
        "as_of_date": evidence.as_of_date.isoformat() if evidence.as_of_date else None,
        "observed_at": _timestamp(evidence.observed_at or observation.observed_at),
        "link_status": evidence.link_status,
        "link_basis": evidence.link_basis,
    }


def _serialize_run(
    session: Session,
    run: AnalysisRun,
    selection: CoverageSelection,
    *,
    skipped_present: int | None = None,
) -> dict[str, Any]:
    profiles = {client["client_id"]: client for client in selection.clients}
    cards = list(session.scalars(select(EvidenceCard).where(EvidenceCard.run_id == run.run_id).order_by(EvidenceCard.card_id)))
    summaries = []
    for card in cards:
        client = profiles.get(card.client_id)
        if client is None:
            client_record = session.get(SyntheticClient, card.client_id)
            source_client_id = client_record.source_client_id if client_record else ""
            display_name = card.card_payload.get("profile", {}).get("display_name", "")
            product_state = card.card_payload.get("product_state", "unknown")
        else:
            source_client_id = client["source_client_id"]
            display_name = client["display_name"]
            product_state = client["product_states"].get(
                selection.applied_filters.get("product_codes", ["NBS-DMS"])[0], {}
            ).get("state", "not_observed")
        if client is None:
            connected_count = sum(
                1 for state in (card.card_payload.get("products") or [])
                if state.get("state") == "present"
            )
            active_flag = bool((card.card_payload.get("profile") or {}).get("is_active"))
        else:
            connected_count = sum(
                1 for state in (client.get("product_states") or {}).values()
                if state.get("state") == "present"
            )
            active_flag = bool(client.get("is_active"))
        summaries.append(
            {
                "card_id": str(card.card_id),
                "client_id": str(card.client_id),
                "source_client_id": source_client_id,
                "display_name": display_name,
                "product_state": product_state,
                "card_status": card.card_status,
                "connected_product_count": connected_count,
                "is_active": active_flag,
                "card_payload": card.card_payload,
            }
        )
    summaries.sort(
        key=lambda item: (
            0 if (item["connected_product_count"] > 0 or item["is_active"]) else 1,
            -item["connected_product_count"],
            0 if item["is_active"] else 1,
            item["source_client_id"] or "",
        )
    )
    present_count = 0
    return {
        "run_id": str(run.run_id),
        "snapshot_id": run.input_snapshot_ids[0],
        "snapshot_versions": run.input_versions,
        "rules_version": run.rules_version,
        "run_status": run.status,
        "applied_filters": run.filters_json,
        "filters_hash": run.filters_hash,
        "result_hash": run.result_hash,
        "card_count": len(summaries),
        "skipped_present": skipped_present if skipped_present is not None else present_count,
        "cards": summaries,
    }


def _serialize_card_summary(session: Session, card: EvidenceCard) -> dict[str, Any]:
    client = session.get(SyntheticClient, card.client_id)
    run = session.get(AnalysisRun, card.run_id)
    return {
        "card_id": str(card.card_id),
        "client_id": str(card.client_id),
        "source_client_id": client.source_client_id if client else None,
        "display_name": card.card_payload.get("profile", {}).get("display_name"),
        "snapshot_id": str(card.snapshot_id),
        "run_id": str(card.run_id),
        "run_status": run.status if run else None,
        "card_status": card.card_status,
        "product_state": card.card_payload.get("product_state"),
        "connected_product_count": sum(
            1 for state in (card.card_payload.get("products") or []) if state.get("state") == "present"
        ),
        "is_active": bool((card.card_payload.get("profile") or {}).get("is_active")),
        "card_logic_version": card.card_logic_version,
        "created_at": _timestamp(card.created_at),
    }


def _find_existing_run(
    session: Session,
    *,
    snapshot_id: UUID,
    filters_hash: str,
    filters: dict[str, Any],
    rules_version: str,
) -> AnalysisRun | None:
    for run in session.scalars(
        select(AnalysisRun)
        .where(
            AnalysisRun.run_kind == "card",
            AnalysisRun.status == "succeeded",
            AnalysisRun.filters_hash == filters_hash,
            AnalysisRun.rules_version == rules_version,
        )
        .order_by(AnalysisRun.created_at.desc())
    ):
        if run.input_snapshot_ids == [str(snapshot_id)] and run.filters_json == filters:
            return run
    return None


def _result_hash(cards: list[dict[str, Any]]) -> str:
    stable_results = [
        {
            "source_client_id": card["source_client_id"],
            "product_state": card["product_state"],
            "card_status": card["card_status"],
            "card_payload": card["card_payload"],
        }
        for card in cards
    ]
    encoded = json.dumps(stable_results, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def _status_reason(status: str) -> str:
    return {
        "consider": "Есть проверяемое свидетельство; карточка предлагает изучить основание.",
        "caution": "Найдено подтверждённое противоречие или предостережение, требующее проверки.",
        "insufficient_data": "Подтверждённых связанных фактов недостаточно.",
    }[status]


def _timestamp(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat()
