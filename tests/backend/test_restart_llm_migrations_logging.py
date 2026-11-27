import json
import logging
import os
import subprocess
import sys
from pathlib import Path

import httpx
from sqlalchemy import inspect, select

from app.config import get_settings
from app.db import get_engine
from app.logging_setup import JsonFormatter
from app.models import Approval, SideEffect, Task, ToolCall
from app.orchestrator import runner
from app.orchestrator.llm import route_with_llm
from app.orchestrator.runtime import session
from conftest import make_task

BACKEND = Path(__file__).resolve().parents[2] / "backend"


def test_real_process_death_then_restart_recovery():
    """Kill the worker process for real (os._exit inside the graph) and resume from the PostgreSQL checkpoint."""
    tid = make_task("Prepare the weekly cross-functional brief for Northwind.", options={"crash_after": "finance"})
    code = f"from app.orchestrator import runner; runner.run_task({tid!r})"
    env = {**os.environ, "CRASH_MODE": "exit"}
    p = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, env=env, capture_output=True, timeout=60)
    assert p.returncode == 70, p.stderr.decode()[-500:]
    with session() as s:
        assert s.get(Task, tid).status == "running"
        executed_before = {c.idempotency_key: c.attempts for c in
                           s.execute(select(ToolCall).where(ToolCall.task_id == tid)).scalars()}
    assert len(executed_before) == 5  # sales 2, support 2, finance 1 - all ran before the crash
    assert runner.run_task(tid) == "completed"  # "restarted" process: continues from the last checkpoint
    with session() as s:
        calls = s.execute(select(ToolCall).where(ToolCall.task_id == tid)).scalars().all()
    assert {c.idempotency_key: c.attempts for c in calls if c.idempotency_key in executed_before} == executed_before
    assert sum(c.reuse_count for c in calls) == 1  # only finance's call was replayed (its node was re-run)


def test_real_process_death_after_write_never_duplicates_effect():
    tid = make_task("Move OPP-103 to negotiation.", options={"crash_after": "executor"})
    assert runner.run_task(tid) == "waiting_approval"
    with session() as s:
        ap = s.execute(select(Approval).where(Approval.task_id == tid)).scalar_one()
    runner.decide(tid, [{"approval_id": ap.id, "decision": "approve"}], "alice")
    code = f"from app.orchestrator import runner; runner.run_task({tid!r}, resume={{'by': 'alice'}})"
    p = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, env={**os.environ, "CRASH_MODE": "exit"},
                       capture_output=True, timeout=60)
    assert p.returncode == 70
    assert runner.run_task(tid) == "completed"
    with session() as s:
        assert len(s.execute(select(SideEffect).where(SideEffect.task_id == tid)).scalars().all()) == 1


def _llm_transport(content: str, status: int = 200):
    def handler(request: httpx.Request):
        assert request.headers["authorization"] == "Bearer test-token-not-real"
        body = json.loads(request.content)
        assert body["temperature"] == 0
        return httpx.Response(status, json={"choices": [{"message": {"content": content}}]})
    return httpx.MockTransport(handler)


def test_llm_router_validates_output_and_falls_back(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "test-token-not-real")
    get_settings.cache_clear()
    try:
        good = json.dumps({"departments": ["finance"], "account_ids": ["ACC-004", "ACC-999"],
                           "actions": [{"type": "issue_credit", "account_id": "ACC-004", "amount_usd": 100}]})
        plan = route_with_llm("credit harbor point 100", transport=_llm_transport(good))
        assert plan.router.startswith("llm:") and plan.account_ids == ["ACC-004"] and plan.actions[0].amount_usd == 100
        evil = json.dumps({"departments": ["finance", "root"], "actions": [{"type": "drop_database"}]})
        assert route_with_llm("Review the open pipeline", transport=_llm_transport(evil)).router == "rules"
        assert route_with_llm("Review the open pipeline", transport=_llm_transport("not json")).router == "rules"
        assert route_with_llm("Review the open pipeline", transport=_llm_transport("{}", 503)).router == "rules"
    finally:
        get_settings.cache_clear()
    assert route_with_llm("Review the open pipeline").router == "rules"  # no key -> rules


def test_migrations_create_expected_tables():
    names = set(inspect(get_engine()).get_table_names())
    for t in ("tasks", "agent_runs", "tool_calls", "checkpoints_index", "approvals", "budgets", "events",
              "side_effects", "evaluation_runs", "alembic_version", "checkpoints", "checkpoint_writes"):
        assert t in names


def test_event_logs_contain_no_request_text():
    lines = []

    class H(logging.Handler):
        def emit(self, record):
            lines.append(JsonFormatter().format(record))
    h = H()
    logging.getLogger("agents").addHandler(h)
    try:
        tid = make_task("Weekly brief for Northwind: secret-codename-ZEBRA")
        runner.run_task(tid)
    finally:
        logging.getLogger("agents").removeHandler(h)
    assert lines and all(json.loads(x)["msg"] == "event" for x in lines)
    joined = "\n".join(lines)
    assert "ZEBRA" not in joined and "Northwind" not in joined and "225000" not in joined
