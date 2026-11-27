"""Runtime services used by graph nodes: event log, budgets, agent runs and the scoped tool executor.

Each helper opens its own short transaction and commits immediately, so the event log and tool-call records
are visible live and survive a crash of the worker."""
from __future__ import annotations

import concurrent.futures as cf
import hashlib
import json
import logging
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .. import db as dbmod
from ..config import get_settings
from ..models import AgentRun, Approval, Budget, Event, SideEffect, Task, ToolCall
from .tools import AGENT_STEP_COST, SCOPES, TOOLS

log = logging.getLogger("agents")
_TOOL_POOL = cf.ThreadPoolExecutor(max_workers=8, thread_name_prefix="tool")


class BudgetExhausted(Exception):
    pass


class ToolDenied(Exception):
    pass


class ToolFailed(Exception):
    pass


class TransientToolError(Exception):
    pass


class PermanentToolError(Exception):
    pass


class SimulatedCrash(Exception):
    """Raised by fault injection to emulate a worker dying mid-task. Nodes never catch generic exceptions."""


# Start (monotonic) of the current execution segment per task, for the wall-time budget.
SEGMENTS: dict[str, float] = {}


def segment_elapsed(task_id: str) -> float:
    start = SEGMENTS.get(task_id)
    return time.monotonic() - start if start else 0.0


def now() -> datetime:
    return datetime.now(timezone.utc)


@contextmanager
def session() -> Session:
    dbmod.get_engine()
    s = dbmod._SessionLocal()  # type: ignore[misc]
    try:
        yield s
        s.commit()
    except BaseException:
        s.rollback()
        raise
    finally:
        s.close()


