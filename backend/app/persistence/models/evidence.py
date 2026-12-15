"""Evidence with mode-bound source observations.

T008 (landed 2026-12-06 by explicit user word — question "Слово по T008+NC-07",
answer «Разрешить upload сейчас»; before that the plan-recorded blocker required
the user word to edit this code): `evidence_items.data_mode` accepts
'synthetic' AND 'upload' (upload = user-supplied document facts entered through
the confirm-write path with recorded provenance). PublicEvidenceItem stays
'public'-only; product_context_items.data_mode is intentionally untouched.
Upload provenance lives on SourceObservation.upload_origin / locator /
metadata_json (see sources.py, same decision record)."""

from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.persistence.models.base import Base, JSONDocument


class EvidenceItem(Base):
    __tablename__ = "evidence_items"
    __table_args__ = (
        CheckConstraint("link_status IN ('verified', 'uncertain', 'unlinked')", name="link_status_valid"),
        CheckConstraint("data_mode IN ('synthetic','upload')", name="evidence_data_mode_allowed"),
        ForeignKeyConstraint(
            ["source_observation_id", "data_mode"],
            ["source_observations.observation_id", "source_observations.data_mode"],
            name="fk_evidence_observation_mode",
        ),
    )

    evidence_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    profile_id: Mapped[UUID] = mapped_column(ForeignKey("client_snapshot_profiles.profile_id"), nullable=False)
    source_observation_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    data_mode: Mapped[str] = mapped_column(String(16), default="synthetic", nullable=False)
    evidence_kind: Mapped[str] = mapped_column(String(80), nullable=False)
    exact_excerpt: Mapped[str] = mapped_column(String(4000), nullable=False)
    locator: Mapped[str | None] = mapped_column(String(2048))
    as_of_date: Mapped[date | None] = mapped_column(Date)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    link_status: Mapped[str] = mapped_column(String(16), default="verified", nullable=False)
    link_basis: Mapped[str | None] = mapped_column(String(500))
    excerpt_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    metadata_json: Mapped[dict] = mapped_column(JSONDocument, default=dict, nullable=False)


class PublicEvidenceItem(Base):
    __tablename__ = "public_evidence_items"
    __table_args__ = (
        CheckConstraint("data_mode = 'public'", name="public_evidence_only"),
        CheckConstraint("link_status IN ('verified', 'uncertain')", name="link_status_valid"),
        ForeignKeyConstraint(
            ["source_observation_id", "data_mode"],
            ["source_observations.observation_id", "source_observations.data_mode"],
            name="fk_public_evidence_observation_mode",
        ),
    )

    public_evidence_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(ForeignKey("public_organizations.organization_id"), nullable=False)
    source_observation_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    data_mode: Mapped[str] = mapped_column(String(16), default="public", nullable=False)
    fact_kind: Mapped[str] = mapped_column(String(100), nullable=False)
    fact_value: Mapped[dict] = mapped_column(JSONDocument, nullable=False)
    exact_excerpt: Mapped[str] = mapped_column(String(4000), nullable=False)
    locator: Mapped[str | None] = mapped_column(String(2048))
    as_of_date: Mapped[date | None] = mapped_column(Date)
    reporting_period: Mapped[str | None] = mapped_column(String(100))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    link_status: Mapped[str] = mapped_column(String(16), nullable=False)
    link_basis: Mapped[str | None] = mapped_column(String(500))
    source_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    excerpt_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    usage_note: Mapped[str | None] = mapped_column(String(500))


class ProductContextItem(Base):
    __tablename__ = "product_context_items"
    __table_args__ = (
        CheckConstraint("data_mode IN ('synthetic', 'public')", name="data_mode_valid"),
        ForeignKeyConstraint(
            ["source_observation_id", "data_mode"],
            ["source_observations.observation_id", "source_observations.data_mode"],
            name="fk_product_context_observation_mode",
        ),
    )

    context_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    product_id: Mapped[UUID] = mapped_column(ForeignKey("products.product_id"), nullable=False)
    source_observation_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    data_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    exact_excerpt: Mapped[str] = mapped_column(String(4000), nullable=False)
    locator: Mapped[str | None] = mapped_column(String(2048))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    excerpt_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
