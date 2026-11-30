"""Synthetic evidence-card run and read endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.persistence.database import get_session
from app.schemas.cards import CardRunRequest
from app.services.card_service import CardServiceError, generate_cards, get_card, list_cards
from app.services.card_feedback_service import list_card_feedback
from app.services.coverage_service import CoverageError
from app.domain.filters import FilterValidationError

router = APIRouter(tags=["evidence cards"])


@router.post("/api/v1/card-runs", status_code=201)
def create_card_run(request: CardRunRequest, session: Session = Depends(get_session)):
    try:
        return generate_cards(
            session,
            request.snapshot_id,
            filters=request.filters,
            rules_version=request.rules_version,
            demo_role=request.demo_role,
        )
    except (CardServiceError, CoverageError, FilterValidationError) as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc


@router.get("/api/v1/cards")
def read_cards(
    snapshot_id: UUID | None = None,
    run_id: UUID | None = None,
    card_status: str | None = Query(default=None, pattern="^(consider|caution|insufficient_data)$"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    session: Session = Depends(get_session),
):
    return list_cards(
        session,
        snapshot_id=snapshot_id,
        run_id=run_id,
        card_status=card_status,
        page=page,
        limit=limit,
    )


@router.get("/api/v1/cards/{card_id}")
def read_card(card_id: UUID, session: Session = Depends(get_session)):
    card = get_card(session, card_id)
    if card is None:
        raise HTTPException(status_code=404, detail={"code": "CARD_NOT_FOUND", "message": "Card was not found"})
    card["feedback"] = list_card_feedback(session, card_id)
    return card
