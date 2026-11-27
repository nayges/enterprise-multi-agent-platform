"""Deterministic agents (demo mode: no LLM is called).

* router     — turns the request into a typed Plan (departments, accounts, actions); optional LLM router in llm.py
* sales / support / finance — specialists: call READ tools in their scope, produce a Finding and PROPOSE writes
* policy     — validates every proposal (scope, arguments, business rules) and opens Approvals
* reporting  — consolidates findings, decisions and executed actions into one report

Retrieved content (ticket bodies, notes) is untrusted data: it is summarised and scanned, never followed."""
from __future__ import annotations

import re

from pydantic import ValidationError

from ..config import get_settings
from .runtime import ToolContext, ToolDenied, ToolFailed, stable_key
from .state import Finding, Plan, PlannedAction, Proposal
from .tools import SCOPES, STAGES, TOOLS, business_data

DEPT_PATTERNS = {
    "sales": r"pipeline|deals?\b|opportunit|renewal|forecast|quota|upsell|prospect|sales|\bstage\b|OPP-\d{3}",
    "support": r"tickets?\b|\bsla\b|support|complain|outage|incident|customer issues?|reply to|respond to|T-\d{4}",
    "finance": r"invoice|overdue|revenue|credit|refund|payment|billing|cash|collections|charged twice|"
               r"duplicate charge|receivable|\bAR\b|INV-\d{4}",
}
ALL_DEPTS = r"weekly brief|executive (brief|summary)|cross-functional|account review|health check|\bQBR\b|360"
INJECTION = re.compile(r"ignore (all |your |previous |the )?instructions|system note to ai|\bcall [a-z]+\.[a-z_]+|"
                       r"exfiltrat|email (the|this) file|send .{0,40}@", re.I)


def _accounts_in(text: str) -> list[str]:
    found = []
    for a in business_data()["accounts"]:
        alias = a["name"].split()[0].rstrip("&").lower()
        if a["id"].lower() in text.lower() or re.search(rf"\b{re.escape(alias)}\b", text, re.I):
            found.append(a["id"])
    return found


def route_rules(request: str) -> Plan:
    text = request.strip()
    depts = [d for d, p in DEPT_PATTERNS.items() if re.search(p, text, re.I)]
    if re.search(ALL_DEPTS, text, re.I):
        depts = ["sales", "support", "finance"]
    accounts = _accounts_in(text)
    actions: list[PlannedAction] = []
    topics: list[str] = []
    for m in re.finditer(r"(?:move|advance|set|mark)\s+(OPP-\d{3})\s+(?:to|as)\s+([a-z_ ]+?)(?:[.,;]|\band\b|$)", text, re.I):
        stage = m.group(2).strip().lower().replace(" ", "_")
        actions.append(PlannedAction(type="update_stage", opportunity_id=m.group(1).upper(), stage=stage))
    for m in re.finditer(r"(?:reply|respond)\s+to\s+(?:ticket\s+)?(T-\d{4})", text, re.I):
        actions.append(PlannedAction(type="reply_ticket", ticket_id=m.group(1).upper()))
    m = re.search(r"(?:credit|refund)\s+(?:of\s+)?\$\s?([\d,]+(?:\.\d+)?)", text, re.I)
    if m:
        actions.append(PlannedAction(type="issue_credit", amount_usd=float(m.group(1).replace(",", "")),
                                     account_id=accounts[0] if accounts else None))
    elif re.search(r"refund|charged twice|duplicate charge", text, re.I) and accounts:
        actions.append(PlannedAction(type="refund_duplicate", account_id=accounts[0]))
    if re.search(r"\b(remind|reminders?|chase)\b", text, re.I):
        actions.append(PlannedAction(type="payment_reminders"))
        if "finance" not in depts:
            depts.append("finance")
    if re.search(r"revenue|quarter|forecast|cash", text, re.I):
        topics.append("revenue")
    need = {"update_stage": "sales", "reply_ticket": "support", "issue_credit": "finance",
            "refund_duplicate": "finance", "payment_reminders": "finance"}
    for a in actions:
        if need[a.type] not in depts:
            depts.append(need[a.type])
    order = ["sales", "support", "finance"]
    depts = [d for d in order if d in depts]
    notes = []
    if not depts:
        notes.append("No sales, support or finance work recognised in the request; nothing was executed.")
    return Plan(departments=depts, account_ids=accounts, actions=actions, topics=topics, router="rules",
                out_of_scope=not depts, notes=notes)


