"""Versioned data package manifests."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, String, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.persistence.models.base import Base, JSONDocument


class DataPackageVersion(Base):
    __tablename__ = "data_package_versions"
    __table_args__ = (
        UniqueConstraint("package_name", "version"),
        UniqueConstraint("package_id", "data_mode"),
        CheckConstraint("data_mode IN ('synthetic', 'public')", name="data_mode_valid"),
        CheckConstraint("length(manifest_sha256) = 64", name="manifest_hash_length"),
    )

    package_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    package_name: Mapped[str] = mapped_column(String(120), nullable=False)
    version: Mapped[str] = mapped_column(String(40), nullable=False)
    data_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    generator_version: Mapped[str | None] = mapped_column(String(60))
    seed: Mapped[int | None]
    manifest_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    manifest_json: Mapped[dict] = mapped_column(JSONDocument, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
