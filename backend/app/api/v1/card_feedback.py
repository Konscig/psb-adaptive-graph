"""Manager feedback for synthetic evidence cards."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.persistence.database import get_session
from app.schemas.cards import CardFeedbackRequest
from app.services.card_feedback_service import CardFeedbackError, add_card_feedback

router = APIRouter(prefix="/api/v1/cards", tags=["evidence cards"])


@router.post("/{card_id}/feedback", status_code=201)
def create_card_feedback(
    card_id: UUID,
    request: CardFeedbackRequest,
    session: Session = Depends(get_session),
):
    try:
        return add_card_feedback(
            session,
            card_id=card_id,
            choice=request.choice,
            reason=request.reason,
            demo_role=request.demo_role,
        )
    except CardFeedbackError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc
