"""Strict request contracts for evidence-card workflows."""

from typing import Literal
from uuid import UUID

from pydantic import Field, field_validator

from app.schemas.requests import StrictRequestModel


class CardRunRequest(StrictRequestModel):
    snapshot_id: UUID
    filters: dict[str, object] = Field(default_factory=dict)
    rules_version: str = Field(default="1", min_length=1, max_length=60)
    demo_role: Literal["analysis", "administrator"] = "analysis"


class CardFeedbackRequest(StrictRequestModel):
    choice: Literal["accepted", "postponed", "irrelevant"]
    reason: str = Field(min_length=1, max_length=1000)
    demo_role: Literal["analysis", "administrator"] = "analysis"

    @field_validator("reason")
    @classmethod
    def reason_must_contain_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Reason must contain non-whitespace text")
        return value
