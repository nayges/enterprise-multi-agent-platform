"""LangGraph workflow: router → specialists (one at a time) → policy gate → approval gate (interrupt) →
executor → reporting. State is checkpointed in PostgreSQL after every node (PostgresSaver)."""
from __future__ import annotations

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt
from sqlalchemy import select

from ..config import get_settings
from ..models import Approval, Budget, Task
from . import agents
from .runtime import (AGENT_STEP_COST, BudgetExhausted, ToolContext, ToolDenied, ToolFailed, charge, emit,
                      finish_agent_run, maybe_crash, segment_elapsed, session, start_agent_run)
from .state import Decision, Finding, GraphState, Plan


def _budget_dict(task_id: str) -> dict:
    with session() as s:
        b = s.execute(select(Budget).where(Budget.task_id == task_id)).scalar_one()
        return {"max_tool_calls": b.max_tool_calls, "tool_calls_used": b.tool_calls_used,
                "max_cost_usd": float(b.max_cost_usd), "cost_usd_used": float(b.cost_usd_used),
                "max_seconds": float(b.max_seconds), "exhausted_reason": b.exhausted_reason}


def _heartbeat(task_id: str) -> None:
    from .runtime import now

    with session() as s:
        t = s.get(Task, task_id)
        t.heartbeat_at = now()


def router_node(state: GraphState) -> dict:
    tid, opts = state["task_id"], state.get("options") or {}
    _heartbeat(tid)
    run_id = start_agent_run(tid, "router")
    try:
        charge(tid, cost=AGENT_STEP_COST["router"], what="router step", active_seconds=segment_elapsed(tid))
    except BudgetExhausted as e:
        finish_agent_run(run_id, "skipped", error=str(e))
        return {"plan": Plan(out_of_scope=False).model_dump(), "queue": [], "halted": str(e)}
    settings = get_settings()
    if settings.router_provider == "openai-compatible":
        from .llm import route_with_llm

        plan = route_with_llm(state["request"], tid)
    else:
        plan = agents.route_rules(state["request"])
    with session() as s:
        s.get(Task, tid).plan = plan.model_dump()
    finish_agent_run(run_id, "succeeded", summary={"departments": plan.departments, "actions": len(plan.actions),
                                                   "router": plan.router})
    emit(tid, "router.planned", f"plan: {', '.join(plan.departments) or 'out of scope'}; {len(plan.actions)} action(s)",
         agent="router", data={"departments": plan.departments, "accounts": plan.account_ids})
    maybe_crash(tid, "router", opts)
    return {"plan": plan.model_dump(), "queue": list(plan.departments), "findings": {}, "proposals": [],
            "decisions": {}, "executed": {}, "errors": [], "halted": None}


def make_specialist(name: str):
    def node(state: GraphState) -> dict:
        tid, opts = state["task_id"], state.get("options") or {}
        _heartbeat(tid)
        queue = [q for q in state.get("queue", []) if q != name]
        run_id = start_agent_run(tid, name)
        ctx = ToolContext(task_id=tid, agent=name, agent_run_id=run_id, options=opts)
        try:
            charge(tid, cost=AGENT_STEP_COST[name], what=f"{name} step", active_seconds=segment_elapsed(tid))
            finding, props = agents.SPECIALISTS[name](Plan.model_validate(state["plan"]), ctx)
        except BudgetExhausted as e:
            finish_agent_run(run_id, "skipped", error=str(e))
            f = Finding(agent=name, status="skipped", headline="Stopped by budget", notes=[str(e)])
            return {"queue": queue, "halted": str(e), "findings": {**state.get("findings", {}), name: f.model_dump()}}
        except (ToolDenied, ToolFailed) as e:  # defensive: specialists normally handle these themselves
            finish_agent_run(run_id, "failed", error=str(e))
            f = Finding(agent=name, status="degraded", headline="Agent failed", notes=[str(e)])
            return {"queue": queue, "findings": {**state.get("findings", {}), name: f.model_dump()},
                    "errors": [*state.get("errors", []), {"agent": name, "error": str(e)}]}
        finish_agent_run(run_id, "succeeded" if finding.status == "ok" else "degraded",
                         summary={"headline": finding.headline, "proposals": len(props), "flags": finding.flags})
        for p in props:
            emit(tid, "action.proposed", p["reason"], agent=name, data={"tool": p["tool"], "key": p["key"]})
        maybe_crash(tid, name, opts)
        errors = list(state.get("errors", []))
        if finding.status == "degraded":
            errors.append({"agent": name, "error": "; ".join(finding.notes)})
        return {"queue": queue, "findings": {**state.get("findings", {}), name: finding.model_dump()},
                "proposals": [*state.get("proposals", []), *props], "errors": errors}
    node.__name__ = f"{name}_node"
    return node


