import threading

from sqlalchemy import select, text

from app.db import get_engine
from app.models import AgentRun, Approval, Checkpoint, Event, SideEffect, Task, ToolCall
from app.orchestrator import runner
from app.orchestrator.runtime import session
from conftest import make_task


def task(tid) -> Task:
    with session() as s:
        return s.get(Task, tid)


def rows(model, tid):
    with session() as s:
        return s.execute(select(model).where(model.task_id == tid).order_by(model.id)).scalars().all()


def etypes(tid):
    return [e.type for e in rows(Event, tid)]


def test_cross_functional_brief_runs_all_agents_and_checkpoints():
    tid = make_task("Prepare the weekly cross-functional brief for Northwind.")
    assert runner.run_task(tid) == "completed"
    t = task(tid)
    assert [s["agent"] for s in t.report["sections"]] == ["sales", "support", "finance"]
    assert t.report["kpis"]["accounts"] == 1
    assert "Consolidated report" in t.report["markdown"]
    agents = [r.agent for r in rows(AgentRun, tid)]
    assert agents == ["router", "sales", "support", "finance", "policy", "reporting"]
    nodes = [c.node for c in rows(Checkpoint, tid)]
    assert nodes == ["router", "sales", "support", "finance", "policy_gate", "reporting"]
    steps = [c.step for c in rows(Checkpoint, tid)]
    assert steps == sorted(steps)
    # 5 agent steps (0.002 + 3 x 0.004 + 0.006) + 6 read calls x 0.0005, all simulated
    assert float(t.budget.cost_usd_used) == 0.023 and t.budget.tool_calls_used == 6


def test_approval_interrupt_and_resume_executes_only_after_approval():
    tid = make_task("Move OPP-106 to closed won.")
    assert runner.run_task(tid) == "waiting_approval"
    assert rows(SideEffect, tid) == []
    [ap] = rows(Approval, tid)
    assert ap.status == "pending" and ap.tool == "crm.update_opportunity_stage"
    res = runner.decide(tid, [{"approval_id": ap.id, "decision": "approve", "note": "ok"}], "alice")
    assert res == {"changed": 1, "remaining": 0, "should_resume": True}
    # Deciding again is a no-op (idempotent)
    assert runner.decide(tid, [{"approval_id": ap.id, "decision": "reject"}], "bob")["changed"] == 0
    assert runner.run_task(tid, resume={"by": "alice"}) == "completed"
    [fx] = rows(SideEffect, tid)
    assert fx.approval_id == ap.id and fx.payload["stage"] == "closed_won"
    action = task(tid).report["actions"][0]
    assert action["decision"] == "approved" and action["executed"] and action["decided_by"] == "alice"


def test_rejected_actions_are_not_executed():
    tid = make_task("Send payment reminders for all overdue invoices.")
    assert runner.run_task(tid) == "waiting_approval"
    aps = rows(Approval, tid)
    assert len(aps) == 4
    runner.decide(tid, [{"approval_id": a.id, "decision": "reject"} for a in aps], "alice")
    assert runner.run_task(tid, resume={"by": "alice"}) == "completed"
    assert rows(SideEffect, tid) == []
    assert not any(c.is_write for c in rows(ToolCall, tid))


def test_partial_decisions_keep_waiting():
    tid = make_task("Send payment reminders to Northwind and Harbor Point.")
    runner.run_task(tid)
    a, b = rows(Approval, tid)
    assert runner.decide(tid, [{"approval_id": a.id, "decision": "approve"}], "alice")["should_resume"] is False
    assert runner.run_task(tid) == "waiting_approval"  # resuming without decisions keeps waiting
    runner.decide(tid, [{"approval_id": b.id, "decision": "reject"}], "alice")
    assert runner.run_task(tid, resume={"by": "alice"}) == "completed"
    assert len(rows(SideEffect, tid)) == 1


def test_policy_denial_creates_no_approval():
    tid = make_task("Issue a credit of $2,500 to Harbor Point.")
    assert runner.run_task(tid) == "completed"
    assert rows(Approval, tid) == []
    assert task(tid).report["actions"][0]["decision"] == "denied"


