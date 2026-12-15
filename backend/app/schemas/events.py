"""Strict interaction event requests for the append-only event journal."""

from typing import Literal
from uuid import UUID

from pydantic import Field, model_validator

from app.schemas.requests import StrictRequestModel


class EventInteractionRequest(StrictRequestModel):
    event_type: Literal[
        "ui.role_changed",
        "ui.snapshot_selected",
        "ui.filters_changed",
        "cards.opened",
        "ui.mode_selected",
        "public.mode_selected",
        "public.organization_opened",
    ]
    demo_role: Literal["analysis", "administrator"]
    snapshot_id: UUID | None = None
    snapshot_version: int | None = Field(default=None, ge=1)
    filters_hash: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{64}$")
    resource_id: UUID | None = None
    data_mode: Literal["synthetic", "public"] = "synthetic"

    @model_validator(mode="after")
    def validate_event_parameters(self):
        if self.event_type == "ui.snapshot_selected" and (self.snapshot_id is None or self.snapshot_version is None):
            raise ValueError("Snapshot selection requires snapshot_id and snapshot_version")
        if self.event_type == "ui.filters_changed" and (self.snapshot_id is None or self.filters_hash is None):
            raise ValueError("Filter change requires snapshot_id and filters_hash")
        if self.event_type == "cards.opened" and self.resource_id is None:
            raise ValueError("Card opening requires resource_id")
        if self.event_type == "public.organization_opened" and (self.resource_id is None or self.data_mode != "public"):
            raise ValueError("Public organization opening requires a public resource_id")
        if self.event_type == "public.mode_selected" and self.data_mode != "public":
            raise ValueError("Public mode selection requires data_mode=public")
        if self.event_type in {"ui.role_changed", "ui.snapshot_selected", "ui.filters_changed", "cards.opened"} and self.data_mode != "synthetic":
            raise ValueError("This interaction is available only in synthetic mode")
        return self
