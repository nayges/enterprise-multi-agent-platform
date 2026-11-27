from sqlalchemy import select

from app.models import SideEffect
from app.orchestrator.runtime import session
from conftest import wait_status


def test_health_config_tools(client):
    assert client.get("/api/health").json() == {"status": "ok"}
    cfg = client.get("/api/config").json()
    assert cfg["mode"] == "demo" and "no LLM" in cfg["router"] and "simulated" in cfg["cost_model"]
    tools = client.get("/api/tools").json()
    assert any(t["tool"] == "billing.delete_invoice" and t["restricted"] for t in tools)


def test_create_task_runs_in_background(client):
    r = client.post("/api/tasks", json={"request": "Prepare the weekly cross-functional brief for Northwind."})
    assert r.status_code == 201
    tid = r.json()["id"]
    t = wait_status(client, tid)
    assert t["status"] == "completed"
    assert len(t["checkpoints"]) == 6 and t["report"]["sections"]
    assert t["budget"]["tool_calls_used"] == 6
    lst = client.get("/api/tasks").json()
    assert lst[0]["id"] == tid


def test_idempotency_key_prevents_duplicate_tasks(client):
    body = {"request": "Review the open pipeline"}
    a = client.post("/api/tasks", json=body, headers={"Idempotency-Key": "abc-123"})
    b = client.post("/api/tasks", json=body, headers={"Idempotency-Key": "abc-123"})
    assert a.status_code == 201 and b.status_code == 200
    assert a.json()["id"] == b.json()["id"] and b.json()["duplicate"] is True
    wait_status(client, a.json()["id"])
    assert len(client.get("/api/tasks").json()) == 1


def test_inbound_event_deduplication(client):
    ev = {"event_id": "evt-42", "source": "n8n", "request": "Summarise overdue invoices for Bluefin."}
    first = client.post("/api/events/inbound", json=ev)
    second = client.post("/api/events/inbound", json=ev)
    third = client.post("/api/events/inbound", json=ev)
    assert first.status_code == 201 and second.status_code == 200 and third.status_code == 200
    assert first.json()["task_id"] == second.json()["task_id"] == third.json()["task_id"]
    wait_status(client, first.json()["task_id"])
    evs = client.get("/api/events", params={"task_id": first.json()["task_id"]}).json()
    assert sum(e["type"] == "inbound.duplicate" for e in evs) == 2


def test_approval_workflow_over_http(client):
    tid = client.post("/api/tasks", json={"request": "Granite Fabrication was charged twice. Refund the duplicate and reply to T-2005."}).json()["id"]
    t = wait_status(client, tid)
    assert t["status"] == "waiting_approval" and t["pending_approvals"] == 2
    pending = client.get("/api/approvals").json()
    assert {a["tool"] for a in pending} == {"billing.issue_credit", "helpdesk.send_customer_reply"}
    credit = next(a for a in pending if a["tool"] == "billing.issue_credit")
    reply = next(a for a in pending if a["tool"] == "helpdesk.send_customer_reply")
    r = client.post(f"/api/tasks/{tid}/approve", json={"decisions": [
        {"approval_id": credit["id"], "decision": "approve", "note": "verified duplicate"}]})
    assert r.status_code == 200 and r.json()["remaining"] == 1
    r = client.post(f"/api/tasks/{tid}/approve", json={"decisions": [
        {"approval_id": reply["id"], "decision": "reject", "note": "will call instead"}]})
    assert r.json()["should_resume"] is True
    t = wait_status(client, tid, statuses=("completed",))
    assert [e["tool"] for e in t["side_effects"]] == ["billing.issue_credit"]
    assert t["side_effects"][0]["payload"]["amount_usd"] == 840.0
    assert client.get("/api/approvals").json() == []