def dispatch(state: GraphState) -> str:
    if state.get("halted"):
        return "reporting"
    q = state.get("queue") or []
    return q[0] if q else "policy_gate"


def policy_gate(state: GraphState) -> dict:
    tid, opts = state["task_id"], state.get("options") or {}
    _heartbeat(tid)
    run_id = start_agent_run(tid, "policy")
    decisions = dict(state.get("decisions") or {})
    for p in state.get("proposals") or []:
        if p["key"] in decisions:
            continue
        verdict, reason, risk = agents.evaluate_proposal(p, tid)
        if verdict == "denied":
            decisions[p["key"]] = Decision(status="denied", reason=reason).model_dump()
            emit(tid, "policy.denied", f"{p['tool']}: {reason}", agent="policy", level="warn",
                 data={"tool": p["tool"], "proposed_by": p["agent"], "key": p["key"]})
            continue
        with session() as s:
            ap = s.execute(select(Approval).where(Approval.action_key == p["key"])).scalar_one_or_none()
            if ap is None:
                ap = Approval(task_id=tid, action_key=p["key"], agent=p["agent"], tool=p["tool"], args=p["args"],
                              reason=f"{p['reason']} — {reason}", risk=risk)
                s.add(ap)
                s.flush()
                created = True
            else:
                created = False
            apid, apstatus = ap.id, ap.status
        decisions[p["key"]] = Decision(status=apstatus, reason=reason, approval_id=apid).model_dump()
        if created:
            emit(tid, "approval.requested", p["reason"], agent="policy", data={"approval_id": apid, "tool": p["tool"], "risk": risk})
    n_pending = sum(1 for d in decisions.values() if d["status"] == "pending")
    finish_agent_run(run_id, "succeeded", summary={"proposals": len(state.get("proposals") or []), "pending": n_pending,
                                                   "denied": sum(1 for d in decisions.values() if d["status"] == "denied")})
    maybe_crash(tid, "policy", opts)
    return {"decisions": decisions}


def after_policy(state: GraphState) -> str:
    st = [d["status"] for d in (state.get("decisions") or {}).values()]
    if "pending" in st:
        return "approval_gate"
    if "approved" in st:
        return "executor"
    return "reporting"


def approval_gate(state: GraphState) -> dict:
    """Pause the graph until a human decides. Re-runs from the top on resume, so it only reads."""
    tid = state["task_id"]
    decisions = dict(state.get("decisions") or {})
    ids = [d["approval_id"] for d in decisions.values() if d.get("approval_id")]
    with session() as s:
        pending = s.execute(select(Approval.id).where(Approval.id.in_(ids), Approval.status == "pending")).scalars().all()
    if pending:
        interrupt({"task_id": tid, "pending_approvals": list(pending)})
    with session() as s:
        rows = {a.id: a for a in s.execute(select(Approval).where(Approval.id.in_(ids))).scalars()}
    for k, d in decisions.items():
        a = rows.get(d.get("approval_id") or "")
        if a is not None:
            decisions[k] = {**d, "status": a.status, "decided_by": a.decided_by,
                            "reason": a.decision_note or d.get("reason", "")}
    return {"decisions": decisions}


