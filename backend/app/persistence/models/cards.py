"""Deterministic evidence cards and separate manager feedback."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.persistence.models.base import Base, JSONDocument


class EvidenceCard(Base):
    __tablename__ = "evidence_cards"
    __table_args__ = (CheckConstraint("card_status IN ('consider', 'caution', 'insufficient_data')", name="card_status_valid"),)

    card_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("analysis_runs.run_id"), nullable=False)
    client_id: Mapped[UUID] = mapped_column(ForeignKey("synthetic_clients.client_id"), nullable=False)
    snapshot_id: Mapped[UUID] = mapped_column(ForeignKey("data_snapshots.snapshot_id"), nullable=False)
    card_status: Mapped[str] = mapped_column(String(30), nullable=False)
    card_logic_version: Mapped[str] = mapped_column(String(60), nullable=False)
    card_payload: Mapped[dict] = mapped_column(JSONDocument, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CardEvidence(Base):
    __tablename__ = "card_evidence"
    __table_args__ = (UniqueConstraint("card_id", "evidence_id", "evidence_role"),)

    card_evidence_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    card_id: Mapped[UUID] = mapped_column(ForeignKey("evidence_cards.card_id", ondelete="CASCADE"), nullable=False)
    evidence_id: Mapped[UUID] = mapped_column(ForeignKey("evidence_items.evidence_id"), nullable=False)
    evidence_role: Mapped[str] = mapped_column(String(20), nullable=False)
    display_order: Mapped[int] = mapped_column(default=0, nullable=False)


class CardFeedback(Base):
    __tablename__ = "card_feedback"
    __table_args__ = (CheckConstraint("choice IN ('accepted', 'postponed', 'irrelevant')", name="choice_valid"),)

    feedback_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    card_id: Mapped[UUID] = mapped_column(ForeignKey("evidence_cards.card_id"), nullable=False)
    client_id: Mapped[UUID] = mapped_column(ForeignKey("synthetic_clients.client_id"), nullable=False)
    choice: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(String(1000), nullable=False)
    demo_role: Mapped[str] = mapped_column(String(40), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
