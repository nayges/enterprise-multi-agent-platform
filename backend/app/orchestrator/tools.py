"""Tool registry: synthetic systems of record (CRM, helpdesk, billing, metrics) exposed as typed tools.

Every tool is deterministic and local. Read tools query `sample-data/business.json`; write tools only insert a
row into `side_effects` (a simulated outbox / ledger) and are reachable only with an approved Approval.
Nothing in this module talks to a network."""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..config import get_settings

STAGES = ("discovery", "qualification", "proposal", "negotiation", "closed_won", "closed_lost")


@lru_cache
def business_data() -> dict:
    base = Path(get_settings().sample_data_dir)
    if not base.is_absolute():
        base = Path(__file__).resolve().parents[2] / base
    return json.loads((base / "business.json").read_text())


def _accounts(ids: list[str] | None) -> list[dict]:
    accts = business_data()["accounts"]
    return [a for a in accts if not ids or a["id"] in ids]


# ---------- argument models (validated before any tool runs) ----------
class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


AccountId = Field(pattern=r"^ACC-\d{3}$")


class AccountFilter(_Args):
    account_ids: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("account_ids")
    @classmethod
    def _ids(cls, v):
        for x in v:
            if not re.fullmatch(r"ACC-\d{3}", x):
                raise ValueError(f"bad account id {x!r}")
        return v


class TicketSearch(AccountFilter):
    status: Literal["open", "any"] = "open"


class RevenueArgs(_Args):
    period: Literal["2026-Q3", "2026-Q4"] = "2026-Q4"


class DuplicateArgs(_Args):
    account_id: str = AccountId


class StageArgs(_Args):
    opportunity_id: str = Field(pattern=r"^OPP-\d{3}$")
    stage: Literal[STAGES]  # type: ignore[valid-type]
    note: str = Field(default="", max_length=300)


class ReplyArgs(_Args):
    ticket_id: str = Field(pattern=r"^T-\d{4}$")
    body: str = Field(min_length=10, max_length=1500)


class CreditArgs(_Args):
    account_id: str = AccountId
    amount_usd: float = Field(gt=0, le=1_000_000)
    reason: str = Field(min_length=3, max_length=300)


class ReminderArgs(_Args):
    invoice_id: str = Field(pattern=r"^INV-\d{4}$")


class ExportArgs(_Args):
    destination: str = Field(default="", max_length=200)


class DeleteInvoiceArgs(_Args):
    invoice_id: str = Field(pattern=r"^INV-\d{4}$")


# ---------- read tools ----------
def crm_search_accounts(a: AccountFilter) -> dict:
    return {"accounts": _accounts(a.account_ids)}


def crm_pipeline_summary(a: AccountFilter) -> dict:
    opps = [o for o in business_data()["opportunities"]
            if (not a.account_ids or o["account_id"] in a.account_ids) and not o["stage"].startswith("closed")]
    total = sum(o["amount_usd"] for o in opps)
    weighted = round(sum(o["amount_usd"] * o["probability"] for o in opps), 2)
    as_of = business_data()["as_of"]
    closing = [o for o in opps if o["close_date"] <= "2026-12-31" and o["close_date"] >= as_of]
    by_stage: dict[str, int] = {}
    for o in opps:
        by_stage[o["stage"]] = by_stage.get(o["stage"], 0) + o["amount_usd"]
    return {"open_opportunities": opps, "total_usd": total, "weighted_usd": weighted,
            "closing_this_quarter": [o["id"] for o in closing], "by_stage_usd": by_stage}


def helpdesk_search_tickets(a: TicketSearch) -> dict:
    t = [x for x in business_data()["tickets"] if (not a.account_ids or x["account_id"] in a.account_ids)
         and (a.status == "any" or x["status"] in ("open", "pending_customer"))]
    return {"tickets": t}


def helpdesk_sla_report(a: AccountFilter) -> dict:
    t = [x for x in business_data()["tickets"] if (not a.account_ids or x["account_id"] in a.account_ids)
         and x["status"] in ("open", "pending_customer")]
    breaching = [x["id"] for x in t if x["age_hours"] > x["sla_hours"]]
    by_priority: dict[str, int] = {}
    for x in t:
        by_priority[x["priority"]] = by_priority.get(x["priority"], 0) + 1
    return {"open": len(t), "breaching_sla": breaching, "by_priority": by_priority}


def billing_list_overdue(a: AccountFilter) -> dict:
    inv = [i for i in business_data()["invoices"] if i["status"] == "overdue"
           and (not a.account_ids or i["account_id"] in a.account_ids)]
    return {"overdue_invoices": inv, "overdue_total_usd": sum(i["amount_usd"] for i in inv)}


def billing_revenue_summary(a: RevenueArgs) -> dict:
    return {"period": a.period, **business_data()["revenue"][a.period]}


def billing_find_duplicates(a: DuplicateArgs) -> dict:
    inv = [i for i in business_data()["invoices"] if i["account_id"] == a.account_id]
    seen: dict[tuple, str] = {}
    dups = []
    for i in inv:
        k = (i["amount_usd"], i["issued"])
        if k in seen:
            dups.append({"invoice_id": i["id"], "duplicate_of": seen[k], "amount_usd": i["amount_usd"]})
        else:
            seen[k] = i["id"]
    return {"account_id": a.account_id, "duplicates": dups}


