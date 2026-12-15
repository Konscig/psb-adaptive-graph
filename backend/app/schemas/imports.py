"""Import preview and snapshot mutation request schemas."""

from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import Field, field_validator

from app.schemas.requests import StrictRequestModel


class ConfirmSnapshotRequest(StrictRequestModel):
    preview_id: UUID
    column_mapping: dict[str, str]
    snapshot_date: date
    accepted_warnings: list[str] = Field(default_factory=list)
    demo_role: Literal["administrator", "analysis"] = "administrator"

    @field_validator("column_mapping")
    @classmethod
    def validate_mapping_size(cls, value: dict[str, str]) -> dict[str, str]:
        if len(value) > 40:
            raise ValueError("At most 40 mapped columns are supported")
        return value


class RevisionChange(StrictRequestModel):
    source_client_id: str = Field(min_length=6, max_length=80)
    field: Literal[
        "display_name",
        "region",
        "segment",
        "city",
        "activity_type",
        "employee_count",
        "dms_state",
        "ns_state",
        "dms_connected_at",
        "dms_disconnected_at",
        "ns_connected_at",
        "ns_disconnected_at",
        "note",
    ]
    value: str | int | None


class SnapshotRevisionRequest(StrictRequestModel):
    expected_source_version: int = Field(ge=1)
    changes: list[RevisionChange] = Field(min_length=1, max_length=500)
    demo_role: Literal["administrator", "analysis"] = "administrator"
    origin: Literal["manual", "card_edit"] = "manual"


class SnapshotRollbackRequest(StrictRequestModel):
    expected_head_version: int = Field(ge=1)
    demo_role: Literal["administrator", "analysis"] = "administrator"


class SnapshotDeltaPreviewRequest(StrictRequestModel):
    preview_id: UUID


class SnapshotDeltaConfirmRequest(StrictRequestModel):
    preview_id: UUID
    expected_source_version: int = Field(ge=1)
    column_mapping: dict[str, str] = Field(default_factory=dict)
    snapshot_date: date | None = None
    accepted_warnings: list[str] = Field(default_factory=list)
    demo_role: Literal["administrator", "analysis"] = "administrator"

    @field_validator("column_mapping")
    @classmethod
    def validate_mapping_size(cls, value: dict[str, str]) -> dict[str, str]:
        if len(value) > 40:
            raise ValueError("At most 40 mapped columns are supported")
        return value