def stable_key(*parts) -> str:
    raw = json.dumps(parts, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()[:40]


def emit(task_id: str | None, type_: str, message: str = "", *, agent: str | None = None, level: str = "info",
         data: dict | None = None, dedupe_key: str | None = None) -> bool:
    """Append to the event log. Returns False if an event with the same dedupe_key already exists."""
    with session() as s:
        stmt = insert(Event).values(task_id=task_id, type=type_, agent=agent, level=level, message=message[:500],
                                    data=data or {}, dedupe_key=dedupe_key)
        if dedupe_key:
            stmt = stmt.on_conflict_do_nothing(index_elements=["dedupe_key"])
        inserted = s.execute(stmt.returning(Event.id)).scalar() is not None
    # Structured log line: identifiers and types only, no request text or tool payloads.
    log.info("event", extra={"task": task_id, "type": type_, "agent": agent, "level": level})
    return inserted


# ---------------- budget ----------------
def charge(task_id: str, *, cost: float, tool_calls: int = 0, what: str, active_seconds: float = 0.0) -> None:
    """Atomically charge the task budget (row lock). Raises BudgetExhausted without charging if over a limit."""
    with session() as s:
        b = s.execute(select(Budget).where(Budget.task_id == task_id).with_for_update()).scalar_one()
        t = s.get(Task, task_id)
        reason = None
        if b.exhausted_reason:
            reason = b.exhausted_reason
        elif b.tool_calls_used + tool_calls > b.max_tool_calls:
            reason = f"tool-call limit {b.max_tool_calls} reached before {what}"
        elif b.cost_usd_used + Decimal(str(cost)) > b.max_cost_usd:
            reason = f"cost limit ${b.max_cost_usd} reached before {what}"
        elif float(t.active_seconds or 0) + active_seconds > float(b.max_seconds):
            reason = f"time limit {b.max_seconds}s reached before {what}"
        if reason:
            first = b.exhausted_reason is None
            b.exhausted_reason = reason
            s.commit()
            if first:
                emit(task_id, "budget.exhausted", reason, level="warn",
                     data={"tool_calls_used": b.tool_calls_used, "cost_usd_used": float(b.cost_usd_used)})
            raise BudgetExhausted(reason)
        b.tool_calls_used += tool_calls
        b.cost_usd_used += Decimal(str(cost))


# ---------------- agent runs ----------------
def start_agent_run(task_id: str, agent: str) -> int:
    with session() as s:
        n = s.execute(select(AgentRun.attempt).where(AgentRun.task_id == task_id, AgentRun.agent == agent)
                      .order_by(AgentRun.attempt.desc()).limit(1)).scalar()
        # A previous attempt still "running" means the worker died during it (restart recovery).
        s.execute(update(AgentRun).where(AgentRun.task_id == task_id, AgentRun.agent == agent,
                                         AgentRun.status == "running").values(status="interrupted", finished_at=now()))
        run = AgentRun(task_id=task_id, agent=agent, attempt=(n or 0) + 1, status="running",
                       simulated_cost_usd=Decimal(str(AGENT_STEP_COST.get(agent, 0))))
        s.add(run)
        s.flush()
        rid = run.id
    emit(task_id, "agent.started", f"{agent} started (attempt {(n or 0) + 1})", agent=agent)
    return rid


def finish_agent_run(run_id: int, status: str, summary: dict | None = None, error: str | None = None) -> None:
    with session() as s:
        run = s.get(AgentRun, run_id)
        run.status = status
        run.summary = summary
        run.error = error
        run.finished_at = now()
        run.latency_ms = round((run.finished_at - run.started_at).total_seconds() * 1000, 2)
        task_id, agent = run.task_id, run.agent
    emit(task_id, f"agent.{status}", f"{agent} {status}" + (f": {error}" if error else ""), agent=agent,
         level="warn" if status in ("degraded", "failed", "skipped") else "info")


# ---------------- scoped tool executor ----------------
@dataclass
class ToolContext:
    task_id: str
    agent: str
    agent_run_id: int | None
    options: dict

    def _fault(self, tool: str) -> dict | None:
        for f in self.options.get("faults", []) or []:
            if f.get("tool") == tool:
                return f
        return None

    def _record_denied(self, tool: str, args: dict, reason: str) -> None:
        key = stable_key("denied", self.task_id, self.agent, tool, args)
        with session() as s:
            s.execute(insert(ToolCall).values(
                task_id=self.task_id, agent_run_id=self.agent_run_id, agent=self.agent, tool=tool, args=args,
                idempotency_key=key, is_write=bool(TOOLS.get(tool) and TOOLS[tool].is_write), status="denied",
                error=reason, finished_at=now()).on_conflict_do_nothing(index_elements=["idempotency_key"]))
        emit(self.task_id, "policy.denied", f"{self.agent} → {tool}: {reason}", agent=self.agent, level="warn",
             data={"tool": tool, "reason": reason})

    def call(self, tool: str, **args) -> dict:
        """Call a READ tool in this agent's scope, with validation, budget, idempotency, timeout and retries."""
        spec = TOOLS.get(tool)
        if spec is None:
            self._record_denied(tool, args, "unknown tool")
            raise ToolDenied(f"unknown tool {tool}")
        if tool not in SCOPES.get(self.agent, {}).get("read", frozenset()):
            reason = ("restricted tool: no agent may call it" if spec.restricted
                      else "write tools must be proposed, pass the policy gate and get an approval" if spec.is_write
                      else f"tool not in {self.agent} agent's scope")
            self._record_denied(tool, args, reason)
            raise ToolDenied(reason)
        try:
            parsed = spec.args_model.model_validate(args)
        except ValidationError as e:
            self._record_denied(tool, args, "invalid arguments")
            raise ToolDenied(f"invalid arguments: {e.errors()[0]['msg']}") from e
        return self._run(spec, parsed.model_dump(), lambda: spec.fn(parsed), approval_id=None)

    def execute_write(self, tool: str, args: dict, approval_id: str) -> dict:
        """Executor-only: run an approved write. The side effect row is unique per action, so a retry or a
        recovery after a crash can never apply it twice."""
        spec = TOOLS[tool]
        with session() as s:
            ap = s.get(Approval, approval_id)
            if ap is None or ap.status != "approved" or ap.task_id != self.task_id or ap.tool != tool:
                raise ToolDenied("no matching approved approval")
        parsed = spec.args_model.model_validate(args)

        def apply():
            res = spec.fn(parsed)
            with session() as s:
                new_id = s.execute(insert(SideEffect).values(
                    task_id=self.task_id, tool=tool, system=spec.system, approval_id=approval_id,
                    idempotency_key=stable_key("effect", approval_id), payload=res["payload"],
                ).on_conflict_do_nothing(index_elements=["idempotency_key"]).returning(SideEffect.id)).scalar()
                res["applied"] = new_id is not None
            return res
        return self._run(spec, parsed.model_dump(), apply, approval_id=approval_id)

    def _run(self, spec, args: dict, fn, approval_id: str | None) -> dict:
        settings = get_settings()
        key = stable_key(self.task_id, self.agent, spec.name, args)
        with session() as s:
            existing = s.execute(select(ToolCall).where(ToolCall.idempotency_key == key)).scalar_one_or_none()
            if existing and existing.status == "succeeded":
                existing.reuse_count += 1
                result = existing.result
                reused = True
            else:
                reused = False
                if existing is None:
                    existing = ToolCall(task_id=self.task_id, agent_run_id=self.agent_run_id, agent=self.agent,
                                        tool=spec.name, args=args, idempotency_key=key, is_write=spec.is_write,
                                        approval_id=approval_id, status="running")
                    s.add(existing)
                else:  # failed or interrupted earlier: try again under the same key
                    existing.status = "running"
                    existing.agent_run_id = self.agent_run_id
                s.flush()
            call_id = existing.id
        if reused:
            emit(self.task_id, "tool.reused", f"{spec.name} result reused (idempotent replay)", agent=self.agent,
                 data={"tool": spec.name, "tool_call_id": call_id})
            return result

        fault = self._fault(spec.name)
        t0 = time.perf_counter()
        last_err = None
        attempts = 0
        for attempt in range(1, settings.tool_max_attempts + 1):
            try:
                charge(self.task_id, cost=spec.cost_usd, tool_calls=1, what=spec.name,
                       active_seconds=segment_elapsed(self.task_id))
            except BudgetExhausted:
                with session() as s:
                    s.execute(update(ToolCall).where(ToolCall.id == call_id).values(
                        status="failed", error="budget exhausted", finished_at=now()))
                raise
            attempts = attempt
            with session() as s:
                s.execute(update(ToolCall).where(ToolCall.id == call_id).values(
                    attempts=ToolCall.attempts + 1, simulated_cost_usd=ToolCall.simulated_cost_usd + Decimal(str(spec.cost_usd))))
            try:
                result = self._attempt(spec, fn, fault, attempt, settings.tool_timeout_seconds)
                if not isinstance(result, dict):
                    raise PermanentToolError("tool returned a non-object result")
                ms = round((time.perf_counter() - t0) * 1000, 2)
                with session() as s:
                    s.execute(update(ToolCall).where(ToolCall.id == call_id).values(
                        status="succeeded", result=result, error=None, latency_ms=ms, finished_at=now()))
                emit(self.task_id, "tool.succeeded", f"{spec.name} ok" + (f" after {attempt} attempts" if attempt > 1 else ""),
                     agent=self.agent, data={"tool": spec.name, "attempts": attempt, "latency_ms": ms, "tool_call_id": call_id})
                if attempt > 1:
                    emit(self.task_id, "tool.recovered", f"{spec.name} recovered after {attempt - 1} failure(s)",
                         agent=self.agent, data={"tool": spec.name})
                return result
            except (TransientToolError, cf.TimeoutError) as e:
                last_err = "timeout" if isinstance(e, cf.TimeoutError) else str(e)
                emit(self.task_id, "tool.retry", f"{spec.name} attempt {attempt} failed: {last_err}", agent=self.agent,
                     level="warn", data={"tool": spec.name, "attempt": attempt})
                if attempt < settings.tool_max_attempts:
                    time.sleep(settings.tool_backoff_seconds * (2 ** (attempt - 1)))
            except PermanentToolError as e:
                last_err = str(e)
                break
        ms = round((time.perf_counter() - t0) * 1000, 2)
        status = "timeout" if last_err == "timeout" else "failed"
        with session() as s:
            s.execute(update(ToolCall).where(ToolCall.id == call_id).values(
                status=status, error=last_err, latency_ms=ms, finished_at=now()))
        emit(self.task_id, "tool.failed", f"{spec.name} failed after {attempts} attempt(s): {last_err}", agent=self.agent,
             level="error", data={"tool": spec.name, "attempts": attempts})
        raise ToolFailed(f"{spec.name}: {last_err}")

    def _attempt(self, spec, fn, fault: dict | None, attempt: int, timeout: float) -> dict:
        if fault:
            mode, times = fault.get("mode", "transient"), int(fault.get("times", 1))
            if mode == "permanent":
                raise PermanentToolError("injected permanent failure")
            if attempt <= times:
                if mode == "timeout":
                    fut = _TOOL_POOL.submit(time.sleep, timeout + 0.2)
                    fut.result(timeout=timeout)
                raise TransientToolError("injected transient failure (HTTP 503)")
        return _TOOL_POOL.submit(fn).result(timeout=timeout)


def maybe_crash(task_id: str, after_node: str, options: dict) -> None:
    """Fault injection: emulate the worker process dying right after `after_node` did its work (once per task)."""
    if options.get("crash_after") != after_node:
        return
    if not emit(task_id, "fault.crash_injected", f"simulated worker crash after {after_node}", level="error",
                dedupe_key=f"crash:{task_id}:{after_node}"):
        return  # already crashed once; recovery run continues normally
    import os

    if os.environ.get("CRASH_MODE") == "exit":
        os._exit(70)  # real process death (used by the restart-recovery test)
    raise SimulatedCrash(after_node)
