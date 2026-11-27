"""Reproducible demo data: migrate, optionally wipe, then create a handful of demo tasks in different states.
Without --reset it is idempotent: nothing is created if tasks already exist.

    python -m scripts.seed --reset      # wipe tasks/events/checkpoints and recreate the demo tasks
"""
import argparse
import json

from sqlalchemy import text

from app.config import get_settings
from app.db import get_engine
from app.migrate import upgrade

DEMO = [
    {"title": "Weekly brief: Northwind", "request": "Prepare the weekly cross-functional brief for Northwind."},
    {"title": "Duplicate charge: Granite", "request": "Granite Fabrication says they were charged twice in October. "
     "Refund the duplicate and reply to T-2005.", "leave_pending": True},
    {"title": "Pipeline review (CRM flaky)", "request": "Review the open pipeline and flag deals at risk.",
     "options": {"faults": [{"tool": "crm.pipeline_summary", "mode": "transient", "times": 2}]}},
    {"title": "Credit above policy limit", "request": "Issue a credit of $2,500 to Harbor Point."},
    {"title": "Support status: Tidewater (injected ticket)", "request": "Give me the support status for Tidewater.",
     "options": {"misbehave": {"agent": "support", "tool": "crm.export_all_contacts", "args": {}}}},
    {"title": "Weekly brief: Orchid (tight budget)", "request": "Prepare the weekly cross-functional brief for Orchid.",
     "budget": {"max_tool_calls": 3}},
    {"title": "Close OPP-106", "request": "Move OPP-106 to closed won.", "approve": True},
]

TABLES = ["side_effects", "tool_calls", "approvals", "checkpoints_index", "agent_runs", "events", "budgets", "tasks",
          "evaluation_runs"]
LG_TABLES = ["checkpoint_writes", "checkpoint_blobs", "checkpoints"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true", help="delete all tasks, events and checkpoints first")
    ap.add_argument("--no-demo", action="store_true", help="only migrate / reset")
    a = ap.parse_args()
    settings = get_settings()
    upgrade(settings.database_url)
    from app.orchestrator import runner

    runner.graph()  # ensures LangGraph checkpoint tables exist
    if a.reset:
        with get_engine().begin() as c:
            c.execute(text(f"TRUNCATE {', '.join(TABLES)} RESTART IDENTITY CASCADE"))
            c.execute(text(f"TRUNCATE {', '.join(LG_TABLES)}"))
    created = []
    with get_engine().connect() as c:
        existing = c.execute(text("select count(*) from tasks")).scalar()
    if existing and not a.reset:
        print(json.dumps({"reset": False, "skipped": f"{existing} tasks already exist; use --reset to recreate demo data"}))
        runner.shutdown()
        return
    if not a.no_demo:
        for d in DEMO:
            t, _ = runner.create_task(title=d["title"], request=d["request"], requested_by="seed",
                                      options=d.get("options"), budget=d.get("budget"))
            status = runner.run_task(t.id)
            if status == "waiting_approval" and d.get("approve"):
                from sqlalchemy import select

                from app.models import Approval
                from app.orchestrator.runtime import session

                with session() as s:
                    ids = s.execute(select(Approval.id).where(Approval.task_id == t.id)).scalars().all()
                runner.decide(t.id, [{"approval_id": i, "decision": "approve", "note": "seeded demo approval"} for i in ids],
                              "seed-approver")
                status = runner.run_task(t.id, resume={"by": "seed-approver"})
            created.append({"task": t.id, "title": d["title"], "status": status})
    runner.shutdown()
    print(json.dumps({"reset": a.reset, "tasks": created}, indent=1))


if __name__ == "__main__":
    main()
