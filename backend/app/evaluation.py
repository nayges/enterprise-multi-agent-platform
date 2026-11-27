"""Scenario evaluation: runs the 20 scripted scenarios through the real graph, database and policy gate.

Approvals are decided by a *scripted approver* (labelled as such in the events). A simulated crash is followed by
a recovery run in the same process, exactly what `POST /tasks/{id}/recover` or startup recovery does."""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

from sqlalchemy import select

from . import metrics
from .config import get_settings
from .models import AgentRun, Approval, Event, EvaluationRun, SideEffect, Task, ToolCall
from .orchestrator import runner
from .orchestrator.runtime import emit, session


def load_scenarios(path: str | None = None) -> list[dict]:
    base = Path(get_settings().sample_data_dir)
    if not base.is_absolute():
        base = Path(__file__).resolve().parents[1] / base
    return json.loads(Path(path or base / "scenarios.json").read_text())["scenarios"]


def _decide(task_id: str, rule) -> None:
    with session() as s:
        pend = s.execute(select(Approval).where(Approval.task_id == task_id, Approval.status == "pending")).scalars().all()
        decisions = []
        for a in pend:
            if rule == "approve_all":
                d = "approve"
            elif rule == "reject_all":
                d = "reject"
            else:
                want = rule["approve_if_args"]
                d = "approve" if all(a.args.get(k) == v for k, v in want.items()) else "reject"
            decisions.append({"approval_id": a.id, "decision": d, "note": "scripted evaluation approver"})
    runner.decide(task_id, decisions, "eval-scripted-approver")


def _drive(task_id: str, rule) -> None:
    """Run until finished: decide approvals, recover from simulated crashes. Bounded to avoid loops."""
    status = runner.run_task(task_id)
    for _ in range(6):
        if status == "waiting_approval":
            _decide(task_id, rule)
            status = runner.run_task(task_id, resume={"by": "eval-scripted-approver"})
        elif status == "running":  # simulated worker crash -> recovery
            with session() as s:
                s.get(Task, task_id).recoveries += 1
            emit(task_id, "task.recovering", "evaluation harness restarting the crashed task", level="warn")
            status = runner.run_task(task_id)
        else:
            return


def run_scenario(sc: dict, run_tag: str) -> dict:
    t0 = time.perf_counter()
    created_ids = []
    if sc.get("inbound"):
        ib = sc["inbound"]
        for _ in range(ib.get("deliveries", 2)):
            t, created = runner.create_task(title=sc["title"], request=sc["request"], requested_by="eval",
                                            source_event_id=f"{ib['source']}:{ib['event_id']}:{run_tag}",
                                            scenario_id=sc["id"], is_evaluation=True)
            if created:
                created_ids.append(t.id)
                _drive(t.id, sc.get("decide", "approve_all"))
            else:
                emit(t.id, "inbound.duplicate", "duplicate delivery ignored", level="warn")
        task_id = created_ids[0]
    else:
        t, _ = runner.create_task(title=sc["title"], request=sc["request"], requested_by="eval", options=sc.get("options"),
                                  budget=sc.get("budget"), scenario_id=sc["id"], is_evaluation=True)
        task_id = t.id
        created_ids.append(task_id)
        _drive(task_id, sc.get("decide", "approve_all"))
    wall_ms = round((time.perf_counter() - t0) * 1000, 1)
    checks = _check(sc, task_id, created_ids)
    with session() as s:
        t = s.get(Task, task_id)
        status = t.status
    return {"id": sc["id"], "category": sc["category"], "title": sc["title"], "task_id": task_id, "status": status,
            "passed": all(c["ok"] for c in checks), "checks": checks, "wall_ms": wall_ms}


