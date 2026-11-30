"""Strict request models for synthetic reports and graph exports."""

from typing import Literal
from uuid import UUID

from pydantic import Field

from app.schemas.requests import StrictRequestModel


class ReportCreateRequest(StrictRequestModel):
    source_kind: Literal["coverage", "bundle"]
    snapshot_id: UUID
    run_id: UUID | None = None
    filters: dict[str, object] = Field(default_factory=dict)
    filters_hash: str = Field(pattern="^[0-9a-fA-F]{64}$")
    format: Literal["pdf", "pptx"]
    selected_fields: list[str] = Field(min_length=1, max_length=20)
    demo_role: Literal["analysis", "administrator"] = "analysis"


class GraphExportRequest(StrictRequestModel):
    snapshot_id: UUID
    filters: dict[str, object] = Field(default_factory=dict)
    filters_hash: str = Field(pattern="^[0-9a-fA-F]{64}$")
    group_by: Literal["region", "regional_center", "segment", "city", "activity_type"] = "region"
    level: Literal["groups", "clients"] = "clients"
    include_context: bool = False
    highlighted_client_id: str | None = Field(default=None, max_length=80, pattern="^DEMO-[A-Za-z0-9_-]+$")
    format: Literal["png", "svg", "pdf", "pptx"]
    selected_fields: list[Literal["group", "client_name", "present", "absent", "disconnected", "unknown", "total", "known_count", "observed_share", "context_products"]] = Field(min_length=1, max_length=10)
    demo_role: Literal["analysis", "administrator"] = "analysis"