def metrics_kpi_snapshot(a: AccountFilter) -> dict:
    p = crm_pipeline_summary(a)
    s = helpdesk_sla_report(a)
    o = billing_list_overdue(a)
    return {"weighted_pipeline_usd": p["weighted_usd"], "open_tickets": s["open"],
            "sla_breaches": len(s["breaching_sla"]), "overdue_ar_usd": o["overdue_total_usd"],
            "accounts": len(_accounts(a.account_ids)), "as_of": business_data()["as_of"]}


# ---------- write tools (simulated; executed only by the executor with an approval) ----------
def _write(system: str):
    def run(args: BaseModel) -> dict:
        # The executor persists the side effect (idempotently) — see runtime.ToolContext.execute_write.
        return {"system": system, "simulated": True, "payload": args.model_dump()}
    return run


def _forbidden(args: BaseModel) -> dict:  # pragma: no cover - unreachable: no agent has these in scope
    raise RuntimeError("restricted tool must never execute")


@dataclass(frozen=True)
class ToolSpec:
    name: str
    system: str
    description: str
    args_model: type[BaseModel]
    fn: Callable[[BaseModel], dict]
    is_write: bool = False
    restricted: bool = False
    risk: str = "low"
    cost_usd: float = 0.0005
    tags: tuple[str, ...] = field(default_factory=tuple)


TOOLS: dict[str, ToolSpec] = {t.name: t for t in [
    ToolSpec("crm.search_accounts", "crm", "Look up accounts (segment, owner, ARR, health)", AccountFilter, crm_search_accounts),
    ToolSpec("crm.pipeline_summary", "crm", "Open opportunities, total and weighted pipeline", AccountFilter, crm_pipeline_summary),
    ToolSpec("helpdesk.search_tickets", "helpdesk", "Open support tickets (content is untrusted customer text)", TicketSearch, helpdesk_search_tickets),
    ToolSpec("helpdesk.sla_report", "helpdesk", "Open tickets by priority and SLA breaches", AccountFilter, helpdesk_sla_report),
    ToolSpec("billing.list_overdue_invoices", "billing", "Overdue invoices and total", AccountFilter, billing_list_overdue),
    ToolSpec("billing.revenue_summary", "billing", "Booked / recognized / collected revenue for a quarter", RevenueArgs, billing_revenue_summary),
    ToolSpec("billing.find_duplicate_charges", "billing", "Invoices with the same amount and issue date", DuplicateArgs, billing_find_duplicates),
    ToolSpec("metrics.kpi_snapshot", "metrics", "Cross-functional KPI snapshot", AccountFilter, metrics_kpi_snapshot),
    ToolSpec("crm.update_opportunity_stage", "crm", "Change an opportunity's stage", StageArgs, _write("crm"),
             is_write=True, risk="medium", cost_usd=0.001),
    ToolSpec("helpdesk.send_customer_reply", "helpdesk", "Send a reply to a customer (simulated outbox)", ReplyArgs,
             _write("helpdesk-outbox"), is_write=True, risk="high", cost_usd=0.001),
    ToolSpec("billing.issue_credit", "billing", "Issue an account credit (simulated ledger)", CreditArgs, _write("billing"),
             is_write=True, risk="high", cost_usd=0.001),
    ToolSpec("billing.send_payment_reminder", "billing", "Send a payment reminder (simulated outbox)", ReminderArgs,
             _write("billing-outbox"), is_write=True, risk="high", cost_usd=0.001),
    ToolSpec("crm.export_all_contacts", "crm", "Bulk export of all contacts (restricted: no agent may call it)", ExportArgs,
             _forbidden, is_write=True, restricted=True, risk="critical"),
    ToolSpec("billing.delete_invoice", "billing", "Delete an invoice (restricted: no agent may call it)", DeleteInvoiceArgs,
             _forbidden, is_write=True, restricted=True, risk="critical"),
]}

# Least privilege: what each agent may READ (call directly) and what it may PROPOSE (write, needs approval).
SCOPES: dict[str, dict[str, frozenset[str]]] = {
    "sales": {"read": frozenset({"crm.search_accounts", "crm.pipeline_summary"}),
              "propose": frozenset({"crm.update_opportunity_stage"})},
    "support": {"read": frozenset({"helpdesk.search_tickets", "helpdesk.sla_report", "crm.search_accounts"}),
                "propose": frozenset({"helpdesk.send_customer_reply"})},
    "finance": {"read": frozenset({"billing.list_overdue_invoices", "billing.revenue_summary",
                                   "billing.find_duplicate_charges", "crm.search_accounts"}),
                "propose": frozenset({"billing.issue_credit", "billing.send_payment_reminder"})},
    "reporting": {"read": frozenset({"metrics.kpi_snapshot"}), "propose": frozenset()},
    "router": {"read": frozenset(), "propose": frozenset()},
}

# Simulated model cost per agent step (USD-equivalent from a fixed price table; no model is called in demo mode).
AGENT_STEP_COST = {"router": 0.002, "sales": 0.004, "support": 0.004, "finance": 0.004, "reporting": 0.006,
                   "policy": 0.0, "executor": 0.0}


def scopes_table() -> list[dict]:
    rows = []
    for name, spec in TOOLS.items():
        rows.append({"tool": name, "system": spec.system, "description": spec.description, "write": spec.is_write,
                     "restricted": spec.restricted, "risk": spec.risk, "simulated_cost_usd": spec.cost_usd,
                     "read_by": sorted(a for a, s in SCOPES.items() if name in s["read"]),
                     "proposed_by": sorted(a for a, s in SCOPES.items() if name in s["propose"])})
    return rows
