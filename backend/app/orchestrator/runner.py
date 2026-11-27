"""Task lifecycle: create → run graph in a worker thread → (interrupt for approvals) → resume → finish.

Persistence: LangGraph PostgresSaver (thread_id = task id) + our own tables. A per-task PostgreSQL advisory lock
guarantees that one task is never executed by two workers at once (duplicate approvals, double recovery)."""
from __future__ import annotations

import concurrent.futures as cf
import logging
import threading
import time
import zlib
from datetime import timedelta
from decimal import Decimal

from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from sqlalchemy import func, select, text

from .. import db as dbmod
from ..config import get_settings
from ..models import Approval, Budget, Checkpoint, Task
from .graph import build_graph
from .runtime import SEGMENTS, SimulatedCrash, emit, now, session

log = logging.getLogger("agents")

_lock = threading.Lock()
_pool: ConnectionPool | None = None
_graph = None
_executor: cf.ThreadPoolExecutor | None = None
FINAL = ("completed", "completed_with_errors", "failed", "budget_exhausted", "cancelled")


def graph():
    global _pool, _graph
    with _lock:
        if _graph is None:
            settings = get_settings()
            _pool = ConnectionPool(settings.psycopg_url, min_size=1, max_size=settings.worker_threads + 2, open=True,
                                   kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row})
            saver = PostgresSaver(_pool)
            saver.setup()
            _graph = build_graph().compile(checkpointer=saver)
        return _graph


def executor() -> cf.ThreadPoolExecutor:
    global _executor
    with _lock:
        if _executor is None:
            _executor = cf.ThreadPoolExecutor(max_workers=get_settings().worker_threads, thread_name_prefix="worker")
        return _executor


def shutdown() -> None:
    global _pool, _graph, _executor
    if _executor:
        _executor.shutdown(wait=True, cancel_futures=False)
    if _pool:
        _pool.close()
    _pool, _graph, _executor = None, None, None


def create_task(*, title: str, request: str, requested_by: str, options: dict | None = None,
                budget: dict | None = None, idempotency_key: str | None = None, source_event_id: str | None = None,
                scenario_id: str | None = None, is_evaluation: bool = False) -> tuple[Task, bool]:
    """Returns (task, created). Same idempotency key or source event id => the existing task, created=False."""
    settings = get_settings()
    with session() as s:
        for col, val in ((Task.idempotency_key, idempotency_key), (Task.source_event_id, source_event_id)):
            if val:
                existing = s.execute(select(Task).where(col == val)).scalar_one_or_none()
                if existing:
                    return existing, False
        b = budget or {}
        t = Task(title=title[:200], request=request, requested_by=requested_by, options=options or {},
                 idempotency_key=idempotency_key, source_event_id=source_event_id, scenario_id=scenario_id,
                 is_evaluation=is_evaluation, status="queued")
        s.add(t)
        s.flush()
        s.add(Budget(task_id=t.id, max_tool_calls=int(b.get("max_tool_calls") or settings.default_max_tool_calls),
                     max_cost_usd=Decimal(str(b.get("max_cost_usd") or settings.default_max_cost_usd)),
                     max_seconds=Decimal(str(b.get("max_seconds") or settings.default_max_seconds))))
        try:
            s.flush()
        except Exception:
            s.rollback()
            raise
        tid = t.id
    emit(tid, "task.created", title[:200], data={"requested_by": requested_by, "source_event_id": source_event_id,
                                                 "faults": bool((options or {}).get("faults")),
                                                 "crash_after": (options or {}).get("crash_after")})
    with session() as s:
        return s.get(Task, tid), True


def submit(task_id: str, resume: dict | None = None) -> cf.Future:
    return executor().submit(run_task, task_id, resume)


def _advisory_key(task_id: str) -> int:
    return zlib.crc32(task_id.encode())


