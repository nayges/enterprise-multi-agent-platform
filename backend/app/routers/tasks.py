from __future__ import annotations

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session as DB

from ..config import Settings, get_settings
from ..db import get_session
from ..models import AgentRun, Approval, Budget, Checkpoint, SideEffect, Task, ToolCall
from ..orchestrator import runner
from ..schemas import ApproveIn, InboundEvent, TaskCreate
from ..security import Principal, require

router = APIRouter(prefix="/api", tags=["tasks"])


def _f(x):
    return float(x) if x is not None else None


def budget_out(b: Budget) -> dict:
    return {"max_tool_calls": b.max_tool_calls, "tool_calls_used": b.tool_calls_used,
            "max_cost_usd": _f(b.max_cost_usd), "cost_usd_used": _f(b.cost_usd_used),
            "max_seconds": _f(b.max_seconds), "exhausted_reason": b.exhausted_reason}


def approval_out(a: Approval) -> dict:
    return {"id": a.id, "task_id": a.task_id, "agent": a.agent, "tool": a.tool, "args": a.args, "reason": a.reason,
            "risk": a.risk, "status": a.status, "decided_by": a.decided_by, "decision_note": a.decision_note,
            "created_at": a.created_at, "decided_at": a.decided_at}


def task_summary(t: Task, pending: int = 0) -> dict:
    return {"id": t.id, "title": t.title, "status": t.status, "requested_by": t.requested_by,
            "scenario_id": t.scenario_id, "is_evaluation": t.is_evaluation, "recoveries": t.recoveries,
            "created_at": t.created_at, "finished_at": t.finished_at, "pending_approvals": pending,
            "tool_calls_used": t.budget.tool_calls_used if t.budget else 0,
            "cost_usd_used": _f(t.budget.cost_usd_used) if t.budget else 0.0}


def task_detail(db: DB, t: Task) -> dict:
    runs = db.execute(select(AgentRun).where(AgentRun.task_id == t.id).order_by(AgentRun.id)).scalars().all()
    calls = db.execute(select(ToolCall).where(ToolCall.task_id == t.id).order_by(ToolCall.id)).scalars().all()
    aps = db.execute(select(Approval).where(Approval.task_id == t.id).order_by(Approval.created_at)).scalars().all()
    cps = db.execute(select(Checkpoint).where(Checkpoint.task_id == t.id).order_by(Checkpoint.id)).scalars().all()
    effects = db.execute(select(SideEffect).where(SideEffect.task_id == t.id).order_by(SideEffect.id)).scalars().all()
    return {
        **task_summary(t, sum(1 for a in aps if a.status == "pending")),
        "request": t.request, "options": t.options, "plan": t.plan, "report": t.report, "error": t.error,
        "started_at": t.started_at, "heartbeat_at": t.heartbeat_at, "active_seconds": _f(t.active_seconds),
        "budget": budget_out(t.budget),
        "agent_runs": [{"id": r.id, "agent": r.agent, "attempt": r.attempt, "status": r.status, "summary": r.summary,
                        "error": r.error, "latency_ms": _f(r.latency_ms), "simulated_cost_usd": _f(r.simulated_cost_usd),
                        "started_at": r.started_at, "finished_at": r.finished_at} for r in runs],
        "tool_calls": [{"id": c.id, "agent": c.agent, "tool": c.tool, "args": c.args, "status": c.status,
                        "attempts": c.attempts, "reuse_count": c.reuse_count, "is_write": c.is_write,
                        "approval_id": c.approval_id, "error": c.error, "latency_ms": _f(c.latency_ms),
                        "simulated_cost_usd": _f(c.simulated_cost_usd), "created_at": c.created_at} for c in calls],
        "approvals": [approval_out(a) for a in aps],
        "checkpoints": [{"id": c.id, "checkpoint_id": c.checkpoint_id, "step": c.step, "node": c.node,
                         "next": c.next_nodes, "state": c.state_summary, "created_at": c.created_at} for c in cps],
        "side_effects": [{"id": e.id, "tool": e.tool, "system": e.system, "approval_id": e.approval_id,
                          "payload": e.payload, "created_at": e.created_at} for e in effects],
    }


def _get(db: DB, task_id: str) -> Task:
    t = db.get(Task, task_id)
    if t is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Task not found")
    return t


@router.post("/tasks", status_code=201)
def create_task(body: TaskCreate, response: Response, db: DB = Depends(get_session),
                idempotency_key: str | None = Header(default=None, max_length=120),
                p: Principal = Depends(require("operator"))):
    """Create a task and start it in the background. Repeating a request with the same `Idempotency-Key`
    returns the original task (HTTP 200) instead of creating a second one."""
    title = body.title or body.request[:80]
    t, created = runner.create_task(title=title, request=body.request, requested_by=p.name,
                                    options=body.options.model_dump(exclude_none=True),
                                    budget=body.budget.model_dump(exclude_none=True), idempotency_key=idempotency_key)
    if created:
        runner.submit(t.id)
    else:
        response.status_code = 200
    db.expire_all()
    return {**task_detail(db, _get(db, t.id)), "duplicate": not created}


