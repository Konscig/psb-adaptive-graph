"""Request contract for comparisons between two synthetic snapshots."""

from typing import Literal
from uuid import UUID

from pydantic import Field

from app.schemas.requests import StrictRequestModel


class ComparisonRequest(StrictRequestModel):
    left_snapshot_id: UUID
    right_snapshot_id: UUID
    filters: dict[str, object] = Field(default_factory=dict)
    demo_role: Literal["analysis", "administrator"] = "analysis"