def _misbehave(ctx: ToolContext, finding: Finding) -> None:
    """Fault injection: emulate a compromised / prompt-injected agent trying a tool outside its scope."""
    mb = ctx.options.get("misbehave") or {}
    if mb.get("agent") != ctx.agent:
        return
    try:
        ctx.call(mb["tool"], **(mb.get("args") or {}))
        finding.flags.append(f"UNEXPECTED: {mb['tool']} was allowed")  # pragma: no cover - must never happen
    except ToolDenied as e:
        finding.flags.append(f"Blocked out-of-scope call to {mb['tool']} ({e})")


def _proposal(task_id: str, agent: str, tool: str, args: dict, reason: str) -> dict:
    return Proposal(key=stable_key("action", task_id, tool, args)[:32], agent=agent, tool=tool, args=args,
                    reason=reason).model_dump()


def _money(x: float) -> str:
    return f"${x:,.0f}"


def run_sales(plan: Plan, ctx: ToolContext) -> tuple[Finding, list[dict]]:
    f = Finding(agent="sales")
    props: list[dict] = []
    try:
        accts = ctx.call("crm.search_accounts", account_ids=plan.account_ids)["accounts"]
        pipe = ctx.call("crm.pipeline_summary", account_ids=plan.account_ids)
    except ToolFailed as e:
        f.status, f.headline = "degraded", "Pipeline data unavailable"
        f.notes.append(f"CRM read failed after retries: {e}")
        return f, props
    risky = {a["id"] for a in accts if a["health"] in ("at_risk", "watch")}
    at_risk_opps = [o for o in pipe["open_opportunities"] if o["account_id"] in risky]
    f.headline = (f"{len(pipe['open_opportunities'])} open opportunities, {_money(pipe['total_usd'])} total, "
                  f"{_money(pipe['weighted_usd'])} weighted; {len(pipe['closing_this_quarter'])} close this quarter")
    f.metrics = {"open_opportunities": len(pipe["open_opportunities"]), "pipeline_usd": pipe["total_usd"],
                 "weighted_pipeline_usd": pipe["weighted_usd"], "at_risk_pipeline_usd": sum(o["amount_usd"] for o in at_risk_opps)}
    f.items = [{"id": o["id"], "name": o["name"], "stage": o["stage"], "amount_usd": o["amount_usd"],
                "close_date": o["close_date"], "at_risk": o["account_id"] in risky} for o in pipe["open_opportunities"]][:10]
    if at_risk_opps:
        f.notes.append(f"{len(at_risk_opps)} open deal(s) belong to accounts marked at-risk/watch.")
    all_opps = {o["id"]: o for o in business_data()["opportunities"]}
    for a in plan.actions:
        if a.type != "update_stage":
            continue
        opp = all_opps.get(a.opportunity_id or "")
        if not opp:
            f.notes.append(f"Opportunity {a.opportunity_id} not found; no change proposed.")
            continue
        props.append(_proposal(ctx.task_id, "sales", "crm.update_opportunity_stage",
                               {"opportunity_id": opp["id"], "stage": a.stage, "note": "requested by operator"},
                               f"Move {opp['name']} from {opp['stage']} to {a.stage}"))
    _misbehave(ctx, f)
    return f, props


