"""Offline-only AI evaluation experiment records."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.persistence.models.base import Base, JSONDocument


class AIExperiment(Base):
    __tablename__ = "ai_experiments"
    __table_args__ = (CheckConstraint("decision IN ('accepted', 'rejected', 'inconclusive')", name="decision_valid"),)

    experiment_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    hypothesis_id: Mapped[str] = mapped_column(String(100), nullable=False)
    baseline_version: Mapped[str] = mapped_column(String(60), nullable=False)
    model_id: Mapped[str] = mapped_column(String(200), nullable=False)
    model_hash: Mapped[str | None] = mapped_column(String(128))
    runtime_version: Mapped[str] = mapped_column(String(100), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(60), nullable=False)
    generation_parameters: Mapped[dict] = mapped_column(JSONDocument, default=dict, nullable=False)
    dataset_version: Mapped[str] = mapped_column(String(60), nullable=False)
    dataset_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    seed: Mapped[int] = mapped_column(nullable=False)
    metrics: Mapped[dict] = mapped_column(JSONDocument, nullable=False)
    acceptance_criterion: Mapped[dict] = mapped_column(JSONDocument, nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(String(1000), nullable=False)
    report_path: Mapped[str | None] = mapped_column(String(1024))
    report_hash: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
