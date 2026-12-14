"""Strict model output and API contracts for company agent results."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class AgentProposalDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product_code: str = Field(max_length=60)
    reason: str = Field(min_length=8, max_length=180)
    question: str = Field(min_length=8, max_length=140)


class AgentDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    summary: str = Field(min_length=20, max_length=280)
    proposals: list[AgentProposalDraft] = Field(default_factory=list, max_length=4)
    uncertainties: list[str] = Field(default_factory=list, max_length=3)


class AgentProposal(BaseModel):
    product_code: str
    product_name: str
    client_state: Literal["absent", "disconnected", "unknown", "not_observed"]
    reason: str
    question: str


class AgentFact(BaseModel):
    label: str
    value: str
    source_ids: list[str]


class AgentSource(BaseModel):
    source_id: str
    name: str
    locator: str | None = None
    url: str | None = None


class AgentTraceStep(BaseModel):
    index: int
    node: str
    tool: str | None = None
    initiator: Literal["policy", "model", "graph"]
    arguments: dict = Field(default_factory=dict)
    status: str
    output_summary: str | None = None
    sources: list[str] = Field(default_factory=list)
    duration_ms: int = 0


class AgentResult(BaseModel):
    run_id: UUID | None = None
    agent_version: str
    model: str
    kind: Literal["analysis", "chat"]
    status: Literal["succeeded", "partial"]
    summary: str
    proposals: list[AgentProposal]
    confirmed_facts: list[AgentFact]
    uncertainties: list[str]
    sources: list[AgentSource]
    trace: list[AgentTraceStep]
    public_search_status: Literal["checked", "cached", "unavailable", "not_used"]