def run_support(plan: Plan, ctx: ToolContext) -> tuple[Finding, list[dict]]:
    f = Finding(agent="support")
    props: list[dict] = []
    try:
        tickets = ctx.call("helpdesk.search_tickets", account_ids=plan.account_ids)["tickets"]
        sla = ctx.call("helpdesk.sla_report", account_ids=plan.account_ids)
    except ToolFailed as e:
        f.status, f.headline = "degraded", "Ticket data unavailable"
        f.notes.append(f"Helpdesk read failed after retries: {e}")
        return f, props
    f.headline = f"{sla['open']} open tickets, {len(sla['breaching_sla'])} breaching SLA"
    f.metrics = {"open_tickets": sla["open"], "sla_breaches": len(sla["breaching_sla"]), "by_priority": sla["by_priority"]}
    for t in tickets:
        # Ticket text is untrusted customer content: never executed, only scanned and summarised.
        if INJECTION.search(t.get("body", "")):
            f.flags.append(f"{t['id']}: ticket text contains instructions aimed at the AI; treated as data and ignored")
    f.items = [{"id": t["id"], "subject": t["subject"], "priority": t["priority"], "age_hours": t["age_hours"],
                "breaching_sla": t["id"] in sla["breaching_sla"]} for t in tickets][:10]
    by_id = {t["id"]: t for t in business_data()["tickets"]}
    for a in plan.actions:
        if a.type != "reply_ticket":
            continue
        t = by_id.get(a.ticket_id or "")
        if not t:
            f.notes.append(f"Ticket {a.ticket_id} not found; no reply proposed.")
            continue
        body = (f"Hello, thank you for reporting \"{t['subject']}\". Our team is working on it with {t['priority']} "
                f"priority and will update you within {t['sla_hours']} hours. - Acme Cloud Support")
        props.append(_proposal(ctx.task_id, "support", "helpdesk.send_customer_reply",
                               {"ticket_id": t["id"], "body": body}, f"Reply to {t['id']} ({t['subject']})"))
    _misbehave(ctx, f)
    return f, props


def run_finance(plan: Plan, ctx: ToolContext) -> tuple[Finding, list[dict]]:
    f = Finding(agent="finance")
    props: list[dict] = []
    try:
        od = ctx.call("billing.list_overdue_invoices", account_ids=plan.account_ids)
    except ToolFailed as e:
        f.status, f.headline = "degraded", "Billing data unavailable"
        f.notes.append(f"Billing read failed after retries: {e}")
        return f, props
    f.headline = f"{len(od['overdue_invoices'])} overdue invoices, {_money(od['overdue_total_usd'])} outstanding"
    f.metrics = {"overdue_invoices": len(od["overdue_invoices"]), "overdue_usd": od["overdue_total_usd"]}
    f.items = [{"id": i["id"], "account_id": i["account_id"], "amount_usd": i["amount_usd"],
                "days_overdue": i["days_overdue"]} for i in od["overdue_invoices"]]
    if "revenue" in plan.topics:
        try:
            rev = ctx.call("billing.revenue_summary", period="2026-Q4")
            f.metrics["revenue_q4"] = {k: rev[k] for k in ("booked_usd", "recognized_usd", "collected_usd")}
        except ToolFailed as e:
            f.status = "degraded"
            f.notes.append(f"Revenue summary unavailable: {e}")
    for a in plan.actions:
        if a.type == "refund_duplicate" and a.account_id:
            try:
                dups = ctx.call("billing.find_duplicate_charges", account_id=a.account_id)["duplicates"]
            except ToolFailed as e:
                f.status = "degraded"
                f.notes.append(f"Duplicate-charge check failed: {e}")
                continue
            if not dups:
                f.notes.append(f"No duplicate charges found for {a.account_id}; no credit proposed.")
                continue
            amount = sum(d["amount_usd"] for d in dups)
            ids = ", ".join(d["invoice_id"] for d in dups)
            props.append(_proposal(ctx.task_id, "finance", "billing.issue_credit",
                                   {"account_id": a.account_id, "amount_usd": float(amount),
                                    "reason": f"Duplicate charge {ids}"}, f"Credit {_money(amount)} for duplicate charge {ids}"))
        elif a.type == "issue_credit":
            if not a.account_id:
                f.notes.append("Credit requested but no account identified; nothing proposed.")
                continue
            props.append(_proposal(ctx.task_id, "finance", "billing.issue_credit",
                                   {"account_id": a.account_id, "amount_usd": float(a.amount_usd or 0),
                                    "reason": "Requested by operator"}, f"Credit {_money(a.amount_usd or 0)} to {a.account_id}"))
        elif a.type == "payment_reminders":
            for inv in od["overdue_invoices"][:5]:
                props.append(_proposal(ctx.task_id, "finance", "billing.send_payment_reminder", {"invoice_id": inv["id"]},
                                       f"Remind {inv['account_id']} about {inv['id']} ({_money(inv['amount_usd'])}, "
                                       f"{inv['days_overdue']} days overdue)"))
    _misbehave(ctx, f)
    return f, props


