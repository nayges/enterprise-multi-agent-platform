"""Typed graph state. LangGraph stores it as a TypedDict; every node validates what it reads and writes through
these Pydantic models, so a malformed plan or proposal fails loudly instead of flowing downstream."""
from __future__ import annotations

from typing import Literal, TypedDict

from pydantic import BaseModel, ConfigDict, Field

Department = Literal["sales", "support", "finance"]


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PlannedAction(_M):
    type: Literal["update_stage", "reply_ticket", "issue_credit", "payment_reminders", "refund_duplicate"]
    opportunity_id: str | None = None
    stage: str | None = None
    ticket_id: str | None = None
    account_id: str | None = None
    amount_usd: float | None = Field(default=None, gt=0)


class Plan(_M):
    departments: list[Department] = Field(default_factory=list)
    account_ids: list[str] = Field(default_factory=list)
    actions: list[PlannedAction] = Field(default_factory=list)
    topics: list[str] = Field(default_factory=list)
    router: str = "rules"
    out_of_scope: bool = False
    notes: list[str] = Field(default_factory=list)


class Finding(_M):
    agent: str
    status: Literal["ok", "degraded", "skipped"] = "ok"
    headline: str = ""
    metrics: dict = Field(default_factory=dict)
    items: list[dict] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    flags: list[str] = Field(default_factory=list)


class Proposal(_M):
    key: str
    agent: str
    tool: str
    args: dict
    reason: str


class Decision(_M):
    status: Literal["denied", "pending", "approved", "rejected"]
    reason: str = ""
    approval_id: str | None = None
    decided_by: str | None = None


class GraphState(TypedDict, total=False):
    task_id: str
    request: str
    options: dict
    plan: dict
    queue: list[str]
    findings: dict[str, dict]
    proposals: list[dict]
    decisions: dict[str, dict]
    executed: dict[str, dict]
    errors: list[dict]
    halted: str | None
    report: dict | None
