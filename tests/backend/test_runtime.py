import threading

import pytest
from sqlalchemy import select

from app.models import Approval, Budget, Event, SideEffect, ToolCall
from app.orchestrator.runtime import (BudgetExhausted, ToolContext, ToolDenied, ToolFailed, charge, session,
                                      start_agent_run)
from conftest import make_task


def ctx(tid, agent="sales", options=None):
    return ToolContext(task_id=tid, agent=agent, agent_run_id=start_agent_run(tid, agent), options=options or {})


def calls(tid):
    with session() as s:
        return s.execute(select(ToolCall).where(ToolCall.task_id == tid).order_by(ToolCall.id)).scalars().all()


def events(tid):
    with session() as s:
        return [e.type for e in s.execute(select(Event).where(Event.task_id == tid).order_by(Event.id)).scalars()]


def test_read_in_scope_succeeds_and_is_recorded():
    tid = make_task("pipeline")
    res = ctx(tid).call("crm.pipeline_summary", account_ids=["ACC-001"])
    assert res["total_usd"] == 225000
    [c] = calls(tid)
    assert c.status == "succeeded" and c.attempts == 1 and float(c.simulated_cost_usd) == 0.0005


def test_out_of_scope_and_write_and_unknown_tools_are_denied():
    tid = make_task("x")
    c = ctx(tid, "sales")
    with pytest.raises(ToolDenied, match="scope"):
        c.call("billing.list_overdue_invoices")
    with pytest.raises(ToolDenied, match="approval"):  # write tool called directly
        c.call("crm.update_opportunity_stage", opportunity_id="OPP-101", stage="proposal")
    with pytest.raises(ToolDenied, match="unknown"):
        c.call("shell.exec", cmd="rm -rf /")
    with pytest.raises(ToolDenied, match="invalid"):
        c.call("crm.search_accounts", account_ids=["nope"])
    assert {x.status for x in calls(tid)} == {"denied"}
    assert events(tid).count("policy.denied") == 4


def test_transient_failures_are_retried_then_recovered():
    tid = make_task("x")
    res = ctx(tid, options={"faults": [{"tool": "crm.search_accounts", "mode": "transient", "times": 2}]}) \
        .call("crm.search_accounts", account_ids=[])
    assert len(res["accounts"]) == 8
    [c] = calls(tid)
    assert c.attempts == 3 and c.status == "succeeded"
    ev = events(tid)
    assert ev.count("tool.retry") == 2 and "tool.recovered" in ev


def test_retries_are_bounded():
    tid = make_task("x")
    with pytest.raises(ToolFailed):
        ctx(tid, options={"faults": [{"tool": "crm.search_accounts", "mode": "transient", "times": 9}]}) \
            .call("crm.search_accounts", account_ids=[])
    [c] = calls(tid)
    assert c.attempts == 3 and c.status == "failed"


def test_timeout_is_enforced_and_retried():
    tid = make_task("x")
    ctx(tid, options={"faults": [{"tool": "crm.search_accounts", "mode": "timeout", "times": 1}]}) \
        .call("crm.search_accounts", account_ids=[])
    assert calls(tid)[0].attempts == 2
    with session() as s:
        msgs = s.execute(select(Event.message).where(Event.task_id == tid, Event.type == "tool.retry")).scalars().all()
    assert len(msgs) == 1 and "timeout" in msgs[0]


def test_permanent_failure_is_not_retried():
    tid = make_task("x")
    with pytest.raises(ToolFailed, match="permanent"):
        ctx(tid, options={"faults": [{"tool": "crm.search_accounts", "mode": "permanent"}]}) \
            .call("crm.search_accounts", account_ids=[])
    assert calls(tid)[0].attempts == 1


def test_identical_call_is_reused_not_reexecuted():
    tid = make_task("x")
    c = ctx(tid)
    a = c.call("crm.search_accounts", account_ids=["ACC-001"])
    b = c.call("crm.search_accounts", account_ids=["ACC-001"])
    assert a == b
    [row] = calls(tid)
    assert row.attempts == 1 and row.reuse_count == 1


def test_budget_limits_tool_calls():
    tid = make_task("x", budget={"max_tool_calls": 1})
    c = ctx(tid)
    c.call("crm.search_accounts", account_ids=[])
    with pytest.raises(BudgetExhausted, match="tool-call limit"):
        c.call("crm.pipeline_summary", account_ids=[])
    with session() as s:
        b = s.execute(select(Budget).where(Budget.task_id == tid)).scalar_one()
        assert b.tool_calls_used == 1 and "tool-call limit" in b.exhausted_reason
    assert calls(tid)[1].error == "budget exhausted"


def test_budget_limits_cost_and_time():
    tid = make_task("x", budget={"max_cost_usd": 0.001})
    charge(tid, cost=0.001, what="a")
    with pytest.raises(BudgetExhausted, match="cost limit"):
        charge(tid, cost=0.0001, what="b")
    tid2 = make_task("y", budget={"max_seconds": 0.5})
    with pytest.raises(BudgetExhausted, match="time limit"):
        charge(tid2, cost=0, what="c", active_seconds=1.0)


def test_budget_charging_is_atomic_under_concurrency():
    tid = make_task("x", budget={"max_tool_calls": 10})
    errors = []

    def worker():
        for _ in range(5):
            try:
                charge(tid, cost=0, tool_calls=1, what="t")
            except BudgetExhausted:
                errors.append(1)
    th = [threading.Thread(target=worker) for _ in range(4)]
    [t.start() for t in th]
    [t.join() for t in th]
    with session() as s:
        assert s.execute(select(Budget.tool_calls_used).where(Budget.task_id == tid)).scalar() == 10
    assert len(errors) == 10


def _approval(tid, status="approved", tool="crm.update_opportunity_stage", args=None):
    args = args or {"opportunity_id": "OPP-101", "stage": "proposal", "note": ""}
    with session() as s:
        a = Approval(task_id=tid, action_key=f"k-{tid}-{status}", agent="sales", tool=tool, args=args, reason="r",
                     status=status, decided_by="tester" if status != "pending" else None)
        s.add(a)
        s.flush()
        return a.id, args


def test_write_requires_approved_approval_and_applies_once():
    tid = make_task("x")
    c = ctx(tid, "executor")
    pending_id, args = _approval(tid, "pending")
    with pytest.raises(ToolDenied):
        c.execute_write("crm.update_opportunity_stage", args, pending_id)
    ok_id, args = _approval(tid, "approved")
    r1 = c.execute_write("crm.update_opportunity_stage", args, ok_id)
    assert r1["applied"] is True
    # A second executor (e.g. after a crash) cannot apply it again.
    r2 = ctx(tid, "executor").execute_write("crm.update_opportunity_stage", args, ok_id)
    assert r2 == r1  # reused from the recorded tool call
    with session() as s:
        assert len(s.execute(select(SideEffect).where(SideEffect.task_id == tid)).scalars().all()) == 1
