"""Strict request contracts for aggregate DMS/NS analyses."""

from typing import Literal
from uuid import UUID

from pydantic import Field

from app.schemas.requests import StrictRequestModel


class BundleAnalysisRequest(StrictRequestModel):
    snapshot_id: UUID
    filters: dict[str, object] = Field(default_factory=dict)
    low_n: int = Field(ge=1, strict=True)
    demo_role: Literal["analysis", "administrator"] = "analysis"
