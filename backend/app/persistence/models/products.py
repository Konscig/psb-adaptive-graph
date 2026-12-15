"""Product catalog and snapshot-specific product states."""

from datetime import date
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, Date, ForeignKey, ForeignKeyConstraint, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.persistence.models.base import Base, JSONDocument


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        UniqueConstraint("code"),
        CheckConstraint("product_kind IN ('nbs', 'bank')", name="product_kind_valid"),
        CheckConstraint("product_kind = 'bank' OR subtype IN ('DMS', 'NS')", name="nbs_kind_limited"),
    )

    product_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(80), nullable=False)
    product_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(240), nullable=False)
    subtype: Mapped[str | None] = mapped_column(String(40))
    dzo_id: Mapped[UUID | None] = mapped_column(ForeignKey("synthetic_clients.client_id"))
    metadata_json: Mapped[dict] = mapped_column(JSONDocument, default=dict, nullable=False)


class ClientProductState(Base):
    __tablename__ = "client_product_states"
    __table_args__ = (
        UniqueConstraint("profile_id", "product_id"),
        CheckConstraint("disconnected_at IS NULL OR connected_at IS NULL OR disconnected_at >= connected_at", name="disconnect_after_connect"),
        CheckConstraint(
            "disconnected_at IS NULL OR (is_present IS NOT NULL AND is_present = false)",
            name="disconnected_is_absent",
        ),
        CheckConstraint("data_mode IN ('synthetic','upload')", name="product_state_data_mode_allowed"),
        ForeignKeyConstraint(
            ["source_observation_id", "data_mode"],
            ["source_observations.observation_id", "source_observations.data_mode"],
            name="fk_product_state_observation_mode",
        ),
    )

    state_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    profile_id: Mapped[UUID] = mapped_column(ForeignKey("client_snapshot_profiles.profile_id"), nullable=False)
    product_id: Mapped[UUID] = mapped_column(ForeignKey("products.product_id"), nullable=False)
    is_present: Mapped[bool | None]
    connected_at: Mapped[date | None] = mapped_column(Date)
    disconnected_at: Mapped[date | None] = mapped_column(Date)
    source_observation_id: Mapped[UUID | None] = mapped_column(Uuid)
    data_mode: Mapped[str] = mapped_column(String(16), default="synthetic", nullable=False)


class ProductSnapshotState(Base):
    __tablename__ = "product_snapshot_states"
    __table_args__ = (UniqueConstraint("snapshot_id", "product_id"),)

    state_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    snapshot_id: Mapped[UUID] = mapped_column(ForeignKey("data_snapshots.snapshot_id"), nullable=False)
    product_id: Mapped[UUID] = mapped_column(ForeignKey("products.product_id"), nullable=False)
    source_status: Mapped[str | None] = mapped_column(String(80))
