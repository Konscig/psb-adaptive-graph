"""Public legal entities, intentionally separate from synthetic clients."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, String, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.persistence.models.base import Base


class PublicOrganization(Base):
    __tablename__ = "public_organizations"
    __table_args__ = (UniqueConstraint("inn"),)

    organization_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    inn: Mapped[str] = mapped_column(String(12), nullable=False)
    legal_name: Mapped[str] = mapped_column(String(500), nullable=False)
    ogrn: Mapped[str | None] = mapped_column(String(15))
    registry_status: Mapped[str | None] = mapped_column(String(100))
    region: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