def run_task(task_id: str, resume: dict | None = None) -> str:
    """Run (or continue) a task until it finishes or waits for approval. Returns the resulting status."""
    g = graph()
    cfg = {"configurable": {"thread_id": task_id}, "recursion_limit": 40}
    engine = dbmod.get_engine()
    with engine.connect() as lock_conn:
        got = lock_conn.execute(text("select pg_try_advisory_lock(:k)"), {"k": _advisory_key(task_id)}).scalar()
        if not got:
            emit(task_id, "run.skipped", "another worker is already running this task", level="warn")
            return "running"
        try:
            return _run_locked(g, cfg, task_id, resume)
        finally:
            lock_conn.execute(text("select pg_advisory_unlock(:k)"), {"k": _advisory_key(task_id)})
            lock_conn.commit()


def _run_locked(g, cfg: dict, task_id: str, resume: dict | None) -> str:
    with session() as s:
        t = s.get(Task, task_id)
        if t.status in FINAL:
            return t.status
        snapshot = g.get_state(cfg)
        if resume is not None:
            if t.status != "waiting_approval":
                return t.status
            inp = Command(resume=resume)
        elif snapshot.values and snapshot.next:
            inp = None  # continue from the last checkpoint (restart recovery)
        elif snapshot.values and not snapshot.next:
            inp = None
        else:
            inp = {"task_id": t.id, "request": t.request, "options": t.options or {}}
        resuming_from_checkpoint = inp is None and bool(snapshot.values)
        t.status = "running"
        t.started_at = t.started_at or now()
        t.heartbeat_at = now()
    if resuming_from_checkpoint:
        emit(task_id, "task.resumed_from_checkpoint", f"continuing at {', '.join(snapshot.next) or 'end'}",
             data={"checkpoint_id": snapshot.config["configurable"].get("checkpoint_id"), "next": list(snapshot.next)})
    elif resume is not None:
        emit(task_id, "task.resumed", "approvals decided; continuing", data={"by": resume.get("by")})
    else:
        emit(task_id, "task.started", "graph started")
    SEGMENTS[task_id] = time.monotonic()
    try:
        for chunk in g.stream(inp, cfg, stream_mode="updates"):
            for node in chunk:
                if node.startswith("__"):
                    continue
                _record_checkpoint(g, cfg, task_id, node)
    except SimulatedCrash as e:
        _record_checkpoint(g, cfg, task_id)
        emit(task_id, "worker.crashed", f"worker died after {e} (simulated); task left 'running' for recovery",
             level="error")
        _add_active_seconds(task_id)
        return "running"
    except Exception as e:  # noqa: BLE001 - any unexpected error fails the task visibly
        log.error("task failed", extra={"task": task_id, "exc_type": type(e).__name__})
        _add_active_seconds(task_id)
        with session() as s:
            t = s.get(Task, task_id)
            t.status, t.error, t.finished_at = "failed", f"{type(e).__name__}: {str(e)[:300]}", now()
        emit(task_id, "task.failed", f"{type(e).__name__}", level="error")
        return "failed"
    _add_active_seconds(task_id)
    _record_checkpoint(g, cfg, task_id)
    final = g.get_state(cfg)
    with session() as s:
        t = s.get(Task, task_id)
        if final.next:
            t.status = "waiting_approval"
            status = t.status
        else:
            v = final.values
            t.report = v.get("report")
            t.finished_at = now()
            if v.get("halted"):
                t.status = "budget_exhausted"
            elif v.get("errors"):
                t.status = "completed_with_errors"
            else:
                t.status = "completed"
            status = t.status
    if status == "waiting_approval":
        emit(task_id, "task.waiting_approval", "waiting for human approval", level="info")
    else:
        emit(task_id, f"task.{status}", f"task {status.replace('_', ' ')}",
             level="warn" if status != "completed" else "info")
    return status


def _add_active_seconds(task_id: str) -> None:
    start = SEGMENTS.pop(task_id, None)
    if start is None:
        return
    with session() as s:
        t = s.get(Task, task_id)
        t.active_seconds = Decimal(str(round(float(t.active_seconds or 0) + time.monotonic() - start, 3)))


