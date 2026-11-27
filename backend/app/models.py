"""ORM models: Task, Budget, AgentRun, ToolCall, Checkpoint, Approval, Event (+ simulated side effects, eval runs).

LangGraph's own checkpoint tables (managed by PostgresSaver) hold the graph state; the `checkpoints_index`
table here records which LangGraph checkpoint was written after which node, so the UI and audits can link them."""
from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (BigInteger, Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, Numeric, String,
                        Text, UniqueConstraint, func)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base

TASK_STATUSES = ("queued", "running", "waiting_approval", "completed", "completed_with_errors", "failed",
                 "budget_exhausted", "cancelled")
AGENTS = ("router", "sales", "support", "finance", "reporting", "policy", "executor")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def _in(col: str, values) -> str:
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (CheckConstraint(_in("status", TASK_STATUSES), name="ck_task_status"),
                      Index("ix_tasks_status_heartbeat", "status", "heartbeat_at"))

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("tsk"))
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    request: Mapped[str] = mapped_column(Text, nullable=False)
    requested_by: Mapped[str] = mapped_column(String(80), nullable=False, default="demo-operator")
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="queued")
    idempotency_key: Mapped[str | None] = mapped_column(String(120), unique=True)
    source_event_id: Mapped[str | None] = mapped_column(String(120), unique=True)
    scenario_id: Mapped[str | None] = mapped_column(String(40))
    is_evaluation: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    options: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    plan: Mapped[dict | None] = mapped_column(JSONB)
    report: Mapped[dict | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
    recoveries: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    active_seconds: Mapped[float] = mapped_column(Numeric(10, 3), nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    budget: Mapped[Budget] = relationship(back_populates="task", uselist=False, lazy="selectin")


class Budget(Base):
    __tablename__ = "budgets"
    __table_args__ = (
        CheckConstraint("max_tool_calls > 0 AND max_cost_usd > 0 AND max_seconds > 0", name="ck_budget_limits"),
        CheckConstraint("tool_calls_used >= 0 AND cost_usd_used >= 0", name="ck_budget_used"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), unique=True, nullable=False)
    max_tool_calls: Mapped[int] = mapped_column(Integer, nullable=False)
    max_cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False)
    max_seconds: Mapped[float] = mapped_column(Numeric(10, 3), nullable=False)
    tool_calls_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_usd_used: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False, default=0)
    exhausted_reason: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    task: Mapped[Task] = relationship(back_populates="budget")


class AgentRun(Base):
    __tablename__ = "agent_runs"
    __table_args__ = (
        CheckConstraint(_in("status", ("running", "succeeded", "degraded", "failed", "skipped", "interrupted")), name="ck_agent_run_status"),
        CheckConstraint(_in("agent", AGENTS), name="ck_agent_run_agent"),
        UniqueConstraint("task_id", "agent", "attempt", name="uq_agent_run_attempt"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True)
    agent: Mapped[str] = mapped_column(String(20), nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="running")
    summary: Mapped[dict | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
    simulated_cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False, default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    latency_ms: Mapped[float | None] = mapped_column(Numeric(12, 2))


class Approval(Base):
    __tablename__ = "approvals"
    __table_args__ = (CheckConstraint(_in("status", ("pending", "approved", "rejected")), name="ck_approval_status"),)
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("apr"))
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True)
    action_key: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    agent: Mapped[str] = mapped_column(String(20), nullable=False)
    tool: Mapped[str] = mapped_column(String(80), nullable=False)
    args: Mapped[dict] = mapped_column(JSONB, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    risk: Mapped[str] = mapped_column(String(10), nullable=False, default="medium")
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="pending")
    decided_by: Mapped[str | None] = mapped_column(String(80))
    decision_note: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ToolCall(Base):
    __tablename__ = "tool_calls"
    __table_args__ = (
        CheckConstraint(_in("status", ("running", "succeeded", "failed", "denied", "timeout")), name="ck_tool_call_status"),
        Index("ix_tool_calls_task", "task_id", "created_at"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False)
    agent_run_id: Mapped[int | None] = mapped_column(ForeignKey("agent_runs.id", ondelete="SET NULL"))
    agent: Mapped[str] = mapped_column(String(20), nullable=False)
    tool: Mapped[str] = mapped_column(String(80), nullable=False)
    args: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # Same task + agent + tool + arguments => same key. A succeeded call is never executed twice (recovery reuses it).
    idempotency_key: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    is_write: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    approval_id: Mapped[str | None] = mapped_column(ForeignKey("approvals.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="running")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reuse_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    result: Mapped[dict | None] = mapped_column(JSONB)
    simulated_cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False, default=0)
    latency_ms: Mapped[float | None] = mapped_column(Numeric(12, 2))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Checkpoint(Base):
    """Index of LangGraph checkpoints written for a task (the state itself lives in LangGraph's tables)."""
    __tablename__ = "checkpoints_index"
    __table_args__ = (UniqueConstraint("thread_id", "checkpoint_id", name="uq_checkpoint"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True)
    thread_id: Mapped[str] = mapped_column(String(60), nullable=False)
    checkpoint_id: Mapped[str] = mapped_column(String(80), nullable=False)
    step: Mapped[int] = mapped_column(Integer, nullable=False)
    node: Mapped[str] = mapped_column(String(40), nullable=False)
    next_nodes: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    state_summary: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Event(Base):
    """Append-only event log. `dedupe_key` makes inbound/duplicate events idempotent."""
    __tablename__ = "events"
    __table_args__ = (Index("ix_events_task_id", "task_id", "id"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    task_id: Mapped[str | None] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"))
    type: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    agent: Mapped[str | None] = mapped_column(String(20))
    level: Mapped[str] = mapped_column(String(10), nullable=False, default="info")
    message: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    data: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    dedupe_key: Mapped[str | None] = mapped_column(String(160), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class SideEffect(Base):
    """Simulated writes to external systems (CRM, helpdesk outbox, billing). Nothing leaves this database."""
    __tablename__ = "side_effects"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False, index=True)
    tool: Mapped[str] = mapped_column(String(80), nullable=False)
    system: Mapped[str] = mapped_column(String(40), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    approval_id: Mapped[str] = mapped_column(ForeignKey("approvals.id", ondelete="RESTRICT"), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class EvaluationRun(Base):
    __tablename__ = "evaluation_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    suite: Mapped[str] = mapped_column(String(80), nullable=False)
    metrics: Mapped[dict] = mapped_column(JSONB, nullable=False)
    results: Mapped[list] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