def test_approve_all_shortcut_and_conflicts(client):
    tid = client.post("/api/tasks", json={"request": "Move OPP-106 to closed won."}).json()["id"]
    wait_status(client, tid)
    assert client.post(f"/api/tasks/{tid}/approve", json={"all": "approve"}).json()["changed"] == 1
    wait_status(client, tid, statuses=("completed",))
    assert client.post(f"/api/tasks/{tid}/approve", json={"all": "approve"}).status_code == 409
    other = client.post("/api/tasks", json={"request": "Move OPP-103 to negotiation."}).json()["id"]
    wait_status(client, other)
    bad = client.post(f"/api/tasks/{tid}/approve", json={"decisions": [
        {"approval_id": "apr_0000000000000000", "decision": "approve"}]})
    assert bad.status_code == 422


def test_crash_and_manual_recovery_over_http(client):
    tid = client.post("/api/tasks", json={"request": "Review the open pipeline",
                                          "options": {"crash_after": "sales"}}).json()["id"]
    import time

    for _ in range(100):
        evs = [e["type"] for e in client.get("/api/events", params={"task_id": tid}).json()]
        if "worker.crashed" in evs:
            break
        time.sleep(0.05)
    assert client.get(f"/api/tasks/{tid}").json()["status"] == "running"
    r = client.post(f"/api/tasks/{tid}/recover")
    assert r.status_code == 200
    t = wait_status(client, tid, statuses=("completed",))
    assert t["recoveries"] == 1
    assert client.post(f"/api/tasks/{tid}/recover").status_code == 409


def test_events_filters(client):
    tid = client.post("/api/tasks", json={"request": "Review the open pipeline"}).json()["id"]
    wait_status(client, tid)
    all_ev = client.get("/api/events", params={"task_id": tid}).json()
    ids = [e["id"] for e in all_ev]
    assert ids == sorted(ids) and all_ev[0]["type"] == "task.created"
    later = client.get("/api/events", params={"task_id": tid, "after_id": ids[2]}).json()
    assert [e["id"] for e in later] == ids[3:]
    tools = client.get("/api/events", params={"task_id": tid, "type_prefix": "tool."}).json()
    assert tools and all(e["type"].startswith("tool.") for e in tools)
    newest = client.get("/api/events", params={"newest_first": True, "limit": 1}).json()
    assert newest[0]["id"] == ids[-1]


def test_validation_and_not_found(client):
    assert client.get("/api/tasks/tsk_missing").status_code == 404
    r = client.post("/api/tasks", json={"request": "x"})
    assert r.status_code == 422 and r.json()["detail"] == "Validation failed"
    assert client.post("/api/tasks", json={"request": "pipeline", "options": {"faults": [{"tool": "rm.rf"}]}}).status_code == 422
    assert client.post("/api/tasks", json={"request": "pipeline", "unknown": 1}).status_code == 422
    assert client.post("/api/tasks", json={"request": "pipeline", "budget": {"max_tool_calls": 0}}).status_code == 422
    assert client.post("/api/events/inbound", json={"event_id": "bad id!", "source": "x1", "request": "abc"}).status_code == 422


def test_dashboard_and_evaluation(client):
    tid = client.post("/api/tasks", json={"request": "Move OPP-106 to closed won."}).json()["id"]
    wait_status(client, tid)
    client.post(f"/api/tasks/{tid}/approve", json={"all": "approve"})
    wait_status(client, tid, statuses=("completed",))
    d = client.get("/api/dashboard").json()
    assert d["tasks"] == 1 and d["approval_compliance"] == 1.0 and d["writes_without_approval"] == 0
    assert d["capacity_estimate"]["estimated_minutes"] == 20.0 and "not realised" in d["capacity_estimate"]["label"]
    r = client.post("/api/evaluations")
    assert r.status_code == 201
    m = r.json()["metrics"]
    assert m["scenarios"] == 20 and m["passed"] == 20
    assert client.get("/api/dashboard").json()["tasks"] == 1  # evaluation tasks are excluded by default
    runs = client.get("/api/evaluations").json()
    assert runs[0]["metrics"]["passed"] == 20
    assert len(client.get(f"/api/evaluations/{runs[0]['id']}").json()["results"]) == 20
    assert client.get("/api/evaluations/999").status_code == 404
    with session() as s:
        assert len(s.execute(select(SideEffect)).scalars().all()) == 1 + 5
