"""Source registry and immutable observations."""

from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint, String, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.persistence.models.base import Base, JSONDocument


class DataSource(Base):
    __tablename__ = "data_sources"
    __table_args__ = (
        # T008/NC-07 (user word 2026-12-06 «Разрешить upload сейчас» — same decision
        # record as evidence.py:16 / sources.py:37 / domain/data_mode.py): data_sources
        # data_mode accepts 'upload'. SourceObservation FK (source_id,data_mode) — the
        # observation's 'upload' row resolves against the data_sources row with the same
        # data_mode; otherwise upload provenance fails at this table's check before
        # evidence_items (recorded boundary decision, not a silent schema change).
        CheckConstraint("data_mode IN ('synthetic','public','upload')", name="data_mode_valid"),
        UniqueConstraint("source_id", "data_mode"),
        ForeignKeyConstraint(
            ["package_id", "data_mode"],
            ["data_package_versions.package_id", "data_package_versions.data_mode"],
            name="fk_data_source_package_mode",
        ),
    )

    source_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    package_id: Mapped[UUID | None] = mapped_column(ForeignKey("data_package_versions.package_id"))
    data_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    source_name: Mapped[str] = mapped_column(String(240), nullable=False)
    canonical_url: Mapped[str | None] = mapped_column(String(2048))
    usage_note: Mapped[str | None] = mapped_column(String(500))
    source_sha256: Mapped[str | None] = mapped_column(String(64))
    metadata_json: Mapped[dict] = mapped_column(JSONDocument, default=dict, nullable=False)


class SourceObservation(Base):
    __tablename__ = "source_observations"
    __table_args__ = (
        CheckConstraint("data_mode IN ('synthetic','public','upload')", name="data_mode_valid"),
        UniqueConstraint("observation_id", "data_mode"),
        ForeignKeyConstraint(
            ["source_id", "data_mode"],
            ["data_sources.source_id", "data_sources.data_mode"],
            name="fk_observation_source_mode",
        ),
    )

    observation_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    source_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    data_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    locator: Mapped[str | None] = mapped_column(String(2048))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    as_of_date: Mapped[date | None] = mapped_column(Date)
    excerpt_sha256: Mapped[str | None] = mapped_column(String(64))
    source_sha256: Mapped[str | None] = mapped_column(String(64))
    metadata_json: Mapped[dict] = mapped_column(JSONDocument, default=dict, nullable=False)
    @property
    def upload_origin(self) -> str | None:
        return (self.metadata_json or {}).get("upload_origin")

    @upload_origin.setter
    def upload_origin(self, value: str | None) -> None:
        self.metadata_json = {**(self.metadata_json or {}), "upload_origin": value}
