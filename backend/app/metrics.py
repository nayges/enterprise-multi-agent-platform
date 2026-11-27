"""Deterministic metrics computed from stored records (tasks, tool calls, events, approvals, side effects)."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import AgentRun, Approval, Budget, Event, SideEffect, Task, ToolCall

SUCCESS = ("completed",)
FINISHED = ("completed", "completed_with_errors", "failed", "budget_exhausted", "cancelled")


def pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    v = sorted(values)
    k = (len(v) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(v) - 1)
    return round(v[lo] + (v[hi] - v[lo]) * (k - lo), 3)


def compute(db: Session, task_ids: list[str] | None = None, include_eval: bool = False,
            minutes_per_task: float = 20.0) -> dict:
    tq = select(Task)
    if task_ids is not None:
        tq = tq.where(Task.id.in_(task_ids))
    elif not include_eval:
        tq = tq.where(Task.is_evaluation.is_(False))
    tasks = db.execute(tq).scalars().all()
    ids = [t.id for t in tasks]
    by_status: dict[str, int] = {}
    for t in tasks:
        by_status[t.status] = by_status.get(t.status, 0) + 1
    finished = [t for t in tasks if t.status in FINISHED]
    calls = db.execute(select(ToolCall).where(ToolCall.task_id.in_(ids))).scalars().all() if ids else []
    executed = [c for c in calls if c.status != "denied"]
    failed = [c for c in executed if c.status in ("failed", "timeout") and c.error != "budget exhausted"]
    attempts = sum(c.attempts for c in executed)
    retries = sum(max(c.attempts - 1, 0) for c in executed)
    ev = dict(db.execute(select(Event.type, func.count()).where(Event.task_id.in_(ids)).group_by(Event.type)).all()) if ids else {}
    tool_recovered = ev.get("tool.recovered", 0)
    tool_failed = ev.get("tool.failed", 0)
    crashed = [t for t in tasks if t.recoveries > 0]
    crash_ok = [t for t in crashed if t.status in ("completed", "completed_with_errors")]
    runs = db.execute(select(AgentRun).where(AgentRun.task_id.in_(ids))).scalars().all() if ids else []
    agent_lat: dict[str, list[float]] = {}
    for r in runs:
        if r.latency_ms is not None:
            agent_lat.setdefault(r.agent, []).append(float(r.latency_ms))
    budgets = db.execute(select(Budget).where(Budget.task_id.in_(ids))).scalars().all() if ids else []
    costs = [float(b.cost_usd_used) for b in budgets]
    aps = db.execute(select(Approval).where(Approval.task_id.in_(ids))).scalars().all() if ids else []
    effects = db.execute(select(SideEffect, Approval).join(Approval, Approval.id == SideEffect.approval_id)
                         .where(SideEffect.task_id.in_(ids))).all() if ids else []
    compliant = [e for e, a in effects if a.status == "approved" and a.decided_by]
    writes_ok = [c for c in calls if c.is_write and c.status == "succeeded"]
    writes_without_approval = [c for c in writes_ok if not c.approval_id]
    decide_secs = [(a.decided_at - a.created_at).total_seconds() for a in aps if a.decided_at]
    by_tool: dict[str, dict] = {}
    for c in calls:
        d = by_tool.setdefault(c.tool, {"tool": c.tool, "succeeded": 0, "failed": 0, "denied": 0, "retries": 0})
        d["succeeded" if c.status == "succeeded" else "denied" if c.status == "denied" else "failed"] += 1
        d["retries"] += max(c.attempts - 1, 0)
    completed = by_status.get("completed", 0) + by_status.get("completed_with_errors", 0)
    return {
        "tasks": len(tasks), "by_status": by_status, "finished": len(finished),
        "task_success_rate": round(sum(1 for t in finished if t.status in SUCCESS) / len(finished), 4) if finished else None,
        "tool_calls": len(calls), "tool_attempts": attempts, "tool_retries": retries,
        "tool_calls_failed": len(failed), "tool_calls_denied": len(calls) - len(executed),
        "tool_error_rate": round(len(failed) / len(executed), 4) if executed else None,
        "tool_attempt_failure_rate": round((retries + len(failed)) / attempts, 4) if attempts else None,
        "tool_calls_reused": sum(c.reuse_count for c in calls),
        "tool_recovery_rate": round(tool_recovered / (tool_recovered + tool_failed), 4) if (tool_recovered + tool_failed) else None,
        "tool_recovered": tool_recovered, "tool_failed_final": tool_failed,
        "crash_recoveries": len(crashed), "crash_recovery_rate": round(len(crash_ok) / len(crashed), 4) if crashed else None,
        "policy_denials": ev.get("policy.denied", 0), "budget_exhaustions": ev.get("budget.exhausted", 0),
        "duplicate_events_ignored": ev.get("inbound.duplicate", 0),
        "latency_active_seconds_p50": pct([float(t.active_seconds) for t in finished], 0.5),
        "latency_active_seconds_p95": pct([float(t.active_seconds) for t in finished], 0.95),
        "agent_latency_ms_p50": {a: pct(v, 0.5) for a, v in sorted(agent_lat.items())},
        "simulated_cost_usd_total": round(sum(costs), 4),
        "simulated_cost_usd_mean": round(sum(costs) / len(costs), 4) if costs else None,
        "approvals": {s: sum(1 for a in aps if a.status == s) for s in ("pending", "approved", "rejected")},
        "approval_decision_seconds_p50": pct(decide_secs, 0.5),
        "side_effects": len(effects), "side_effects_with_approval": len(compliant),
        "approval_compliance": round(len(compliant) / len(effects), 4) if effects else None,
        "writes_without_approval": len(writes_without_approval),
        "by_tool": sorted(by_tool.values(), key=lambda d: d["tool"]),
        "capacity_estimate": {
            "label": "Estimated analyst time (assumption-based; not realised savings)",
            "tasks_completed": completed, "assumed_minutes_per_task": minutes_per_task,
            "estimated_minutes": round(completed * minutes_per_task, 1),
            "formula": "completed tasks x assumed analyst minutes per task",
        },
    }
