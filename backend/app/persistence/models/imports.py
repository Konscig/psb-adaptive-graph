"""Temporary import previews and durable validation reports."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.persistence.models.base import Base, JSONDocument


class ImportPreview(Base):
    __tablename__ = "import_previews"
    __table_args__ = (CheckConstraint("expires_at <= created_at + interval '30 minutes'", name="preview_ttl_max"),)

    preview_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    temporary_path: Mapped[str | None] = mapped_column(String(1024))
    upload_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    detected_columns: Mapped[list] = mapped_column(JSONDocument, default=list, nullable=False)
    proposed_mapping: Mapped[dict] = mapped_column(JSONDocument, default=dict, nullable=False)
    preview_json: Mapped[dict] = mapped_column(JSONDocument, nullable=False)
    issue_summary: Mapped[dict] = mapped_column(JSONDocument, default=dict, nullable=False)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ImportReport(Base):
    __tablename__ = "import_reports"

    import_report_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    preview_id: Mapped[UUID | None] = mapped_column(ForeignKey("import_previews.preview_id"))
    snapshot_id: Mapped[UUID | None] = mapped_column(ForeignKey("data_snapshots.snapshot_id"))
    counts: Mapped[dict] = mapped_column(JSONDocument, default=dict, nullable=False)
    accepted_warnings: Mapped[list] = mapped_column(JSONDocument, default=list, nullable=False)
    issues: Mapped[list] = mapped_column(JSONDocument, default=list, nullable=False)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
