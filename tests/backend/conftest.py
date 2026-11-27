import os
import time

os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://agents:agents_local_dev@localhost:5433/agents_test")
os.environ.setdefault("TOOL_TIMEOUT_SECONDS", "0.3")
os.environ.setdefault("TOOL_BACKOFF_SECONDS", "0")
os.environ.setdefault("APP_MODE", "demo")
os.environ.setdefault("RATE_LIMIT_PER_MINUTE", "10000")
os.environ.setdefault("STALE_AFTER_SECONDS", "1")

import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.db import get_engine  # noqa: E402
from app.migrate import upgrade  # noqa: E402

TABLES = "side_effects, tool_calls, approvals, checkpoints_index, agent_runs, events, budgets, tasks, evaluation_runs"


@pytest.fixture(scope="session", autouse=True)
def _schema():
    get_settings.cache_clear()
    upgrade(os.environ["DATABASE_URL"])
    from app.orchestrator import runner

    runner.graph()
    yield
    runner.shutdown()


@pytest.fixture(autouse=True)
def clean():
    with get_engine().begin() as c:
        c.execute(text(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE"))
        c.execute(text("TRUNCATE checkpoint_writes, checkpoint_blobs, checkpoints"))
    yield


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app()) as c:
        yield c


def make_task(request: str, **kw):
    from app.orchestrator import runner

    t, _ = runner.create_task(title=kw.pop("title", request[:60]), request=request, requested_by=kw.pop("by", "tester"), **kw)
    return t.id


def wait_status(client, task_id: str, statuses=("completed", "completed_with_errors", "failed", "budget_exhausted",
                                                  "waiting_approval"), timeout=15.0) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        t = client.get(f"/api/tasks/{task_id}").json()
        if t["status"] in statuses:
            return t
        time.sleep(0.05)
    raise AssertionError(f"task {task_id} stuck in {t['status']}")