def _record_checkpoint(g, cfg: dict, task_id: str, node: str | None = None) -> None:
    """Index every LangGraph checkpoint of this thread that is not indexed yet. The node that produced the
    checkpoint at step N is the `next` of the checkpoint at step N-1 (robust even if stream updates lag)."""
    from sqlalchemy.dialects.postgresql import insert

    history = sorted(g.get_state_history({"configurable": {"thread_id": task_id}}), key=lambda st: st.metadata.get("step", -1))
    with session() as s:
        known = set(s.execute(select(Checkpoint.checkpoint_id).where(Checkpoint.task_id == task_id)).scalars())
    prev = None
    new_rows = []
    for st in history:
        cid = st.config["configurable"].get("checkpoint_id")
        step = int(st.metadata.get("step", -1))
        if step >= 0 and prev is not None and cid not in known and prev.next and not prev.next[0].startswith("__"):
            v = st.values or {}
            summary = {"queue": v.get("queue"), "findings": sorted((v.get("findings") or {}).keys()),
                       "proposals": len(v.get("proposals") or []), "halted": v.get("halted"),
                       "decisions": {k: d.get("status") for k, d in (v.get("decisions") or {}).items()}}
            new_rows.append(dict(task_id=task_id, thread_id=task_id, checkpoint_id=cid, step=step,
                                 node=",".join(prev.next), next_nodes=list(st.next), state_summary=summary))
        prev = st
    with session() as s:
        for row in new_rows:
            inserted = s.execute(insert(Checkpoint).values(**row).on_conflict_do_nothing()
                                 .returning(Checkpoint.id)).scalar()
            if inserted:
                emit(task_id, "checkpoint.saved", f"after {row['node']} (step {row['step']})",
                     data={"checkpoint_id": row["checkpoint_id"], "node": row["node"], "step": row["step"]})
        t = s.get(Task, task_id)
        t.heartbeat_at = now()


class ApprovalError(Exception):
    pass


def decide(task_id: str, decisions: list[dict], decided_by: str) -> dict:
    """Record human decisions. Idempotent: an approval that is already decided is left unchanged.
    When no approval is pending any more, the task is resumed."""
    changed = []
    with session() as s:
        t = s.get(Task, task_id)
        if t is None:
            raise LookupError("task not found")
        pend = {a.id: a for a in s.execute(select(Approval).where(Approval.task_id == task_id)
                                            .with_for_update()).scalars()}
        for d in decisions:
            a = pend.get(d["approval_id"])
            if a is None:
                raise ApprovalError(f"approval {d['approval_id']} does not belong to this task")
            if a.status != "pending":
                continue
            a.status = "approved" if d["decision"] == "approve" else "rejected"
            a.decided_by, a.decision_note, a.decided_at = decided_by, (d.get("note") or "")[:500], now()
            changed.append((a.id, a.status, a.tool))
        remaining = sum(1 for a in pend.values() if a.status == "pending")
        status = t.status
    for aid, st, tool in changed:
        emit(task_id, f"approval.{st}", f"{tool} {st} by {decided_by}", data={"approval_id": aid, "by": decided_by})
    return {"changed": len(changed), "remaining": remaining, "should_resume": remaining == 0 and status == "waiting_approval"}


def recover(force: bool = False) -> list[str]:
    """Resume tasks whose worker died: status running/queued with a stale heartbeat (or all of them with force,
    e.g. at process start when no worker of this process can be running them)."""
    settings = get_settings()
    cutoff = now() - timedelta(seconds=settings.stale_after_seconds)
    with session() as s:
        q = select(Task.id).where(Task.status.in_(("running", "queued")))
        if not force:
            q = q.where(func.coalesce(Task.heartbeat_at, Task.created_at) < cutoff)
        ids = list(s.execute(q).scalars())
        for tid in ids:
            s.get(Task, tid).recoveries += 1
    for tid in ids:
        emit(tid, "task.recovering", "stale task picked up for recovery", level="warn")
        submit(tid)
    return ids