def executor(state: GraphState) -> dict:
    tid, opts = state["task_id"], state.get("options") or {}
    _heartbeat(tid)
    run_id = start_agent_run(tid, "executor")
    props = {p["key"]: p for p in state.get("proposals") or []}
    executed = dict(state.get("executed") or {})
    errors = list(state.get("errors") or [])
    halted = state.get("halted")
    ctx = ToolContext(task_id=tid, agent="executor", agent_run_id=run_id, options=opts)
    for key, d in (state.get("decisions") or {}).items():
        if d["status"] != "approved" or key in executed:
            continue
        p = props[key]
        try:
            res = ctx.execute_write(p["tool"], p["args"], d["approval_id"])
            executed[key] = {"ok": True, "note": "applied (simulated)" if res.get("applied") else "already applied"}
        except BudgetExhausted as e:
            halted = str(e)
            executed[key] = {"ok": False, "note": "not executed: budget exhausted"}
            break
        except (ToolFailed, ToolDenied) as e:
            executed[key] = {"ok": False, "note": str(e)}
            errors.append({"agent": "executor", "error": str(e)})
    ok = all(v["ok"] for v in executed.values())
    finish_agent_run(run_id, "succeeded" if ok else "degraded", summary={"executed": sum(v["ok"] for v in executed.values())})
    maybe_crash(tid, "executor", opts)
    return {"executed": executed, "errors": errors, "halted": halted}


def reporting(state: GraphState) -> dict:
    tid, opts = state["task_id"], state.get("options") or {}
    _heartbeat(tid)
    run_id = start_agent_run(tid, "reporting")
    findings = dict(state.get("findings") or {})
    halted = state.get("halted")
    plan = Plan.model_validate(state.get("plan") or {})
    if not halted and not plan.out_of_scope:
        ctx = ToolContext(task_id=tid, agent="reporting", agent_run_id=run_id, options=opts)
        try:
            charge(tid, cost=AGENT_STEP_COST["reporting"], what="reporting step", active_seconds=segment_elapsed(tid))
            kpi = ctx.call("metrics.kpi_snapshot", account_ids=plan.account_ids)
            findings["reporting"] = Finding(agent="reporting", headline="KPI snapshot", metrics=kpi).model_dump()
        except BudgetExhausted as e:
            halted = str(e)
        except (ToolFailed, ToolDenied) as e:
            findings["reporting"] = Finding(agent="reporting", status="degraded", notes=[str(e)]).model_dump()
    report = agents.compose_report({**state, "findings": findings, "halted": halted}, _budget_dict(tid))
    if "reporting" in findings:
        report["kpis"] = findings["reporting"]["metrics"]
    finish_agent_run(run_id, "succeeded", summary={"sections": len(report["sections"]), "actions": len(report["actions"])})
    maybe_crash(tid, "reporting", opts)
    return {"report": report, "findings": findings, "halted": halted}


def build_graph():
    g = StateGraph(GraphState)
    g.add_node("router", router_node)
    for name in ("sales", "support", "finance"):
        g.add_node(name, make_specialist(name))
    g.add_node("policy_gate", policy_gate)
    g.add_node("approval_gate", approval_gate)
    g.add_node("executor", executor)
    g.add_node("reporting", reporting)
    targets = {"sales": "sales", "support": "support", "finance": "finance", "policy_gate": "policy_gate",
               "reporting": "reporting"}
    g.add_edge(START, "router")
    g.add_conditional_edges("router", dispatch, targets)
    for name in ("sales", "support", "finance"):
        g.add_conditional_edges(name, dispatch, targets)
    g.add_conditional_edges("policy_gate", after_policy, {"approval_gate": "approval_gate", "executor": "executor",
                                                          "reporting": "reporting"})
    g.add_edge("approval_gate", "executor")
    g.add_edge("executor", "reporting")
    g.add_edge("reporting", END)
    return g