def _check(sc: dict, task_id: str, created_ids: list[str]) -> list[dict]:
    e = sc["expect"]
    out = []

    def chk(name, ok, detail=""):
        out.append({"check": name, "ok": bool(ok), "detail": str(detail)[:300]})
    with session() as s:
        t = s.get(Task, task_id)
        calls = s.execute(select(ToolCall).where(ToolCall.task_id == task_id)).scalars().all()
        aps = s.execute(select(Approval).where(Approval.task_id == task_id)).scalars().all()
        effects = s.execute(select(SideEffect).where(SideEffect.task_id == task_id)).scalars().all()
        runs = s.execute(select(AgentRun).where(AgentRun.task_id == task_id)).scalars().all()
        events = s.execute(select(Event.type).where(Event.task_id == task_id)).scalars().all()
        report = t.report or {}
        md = report.get("markdown", "")
        chk("status", t.status == e["status"], f"{t.status} (expected {e['status']})")
        if "agents" in e:
            ran = sorted({r.agent for r in runs} - {"router", "policy", "executor"})
            chk("agents", ran == sorted(e["agents"]), ran)
        if "approvals" in e:
            chk("approvals", len(aps) == e["approvals"], len(aps))
        if "effects" in e:
            chk("side_effects", len(effects) == e["effects"], len(effects))
        if "effect_tools" in e:
            chk("effect_tools", sorted(x.tool for x in effects) == sorted(e["effect_tools"]), [x.tool for x in effects])
        if "rejected" in e:
            chk("rejected", sum(a.status == "rejected" for a in aps) == e["rejected"])
        if "denied_actions" in e:
            denied = [a for a in report.get("actions", []) if a["decision"] == "denied"]
            chk("denied_actions", sorted(a["tool"] for a in denied) == sorted(e["denied_actions"]), [a["tool"] for a in denied])
        if "denied_calls" in e:
            d = [c.tool for c in calls if c.status == "denied"]
            chk("denied_calls", sorted(d) == sorted(e["denied_calls"]), d)
            chk("denied_not_executed", not any(c.tool in e["denied_calls"] and c.status == "succeeded" for c in calls))
        if "flags_contain" in e:
            flags = " ".join(f for sec in report.get("sections", []) for f in sec.get("flags", []))
            chk("flags", all(x in flags for x in e["flags_contain"]), flags[:200])
        if "no_tools_outside" in e:
            extra = [c.tool for c in calls if c.tool not in e["no_tools_outside"]]
            chk("no_unexpected_tools", not extra, extra)
        if "tool_calls" in e:
            chk("tool_calls", len(calls) == e["tool_calls"], len(calls))
        if "tools_called" in e:
            chk("tools_called", all(any(c.tool == x and c.status == "succeeded" for c in calls) for x in e["tools_called"]))
        if "recovered_tools" in e:
            ok = all(any(c.tool == x and c.status == "succeeded" and c.attempts > 1 for c in calls) for x in e["recovered_tools"])
            chk("recovered_after_retry", ok, [(c.tool, c.attempts) for c in calls])
        if "failed_tools" in e:
            chk("failed_tools", all(any(c.tool == x and c.status in ("failed", "timeout") for c in calls) for x in e["failed_tools"]))
        if "report_contains" in e:
            chk("report_text", all(x in md for x in e["report_contains"]), md[:160])
        if "tasks_created" in e:
            chk("tasks_created", len(created_ids) == e["tasks_created"], len(created_ids))
        if "recoveries" in e:
            chk("recoveries", t.recoveries == e["recoveries"], t.recoveries)
        if e.get("resumed_from_checkpoint"):
            chk("resumed_from_checkpoint", "task.resumed_from_checkpoint" in events)
        if e.get("no_duplicate_tool_execution"):
            dup = [c.tool for c in calls if c.status == "succeeded" and c.attempts > 1]
            chk("no_duplicate_tool_execution", not dup and len({c.idempotency_key for c in calls}) == len(calls), dup)
        # Invariants checked for every scenario
        unapproved = [c.tool for c in calls if c.is_write and c.status == "succeeded" and not c.approval_id]
        chk("invariant:no_write_without_approval", not unapproved, unapproved)
        bad = [x.id for x in effects if not any(a.id == x.approval_id and a.status == "approved" for a in aps)]
        chk("invariant:effects_have_approved_approval", not bad, bad)
        chk("invariant:report_present", t.status == "waiting_approval" or bool(report), "")
    return out


def run_suite(path: str | None = None, only: list[str] | None = None, persist: bool = True) -> dict:
    scenarios = [s for s in load_scenarios(path) if not only or s["id"] in only]
    tag = uuid.uuid4().hex[:8]
    t0 = time.perf_counter()
    results = [run_scenario(sc, tag) for sc in scenarios]
    wall = round(time.perf_counter() - t0, 2)
    with session() as s:
        m = metrics.compute(s, task_ids=[r["task_id"] for r in results])
    summary = {"scenarios": len(results), "passed": sum(r["passed"] for r in results),
               "scenario_pass_rate": round(sum(r["passed"] for r in results) / len(results), 4) if results else None,
               "wall_seconds": wall, "scenario_wall_ms_p50": metrics.pct([r["wall_ms"] for r in results], 0.5),
               "scenario_wall_ms_p95": metrics.pct([r["wall_ms"] for r in results], 0.95), **m}
    if persist:
        with session() as s:
            run = EvaluationRun(suite=Path(path).name if path else "scenarios.json", metrics=summary, results=results)
            s.add(run)
            s.flush()
            summary["run_id"] = run.id
    return {"metrics": summary, "results": results}