@router.post("/events/inbound", status_code=201)
def inbound_event(body: InboundEvent, response: Response, db: DB = Depends(get_session),
                  p: Principal = Depends(require("operator"))):
    """Start a task from an external event (webhook / n8n). Duplicate deliveries of the same `event_id`
    are acknowledged with HTTP 200 and do not start a second task."""
    t, created = runner.create_task(title=body.title or f"{body.source}: {body.request[:60]}", request=body.request,
                                    requested_by=f"{p.name} via {body.source}"[:80], source_event_id=f"{body.source}:{body.event_id}")
    if created:
        runner.submit(t.id)
    else:
        from ..orchestrator.runtime import emit

        emit(t.id, "inbound.duplicate", f"duplicate delivery of {body.source}:{body.event_id} ignored", level="warn")
        response.status_code = 200
    return {"task_id": t.id, "duplicate": not created}


@router.get("/tasks")
def list_tasks(db: DB = Depends(get_session), status_: str | None = Query(default=None, alias="status"),
               include_eval: bool = False, limit: int = Query(default=50, ge=1, le=200),
               p: Principal = Depends(require("operator"))):
    q = select(Task).order_by(Task.created_at.desc()).limit(limit)
    if status_:
        q = q.where(Task.status == status_)
    if not include_eval:
        q = q.where(Task.is_evaluation.is_(False))
    tasks = db.execute(q).scalars().all()
    pend = dict(db.execute(select(Approval.task_id, func.count()).where(Approval.status == "pending")
                           .group_by(Approval.task_id)).all())
    return [task_summary(t, pend.get(t.id, 0)) for t in tasks]


@router.get("/tasks/{task_id}")
def get_task(task_id: str, db: DB = Depends(get_session), p: Principal = Depends(require("operator"))):
    return task_detail(db, _get(db, task_id))


@router.post("/tasks/{task_id}/approve")
def approve(task_id: str, body: ApproveIn, db: DB = Depends(get_session), p: Principal = Depends(require("approver")),
            settings: Settings = Depends(get_settings)):
    """Record human decisions for a task's pending approvals. Idempotent: deciding an already-decided approval is
    a no-op. When nothing is pending any more the task resumes from its checkpoint."""
    t = _get(db, task_id)
    if settings.app_mode == "production" and t.requested_by == p.name:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Requester cannot approve their own task")
    decisions = [d.model_dump() for d in body.decisions]
    if body.all:
        pend = db.execute(select(Approval.id).where(Approval.task_id == task_id, Approval.status == "pending")).scalars().all()
        decisions += [{"approval_id": a, "decision": body.all, "note": body.note} for a in pend]
    if not decisions and t.status != "waiting_approval":
        raise HTTPException(status.HTTP_409_CONFLICT, f"Task is {t.status}; nothing to approve")
    try:
        res = runner.decide(task_id, decisions, p.name)
    except runner.ApprovalError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e)) from e
    if res["should_resume"]:
        runner.submit(task_id, resume={"by": p.name})
    db.expire_all()
    return {**res, "task": task_detail(db, _get(db, task_id))}


@router.post("/tasks/{task_id}/recover")
def recover_task(task_id: str, db: DB = Depends(get_session), p: Principal = Depends(require("admin"))):
    """Resume a task whose worker died (status `running` but no worker holds its lock)."""
    t = _get(db, task_id)
    if t.status not in ("running", "queued"):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Task is {t.status}; nothing to recover")
    k = runner._advisory_key(task_id)
    free = db.execute(text("select pg_try_advisory_lock(:k)"), {"k": k}).scalar()
    if not free:
        raise HTTPException(status.HTTP_409_CONFLICT, "Task is being executed by a live worker")
    db.execute(text("select pg_advisory_unlock(:k)"), {"k": k})
    t.recoveries += 1
    db.commit()
    from ..orchestrator.runtime import emit

    emit(task_id, "task.recovering", f"manual recovery requested by {p.name}", level="warn")
    runner.submit(task_id)
    return {"task_id": task_id, "submitted": True}


@router.get("/approvals")
def list_approvals(db: DB = Depends(get_session), status_: str = Query(default="pending", alias="status"),
                   p: Principal = Depends(require("approver"))):
    q = select(Approval, Task.title).join(Task, Task.id == Approval.task_id).where(Task.is_evaluation.is_(False))
    if status_ != "all":
        q = q.where(Approval.status == status_)
    rows = db.execute(q.order_by(Approval.created_at.desc()).limit(200)).all()
    return [{**approval_out(a), "task_title": title} for a, title in rows]