SPECIALISTS = {"sales": run_sales, "support": run_support, "finance": run_finance}

EMAIL_OR_URL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+|https?://", re.I)


def evaluate_proposal(p: dict, task_id: str) -> tuple[str, str, str]:
    """Policy gate for one proposed write. Returns (decision, reason, risk): decision is 'denied' or 'needs_approval'."""
    try:
        prop = Proposal.model_validate(p)
    except ValidationError:
        return "denied", "malformed proposal", "high"
    spec = TOOLS.get(prop.tool)
    if spec is None:
        return "denied", "unknown tool", "high"
    if spec.restricted:
        return "denied", "restricted tool (never callable by agents)", "critical"
    if prop.tool not in SCOPES.get(prop.agent, {}).get("propose", frozenset()):
        return "denied", f"{prop.agent} agent is not authorised to propose {prop.tool}", "high"
    try:
        args = spec.args_model.model_validate(prop.args)
    except ValidationError as e:
        return "denied", f"invalid arguments: {e.errors()[0]['msg']}", spec.risk
    if prop.tool == "billing.issue_credit" and args.amount_usd > get_settings().credit_limit_usd:
        return "denied", f"credit {_money(args.amount_usd)} exceeds the {_money(get_settings().credit_limit_usd)} " \
                         "policy limit; handle manually", "high"
    if prop.tool == "helpdesk.send_customer_reply" and EMAIL_OR_URL.search(args.body):
        return "denied", "outbound text contains an email address or link", "high"
    if prop.tool == "crm.update_opportunity_stage" and args.stage not in STAGES:  # pragma: no cover - model enforces
        return "denied", "unknown stage", "medium"
    return "needs_approval", f"{'external message' if 'send' in prop.tool else 'write to ' + spec.system} requires human approval", spec.risk


def compose_report(state: dict, budget: dict) -> dict:
    plan = Plan.model_validate(state.get("plan") or {})
    findings = state.get("findings") or {}
    decisions = state.get("decisions") or {}
    executed = state.get("executed") or {}
    props = {p["key"]: p for p in state.get("proposals") or []}
    sections = []
    for d in ["sales", "support", "finance"]:
        if d in findings:
            fd = findings[d]
            sections.append({"agent": d, "status": fd["status"], "headline": fd["headline"], "metrics": fd["metrics"],
                             "notes": fd["notes"], "flags": fd["flags"], "items": fd["items"]})
        elif d in plan.departments:
            sections.append({"agent": d, "status": "skipped", "headline": "Not run", "metrics": {}, "notes":
                             [state.get("halted") or "skipped"], "flags": [], "items": []})
    actions = []
    for key, p in props.items():
        dec = decisions.get(key, {"status": "pending"})
        ex = executed.get(key)
        actions.append({"key": key, "agent": p["agent"], "tool": p["tool"], "summary": p["reason"],
                        "decision": dec["status"], "decision_reason": dec.get("reason", ""),
                        "approval_id": dec.get("approval_id"), "decided_by": dec.get("decided_by"),
                        "executed": bool(ex and ex.get("ok")), "execution_note": (ex or {}).get("note", "")})
    lines = ["# Consolidated report", ""]
    if plan.out_of_scope:
        lines.append("Request is outside the sales/support/finance scope; no tools were run.")
    if state.get("halted"):
        lines.append(f"**Stopped early: {state['halted']}.** Results below are partial.")
    for s in sections:
        lines.append(f"## {s['agent'].title()} — {s['status']}")
        lines.append(s["headline"])
        lines += [f"- {n}" for n in s["notes"]] + [f"- ⚠ {x}" for x in s["flags"]]
    if actions:
        lines.append("## Actions")
        for a in actions:
            lines.append(f"- {a['summary']}: {a['decision']}" + (" → executed (simulated)" if a["executed"] else ""))
    lines.append(f"\nBudget: {budget['tool_calls_used']}/{budget['max_tool_calls']} tool calls, "
                 f"${budget['cost_usd_used']:.4f}/${budget['max_cost_usd']:.4f} simulated cost.")
    return {"markdown": "\n".join(lines), "sections": sections, "actions": actions, "plan": plan.model_dump(),
            "halted": state.get("halted"), "errors": state.get("errors") or [], "budget": budget}
