"""Append-only safe-metadata system event journal."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.persistence.models.base import Base, JSONDocument


class SystemEvent(Base):
    __tablename__ = "system_events"
    __table_args__ = (
        CheckConstraint("phase IN ('started', 'succeeded', 'failed')", name="phase_valid"),
        CheckConstraint("duration_ms IS NULL OR duration_ms >= 0", name="duration_nonnegative"),
    )

    event_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    operation_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    event_type: Mapped[str] = mapped_column(String(120), nullable=False)
    phase: Mapped[str] = mapped_column(String(16), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    demo_role: Mapped[str | None] = mapped_column(String(40))
    snapshot_ids: Mapped[list] = mapped_column(JSONDocument, default=list, nullable=False)
    snapshot_versions: Mapped[list] = mapped_column(JSONDocument, default=list, nullable=False)
    analysis_run_id: Mapped[UUID | None] = mapped_column(Uuid)
    report_id: Mapped[UUID | None] = mapped_column(Uuid)
    import_report_id: Mapped[UUID | None] = mapped_column(Uuid)
    parameters_json: Mapped[dict] = mapped_column(JSONDocument, default=dict, nullable=False)
    outcome_code: Mapped[str | None] = mapped_column(String(100))
    duration_ms: Mapped[int | None]
    message_code: Mapped[str | None] = mapped_column(String(100))
    previous_event_id: Mapped[UUID | None] = mapped_column(Uuid)
