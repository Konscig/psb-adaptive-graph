"""Immutable synthetic data snapshots."""

from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, String, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.persistence.models.base import Base, JSONDocument


class DataSnapshot(Base):
    __tablename__ = "data_snapshots"
    __table_args__ = (
        UniqueConstraint("snapshot_date", "version"),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("length(content_sha256) = 64", name="content_hash_length"),
    )

    snapshot_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    snapshot_date: Mapped[date] = mapped_column(Date, nullable=False)
    version: Mapped[int] = mapped_column(nullable=False)
    parent_snapshot_id: Mapped[UUID | None] = mapped_column(ForeignKey("data_snapshots.snapshot_id"))
    package_id: Mapped[UUID | None] = mapped_column(ForeignKey("data_package_versions.package_id"))
    import_report_id: Mapped[UUID | None] = mapped_column(Uuid)
    source_kind: Mapped[str] = mapped_column(String(30), nullable=False)
    source_filename: Mapped[str | None] = mapped_column(String(255))
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    confirmed_by_demo_role: Mapped[str] = mapped_column(String(40), nullable=False)
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    change_set_json: Mapped[dict] = mapped_column(JSONDocument, default=dict, nullable=False)
