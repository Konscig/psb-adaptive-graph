"""Synthetic clients and snapshot-specific profiles."""

from uuid import UUID, uuid4

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.persistence.models.base import Base, JSONDocument


class SyntheticClient(Base):
    __tablename__ = "synthetic_clients"
    __table_args__ = (
        UniqueConstraint("source_client_id"),
        CheckConstraint("source_client_id LIKE 'DEMO-%'", name="demo_source_client_id"),
        CheckConstraint("inn IS NULL OR is_valid_synthetic_inn(inn)", name="synthetic_inn_valid"),
    )

    client_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    source_client_id: Mapped[str] = mapped_column(String(80), nullable=False)
    inn: Mapped[str | None] = mapped_column(String(15))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ClientSnapshotProfile(Base):
    __tablename__ = "client_snapshot_profiles"
    __table_args__ = (UniqueConstraint("snapshot_id", "client_id"),)

    profile_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    snapshot_id: Mapped[UUID] = mapped_column(ForeignKey("data_snapshots.snapshot_id"), nullable=False)
    client_id: Mapped[UUID] = mapped_column(ForeignKey("synthetic_clients.client_id"), nullable=False)
    display_name: Mapped[str] = mapped_column(String(240), nullable=False)
    region: Mapped[str | None] = mapped_column(String(120))
    segment: Mapped[str | None] = mapped_column(String(120))
    city: Mapped[str | None] = mapped_column(String(120))
    activity_type: Mapped[str | None] = mapped_column(String(200))
    employee_count: Mapped[int | None]
    attributes_json: Mapped[dict] = mapped_column(JSONDocument, default=dict, nullable=False)
