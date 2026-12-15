"""Persisted report metadata and content hashes."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.persistence.models.base import Base, JSONDocument


class ReportArtifact(Base):
    __tablename__ = "report_artifacts"

    report_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("analysis_runs.run_id"), nullable=False)
    snapshot_versions: Mapped[list] = mapped_column(JSONDocument, nullable=False)
    filters_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    selected_fields: Mapped[list] = mapped_column(JSONDocument, nullable=False)
    format: Mapped[str] = mapped_column(String(10), nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    parameters_json: Mapped[dict] = mapped_column(JSONDocument, default=dict, nullable=False)
