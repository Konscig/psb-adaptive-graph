"""Swagger-visible contracts and read-only previews for agent tools."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.persistence.database import get_session
from app.persistence.models import EvidenceCard
from app.services.agent_tools import (
    AgentContext, CompanyProfileOutput, PeerComparisonOutput, ProductCatalogOutput,
    PublicSearchOutput, execute_tool, tool_catalog,
)

router = APIRouter(prefix="/api/v1/agent/tools", tags=["agent tools"])


class CardToolRequest(BaseModel):
    card_id: UUID = Field(description="Карточка синтетической компании, задающая срез и профиль")


class ProductToolRequest(CardToolRequest):
    product_code: str = Field(pattern=r"^(BANK|NBS)-[A-Z0-9-]+$", description="Код продукта из каталога")


def _context(session: Session, card_id: UUID) -> AgentContext:
    card = session.get(EvidenceCard, card_id)
    if card is None:
        raise HTTPException(status_code=404, detail={"code": "CARD_NOT_FOUND", "message": "Карточка не найдена"})
    try:
        return AgentContext.load(session, card)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "COMPANY_NOT_FOUND", "message": str(exc)}) from exc


def _preview(session: Session, card_id: UUID, name: str, arguments: dict):
    try:
        return execute_tool(_context(session, card_id), name, arguments)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "TOOL_INPUT_INVALID", "message": str(exc)}) from exc


@router.get("", summary="Схемы входа и выхода всех инструментов")
def list_tool_contracts():
    return {"tools": tool_catalog()}


@router.post("/get_company_profile", response_model=CompanyProfileOutput,
             summary="Профиль, факты и источники компании")
def preview_company_profile(request: CardToolRequest, session: Session = Depends(get_session)):
    return _preview(session, request.card_id, "get_company_profile", {})


@router.post("/get_product_catalog_and_states", response_model=ProductCatalogOutput,
             summary="Весь каталог и записанные состояния клиента")
def preview_product_catalog(request: CardToolRequest, session: Session = Depends(get_session)):
    return _preview(session, request.card_id, "get_product_catalog_and_states", {})


@router.post("/compare_similar_companies", response_model=PeerComparisonOutput,
             summary="Сравнение по одному продукту")
def preview_peer_comparison(request: ProductToolRequest, session: Session = Depends(get_session)):
    return _preview(session, request.card_id, "compare_similar_companies", {"product_code": request.product_code})


@router.post("/search_public_product", response_model=PublicSearchOutput,
             summary="Публичное описание продукта и статус поиска")
def preview_public_search(request: ProductToolRequest, session: Session = Depends(get_session)):
    return _preview(session, request.card_id, "search_public_product", {"product_code": request.product_code})
