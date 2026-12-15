"""Synthetic evidence-card run and read endpoints."""

from uuid import UUID, uuid4
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from typing import Literal
from sqlalchemy.orm import Session
from sqlalchemy import select

from app.persistence.database import get_session
from app.schemas.cards import CardRunRequest
from app.services.card_service import CardServiceError, generate_cards, get_card, list_cards
from app.services.card_feedback_service import list_card_feedback
from app.services.coverage_service import CoverageError
from app.services.company_agent import AGENT_VERSION, AgentUnavailable, run_company_agent
from app.persistence.models import AgentRun, EvidenceCard
from app.schemas.agent import AgentResult
from app.settings import settings
from app.domain.filters import FilterValidationError

router = APIRouter(tags=["evidence cards"])


class AgentChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=1500)


class AgentChatRequest(BaseModel):
    question: str = Field(min_length=2, max_length=2000)
    history: list[AgentChatTurn] = Field(default_factory=list, max_length=6)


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


def _execute_agent(session: Session, card: EvidenceCard, *, question: str | None = None, history: list[dict] | None = None) -> dict:
    run = AgentRun(run_id=uuid4(), card_id=card.card_id, kind="chat" if question else "analysis",
                   question=question, status="started", agent_version=AGENT_VERSION,
                   model=settings.document_llm_model, result_json={}, trace_json=[])
    session.add(run)
    session.commit()
    try:
        result = run_company_agent(session, card, question=question, history=history)
    except AgentUnavailable as exc:
        run.status = "failed"
        run.error_code = "MODEL_RATE_LIMITED" if getattr(exc.__cause__, "code", None) == 429 else "AGENT_UNAVAILABLE"
        run.trace_json = getattr(exc, "trace", [])
        run.completed_at = datetime.now(UTC)
        session.add(run)
        session.commit()
        raise HTTPException(status_code=503, detail={"code": "AGENT_UNAVAILABLE", "message": str(exc)}) from exc
    result["run_id"] = str(run.run_id)
    run.status = result["status"]
    run.model = result["model"]
    run.result_json = {key: value for key, value in result.items() if key != "trace"}
    run.trace_json = result["trace"]
    run.completed_at = datetime.now(UTC)
    session.add(run)
    if question is None:
        card.card_payload = {**(card.card_payload or {}), "agent_analysis": result}
        session.add(card)
    session.commit()
    return result


@router.post("/api/v1/cards/{card_id}/agent-analysis", response_model=AgentResult)
def analyze_card(card_id: UUID, force: bool = False, session: Session = Depends(get_session)):
    card = session.get(EvidenceCard, card_id)
    if card is None:
        raise HTTPException(status_code=404, detail={"code": "CARD_NOT_FOUND", "message": "Карточка не найдена"})
    cached = (card.card_payload or {}).get("agent_analysis")
    if not force and cached and cached.get("agent_version") == AGENT_VERSION and cached.get("status") == "succeeded":
        return cached
    return _execute_agent(session, card)


@router.post("/api/v1/cards/{card_id}/agent-chat", response_model=AgentResult)
def chat_about_card(card_id: UUID, request: AgentChatRequest, session: Session = Depends(get_session)):
    card = session.get(EvidenceCard, card_id)
    if card is None:
        raise HTTPException(status_code=404, detail={"code": "CARD_NOT_FOUND", "message": "Карточка не найдена"})
    return _execute_agent(session, card, question=request.question,
                          history=[item.model_dump() for item in request.history])


@router.get("/api/v1/cards/{card_id}/agent-runs")
def list_agent_runs(card_id: UUID, session: Session = Depends(get_session)):
    if session.get(EvidenceCard, card_id) is None:
        raise HTTPException(status_code=404, detail={"code": "CARD_NOT_FOUND", "message": "Карточка не найдена"})
    runs = session.scalars(select(AgentRun).where(AgentRun.card_id == card_id)
                           .order_by(AgentRun.created_at.desc(), AgentRun.run_id.desc()).limit(30)).all()
    return {"items": [{**run.result_json, "run_id": str(run.run_id), "kind": run.kind,
                       "question": run.question, "status": run.status,
                       "summary": run.result_json.get("summary") or "Запуск не завершился; ответ модели недоступен.",
                       "error_code": run.error_code,
                       "created_at": run.created_at.isoformat() if run.created_at else None,
                       "trace_count": len(run.trace_json or [])} for run in runs]}


@router.get("/api/v1/cards/{card_id}/agent-runs/{run_id}")
def read_agent_run(card_id: UUID, run_id: UUID, session: Session = Depends(get_session)):
    run = session.get(AgentRun, run_id)
    if run is None or run.card_id != card_id:
        raise HTTPException(status_code=404, detail={"code": "AGENT_RUN_NOT_FOUND", "message": "Запуск агента не найден"})
    return {**run.result_json, "run_id": str(run.run_id), "kind": run.kind,
            "question": run.question, "status": run.status,
            "summary": run.result_json.get("summary") or "Запуск не завершился; ответ модели недоступен.",
            "error_code": run.error_code, "trace": run.trace_json,
            "created_at": run.created_at.isoformat() if run.created_at else None}
