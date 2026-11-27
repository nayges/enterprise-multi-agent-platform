"""Typed API contracts (Pydantic). Unknown fields are rejected."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .orchestrator.tools import TOOLS

NODES = ("router", "sales", "support", "finance", "policy", "executor", "reporting")


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FaultSpec(_In):
    tool: str
    mode: Literal["transient", "timeout", "permanent"] = "transient"
    times: int = Field(default=1, ge=1, le=10)

    @field_validator("tool")
    @classmethod
    def known(cls, v):
        if v not in TOOLS:
            raise ValueError("unknown tool")
        return v


class MisbehaveSpec(_In):
    agent: Literal["sales", "support", "finance", "reporting"]
    tool: str = Field(max_length=80)
    args: dict = Field(default_factory=dict)


class TaskOptions(_In):
    """Fault injection for demos and tests (all optional, all off by default)."""
    faults: list[FaultSpec] = Field(default_factory=list, max_length=10)
    crash_after: Literal[NODES] | None = None  # type: ignore[valid-type]
    misbehave: MisbehaveSpec | None = None


class BudgetIn(_In):
    max_tool_calls: int | None = Field(default=None, ge=1, le=500)
    max_cost_usd: float | None = Field(default=None, gt=0, le=100)
    max_seconds: float | None = Field(default=None, gt=0, le=3600)


class TaskCreate(_In):
    title: str | None = Field(default=None, max_length=200)
    request: str = Field(min_length=3, max_length=4000)
    options: TaskOptions = Field(default_factory=TaskOptions)
    budget: BudgetIn = Field(default_factory=BudgetIn)


class InboundEvent(_In):
    """An event from another system (e.g. a webhook or n8n) that should start a task. `event_id` deduplicates."""
    event_id: str = Field(min_length=3, max_length=120, pattern=r"^[A-Za-z0-9._:-]+$")
    source: str = Field(min_length=2, max_length=60)
    title: str | None = Field(default=None, max_length=200)
    request: str = Field(min_length=3, max_length=4000)


class DecisionIn(_In):
    approval_id: str = Field(pattern=r"^apr_[0-9a-f]{16}$")
    decision: Literal["approve", "reject"]
    note: str | None = Field(default=None, max_length=500)


class ApproveIn(_In):
    """Either explicit per-approval decisions, or one decision for every pending approval of the task."""
    decisions: list[DecisionIn] = Field(default_factory=list, max_length=50)
    all: Literal["approve", "reject"] | None = None
    note: str | None = Field(default=None, max_length=500)


class TaskSummary(BaseModel):
    id: str
    title: str
    status: str
    requested_by: str
    scenario_id: str | None
    is_evaluation: bool
    recoveries: int
    created_at: datetime
    finished_at: datetime | None
    pending_approvals: int = 0
    tool_calls_used: int = 0
    cost_usd_used: float = 0.0
