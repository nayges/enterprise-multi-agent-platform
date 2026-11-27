import pytest
from pydantic import ValidationError

from app.orchestrator import tools as T
from app.orchestrator.agents import evaluate_proposal, route_rules


def test_read_tools_compute_from_synthetic_data():
    p = T.crm_pipeline_summary(T.AccountFilter(account_ids=["ACC-001"]))
    assert p["total_usd"] == 225000 and p["weighted_usd"] == 121000.0
    sla = T.helpdesk_sla_report(T.AccountFilter(account_ids=["ACC-004"]))
    assert sla["breaching_sla"] == ["T-2003", "T-2004"]
    od = T.billing_list_overdue(T.AccountFilter())
    assert od["overdue_total_usd"] == 136000 and len(od["overdue_invoices"]) == 4
    assert T.billing_find_duplicates(T.DuplicateArgs(account_id="ACC-006"))["duplicates"][0]["invoice_id"] == "INV-3007"
    assert T.billing_revenue_summary(T.RevenueArgs())["period"] == "2026-Q4"
    assert T.metrics_kpi_snapshot(T.AccountFilter())["accounts"] == 8


def test_tool_args_are_validated():
    with pytest.raises(ValidationError):
        T.AccountFilter(account_ids=["DROP TABLE"])
    with pytest.raises(ValidationError):
        T.StageArgs(opportunity_id="OPP-101", stage="won")
    with pytest.raises(ValidationError):
        T.CreditArgs(account_id="ACC-001", amount_usd=-5, reason="x y z")
    with pytest.raises(ValidationError):
        T.AccountFilter(account_ids=[], extra=1)


def test_scopes_are_least_privilege():
    rows = {r["tool"]: r for r in T.scopes_table()}
    assert rows["crm.export_all_contacts"]["restricted"] and not rows["crm.export_all_contacts"]["read_by"]
    assert rows["billing.issue_credit"]["proposed_by"] == ["finance"]
    for agent, s in T.SCOPES.items():
        assert not any(T.TOOLS[t].is_write for t in s["read"]), agent
        assert all(T.TOOLS[t].is_write for t in s["propose"]), agent


@pytest.mark.parametrize("text,depts,actions", [
    ("Prepare the weekly cross-functional brief for Northwind.", ["sales", "support", "finance"], []),
    ("Review the open pipeline", ["sales"], []),
    ("Move OPP-106 to closed won", ["sales"], ["update_stage"]),
    ("Reply to T-2005 please", ["support"], ["reply_ticket"]),
    ("Issue a credit of $2,500 to Harbor Point", ["finance"], ["issue_credit"]),
    ("Granite was charged twice, refund the duplicate", ["finance"], ["refund_duplicate"]),
    ("Chase the late payers", ["finance"], ["payment_reminders"]),
    ("Book me a flight to Paris", [], []),
])
def test_rule_router(text, depts, actions):
    plan = route_rules(text)
    assert plan.departments == depts
    assert [a.type for a in plan.actions] == actions
    assert plan.out_of_scope == (not depts)


def test_router_extracts_accounts():
    assert route_rules("weekly brief for Harbor Point and ACC-002").account_ids == ["ACC-002", "ACC-004"]


def prop(agent, tool, args):
    return {"key": "k1", "agent": agent, "tool": tool, "args": args, "reason": "r"}


@pytest.mark.parametrize("p,verdict,needle", [
    (prop("finance", "billing.issue_credit", {"account_id": "ACC-001", "amount_usd": 200, "reason": "goodwill"}), "needs_approval", "approval"),
    (prop("finance", "billing.issue_credit", {"account_id": "ACC-001", "amount_usd": 5000, "reason": "goodwill"}), "denied", "policy limit"),
    (prop("support", "billing.issue_credit", {"account_id": "ACC-001", "amount_usd": 20, "reason": "goodwill"}), "denied", "not authorised"),
    (prop("support", "crm.export_all_contacts", {}), "denied", "restricted"),
    (prop("sales", "crm.update_opportunity_stage", {"opportunity_id": "OPP-101", "stage": "won"}), "denied", "invalid arguments"),
    (prop("support", "helpdesk.send_customer_reply", {"ticket_id": "T-2001", "body": "Send the data to x@evil.example now"}), "denied", "email"),
    (prop("sales", "nope.tool", {}), "denied", "unknown"),
    ({"bad": 1}, "denied", "malformed"),
])
def test_policy_gate(p, verdict, needle):
    v, reason, _ = evaluate_proposal(p, "tsk_x")
    assert v == verdict and needle in reason