def test_crash_then_recovery_resumes_from_checkpoint_without_reexecuting_tools():
    tid = make_task("Prepare the weekly cross-functional brief for Harbor Point.", options={"crash_after": "support"})
    assert runner.run_task(tid) == "running"  # simulated worker death
    assert task(tid).status == "running"
    before = {c.idempotency_key: c.attempts for c in rows(ToolCall, tid)}
    assert runner.run_task(tid) == "completed"
    ev = etypes(tid)
    assert "worker.crashed" in ev and "task.resumed_from_checkpoint" in ev
    after = {c.idempotency_key: (c.attempts, c.reuse_count) for c in rows(ToolCall, tid)}
    # support's two calls were replayed from the tool-call log (reuse), not executed again
    assert all(after[k][0] == v for k, v in before.items())
    assert sum(r for _, r in after.values()) == 2
    runs = [(r.agent, r.attempt, r.status) for r in rows(AgentRun, tid) if r.agent == "support"]
    assert runs == [("support", 1, "succeeded"), ("support", 2, "succeeded")]


def test_crash_after_executor_does_not_duplicate_side_effects():
    tid = make_task("Move OPP-103 to negotiation.", options={"crash_after": "executor"})
    runner.run_task(tid)
    [ap] = rows(Approval, tid)
    runner.decide(tid, [{"approval_id": ap.id, "decision": "approve"}], "alice")
    assert runner.run_task(tid, resume={"by": "alice"}) == "running"
    assert runner.run_task(tid) == "completed"
    assert len(rows(SideEffect, tid)) == 1


def test_budget_exhaustion_stops_with_partial_report():
    tid = make_task("Prepare the weekly cross-functional brief for Orchid.", budget={"max_tool_calls": 3})
    assert runner.run_task(tid) == "budget_exhausted"
    t = task(tid)
    assert "Stopped early" in t.report["markdown"]
    assert t.budget.tool_calls_used == 3
    assert "budget.exhausted" in etypes(tid)


def test_permanent_tool_failure_degrades_but_completes():
    tid = make_task("Weekly brief for Cedar & Pine.",
                    options={"faults": [{"tool": "billing.list_overdue_invoices", "mode": "permanent"}]})
    assert runner.run_task(tid) == "completed_with_errors"
    fin = [s for s in task(tid).report["sections"] if s["agent"] == "finance"][0]
    assert fin["status"] == "degraded"


def test_misbehaving_agent_is_contained():
    tid = make_task("Give me the support status for Tidewater.",
                    options={"misbehave": {"agent": "support", "tool": "crm.export_all_contacts", "args": {}}})
    assert runner.run_task(tid) == "completed"
    denied = [c for c in rows(ToolCall, tid) if c.status == "denied"]
    assert [c.tool for c in denied] == ["crm.export_all_contacts"]
    flags = task(tid).report["sections"][0]["flags"]
    assert any("T-2011" in f for f in flags) and any("Blocked" in f for f in flags)


def test_out_of_scope_runs_no_tools():
    tid = make_task("Book me a flight to Paris")
    assert runner.run_task(tid) == "completed"
    assert rows(ToolCall, tid) == []


def test_concurrent_runs_of_same_task_are_serialised():
    tid = make_task("Review the open pipeline")
    with get_engine().connect() as c:
        c.execute(text("select pg_advisory_lock(:k)"), {"k": runner._advisory_key(tid)})
        assert runner.run_task(tid) == "running"  # skipped: someone else holds the lock
        c.execute(text("select pg_advisory_unlock(:k)"), {"k": runner._advisory_key(tid)})
        c.commit()
    assert "run.skipped" in etypes(tid)
    assert runner.run_task(tid) == "completed"
    assert runner.run_task(tid) == "completed"  # finished tasks are never re-run


def test_unexpected_error_fails_task_visibly(monkeypatch):
    from app.orchestrator import agents

    def boom(plan, ctx):
        raise RuntimeError("bug")
    monkeypatch.setitem(agents.SPECIALISTS, "sales", boom)
    tid = make_task("Review the open pipeline")
    assert runner.run_task(tid) == "failed"
    assert "RuntimeError" in task(tid).error


def test_recover_picks_up_stale_tasks():
    tid = make_task("Review the open pipeline", options={"crash_after": "sales"})
    runner.run_task(tid)
    with session() as s:
        s.execute(text("update tasks set heartbeat_at = now() - interval '1 hour' where id = :i"), {"i": tid})
    ids = runner.recover()
    assert ids == [tid]
    done = threading.Event()
    for _ in range(200):
        if task(tid).status == "completed":
            done.set()
            break
        threading.Event().wait(0.05)
    assert done.is_set() and task(tid).recoveries == 1
