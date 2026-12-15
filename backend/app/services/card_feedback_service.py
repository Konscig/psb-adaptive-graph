"""Persist manager feedback separately from card facts and generation."""

import time
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.persistence.models import AnalysisRun, CardFeedback, EvidenceCard
from app.services.event_service import record_event


class CardFeedbackError(ValueError):
    """A feedback entry cannot be accepted."""

    def __init__(self, code: str, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


def add_card_feedback(
    session: Session,
    *,
    card_id: UUID,
    choice: str,
    reason: str,
    demo_role: str,
) -> dict[str, str | None]:
    normalized_reason = reason.strip()
    if not normalized_reason:
        raise CardFeedbackError("FEEDBACK_REASON_REQUIRED", "A reason is required")
    if len(normalized_reason) > 1000:
        raise CardFeedbackError("FEEDBACK_REASON_TOO_LONG", "Reason must not exceed 1,000 characters")
    card = session.get(EvidenceCard, card_id)
    if card is None:
        raise CardFeedbackError("CARD_NOT_FOUND", "Card was not found", 404)

    operation_id = uuid4()
    started_at = time.monotonic()
    run = session.get(AnalysisRun, card.run_id)
    started = record_event(
        session,
        operation_id=operation_id,
        event_type="cards.feedback",
        phase="started",
        demo_role=demo_role,
        snapshot_ids=[card.snapshot_id],
        analysis_run_id=card.run_id,
        parameters={"snapshot_id": str(card.snapshot_id), "data_mode": "synthetic"},
    )
    session.commit()

    feedback = CardFeedback(
        card_id=card.card_id,
        client_id=card.client_id,
        choice=choice,
        reason=normalized_reason,
        demo_role=demo_role,
    )
    session.add(feedback)
    session.flush()
    record_event(
        session,
        operation_id=operation_id,
        previous_event_id=started.event_id,
        event_type="cards.feedback",
        phase="succeeded",
        demo_role=demo_role,
        snapshot_ids=[card.snapshot_id],
        analysis_run_id=card.run_id,
        outcome_code=f"FEEDBACK_{choice.upper()}",
        duration_ms=int((time.monotonic() - started_at) * 1000),
        parameters={"snapshot_id": str(card.snapshot_id), "data_mode": "synthetic"},
    )
    session.commit()
    return {
        "feedback_id": str(feedback.feedback_id),
        "card_id": str(feedback.card_id),
        "client_id": str(feedback.client_id),
        "choice": feedback.choice,
        "reason": feedback.reason,
        "demo_role": feedback.demo_role,
        "created_at": _timestamp(feedback.created_at),
        "meaning": "Мнение менеджера; не меняет факты, статус карточки или модель.",
    }


def list_card_feedback(session: Session, card_id: UUID) -> list[dict[str, str | None]]:
    return [
        {
            "feedback_id": str(feedback.feedback_id),
            "choice": feedback.choice,
            "reason": feedback.reason,
            "demo_role": feedback.demo_role,
            "created_at": _timestamp(feedback.created_at),
        }
        for feedback in session.scalars(
            select(CardFeedback).where(CardFeedback.card_id == card_id).order_by(CardFeedback.created_at.desc())
        )
    ]


def _timestamp(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat()
