from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session as DB

from ..config import Settings, get_settings
from ..db import get_session
from ..orchestrator.tools import AGENT_STEP_COST, SCOPES, scopes_table
from ..security import Principal, require

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health")
def health(db: DB = Depends(get_session)):
    db.execute(text("select 1"))
    return {"status": "ok"}


@router.get("/config")
def config(settings: Settings = Depends(get_settings), p: Principal = Depends(require("operator"))):
    """Non-secret runtime configuration so the UI can label simulated components."""
    return {
        "app_name": settings.app_name, "mode": settings.app_mode, "principal": p.name, "roles": sorted(p.roles),
        "router": "deterministic rules (no LLM)" if settings.router_provider == "rules"
        else f"LLM router ({settings.llm_model}) with rule fallback",
        "agents": "deterministic specialists over synthetic data (no LLM calls in demo mode)",
        "systems": "synthetic CRM, helpdesk and billing (sample-data/business.json); writes go to a local "
                   "side_effects table — nothing is sent anywhere",
        "cost_model": "simulated USD-equivalent from a fixed price table per agent step and tool call",
        "agent_step_cost_usd": AGENT_STEP_COST, "tool_max_attempts": settings.tool_max_attempts,
        "tool_timeout_seconds": settings.tool_timeout_seconds, "credit_limit_usd": settings.credit_limit_usd,
        "default_budget": {"max_tool_calls": settings.default_max_tool_calls, "max_cost_usd": settings.default_max_cost_usd,
                           "max_seconds": settings.default_max_seconds},
        "scopes": {a: {"read": sorted(s["read"]), "propose": sorted(s["propose"])} for a, s in SCOPES.items()},
    }


@router.get("/tools")
def tools(p: Principal = Depends(require("operator"))):
    return scopes_table()
