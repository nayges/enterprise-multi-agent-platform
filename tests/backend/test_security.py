import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import create_app
from app.security import production_problems

K = {"OPERATOR_API_KEY": "op-key-0123456789abcdefghij", "APPROVER_API_KEY": "ap-key-0123456789abcdefghij",
     "ADMIN_API_KEY": "ad-key-0123456789abcdefghij"}


def remote(app, host="203.0.113.9"):
    async def wrapped(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": (host, 50000)}
        await app(scope, receive, send)
    return wrapped


def test_demo_rejects_non_loopback_clients():
    with TestClient(remote(create_app())) as c:
        assert c.get("/api/tasks").status_code == 403
        assert c.get("/api/health").status_code == 200
        assert c.post("/api/tasks", json={"request": "Review the open pipeline"}).status_code == 403


def test_production_refuses_insecure_settings():
    assert production_problems(Settings(app_mode="production"))
    same = Settings(app_mode="production", operator_api_key="x" * 30, approver_api_key="x" * 30, admin_api_key="x" * 30)
    assert any("different" in p for p in production_problems(same))
    star = Settings(app_mode="production", cors_origins="*", **{k.lower(): v for k, v in K.items()})
    assert any("CORS" in p for p in production_problems(star))
    ok = Settings(app_mode="production", **{k.lower(): v for k, v in K.items()})
    assert production_problems(ok) == []


@pytest.fixture
def prod(monkeypatch):
    monkeypatch.setenv("APP_MODE", "production")
    for k, v in K.items():
        monkeypatch.setenv(k, v)
    get_settings.cache_clear()
    with TestClient(create_app()) as c:
        yield c
    get_settings.cache_clear()


def test_production_role_separation(prod):
    op, ap, ad = ({"X-API-Key": K[k]} for k in ("OPERATOR_API_KEY", "APPROVER_API_KEY", "ADMIN_API_KEY"))
    assert prod.get("/api/tasks").status_code == 401
    assert prod.get("/api/tasks", headers={"X-API-Key": "wrong"}).status_code == 401
    r = prod.post("/api/tasks", json={"request": "Move OPP-106 to closed won."}, headers=op)
    assert r.status_code == 201
    tid = r.json()["id"]
    import time

    for _ in range(100):
        if prod.get(f"/api/tasks/{tid}", headers=op).json()["status"] == "waiting_approval":
            break
        time.sleep(0.05)
    assert prod.post(f"/api/tasks/{tid}/approve", json={"all": "approve"}, headers=op).status_code == 403
    assert prod.post("/api/tasks", json={"request": "pipeline"}, headers=ap).status_code == 403
    assert prod.post(f"/api/tasks/{tid}/approve", json={"all": "approve"}, headers=ap).status_code == 200
    assert prod.post("/api/admin/recover", headers=ap).status_code == 403
    assert prod.post("/api/admin/recover", headers=ad).status_code == 200


def test_requester_cannot_approve_own_task_in_production(prod):
    ad = {"X-API-Key": K["ADMIN_API_KEY"]}
    tid = prod.post("/api/tasks", json={"request": "Move OPP-106 to closed won."}, headers=ad).json()["id"]
    import time

    for _ in range(100):
        if prod.get(f"/api/tasks/{tid}", headers=ad).json()["status"] == "waiting_approval":
            break
        time.sleep(0.05)
    r = prod.post(f"/api/tasks/{tid}/approve", json={"all": "approve"}, headers=ad)
    assert r.status_code == 403 and "own task" in r.json()["detail"]


def test_security_headers_body_limit_and_rate_limit(monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "3")
    monkeypatch.setenv("MAX_REQUEST_BYTES", "2000")
    get_settings.cache_clear()
    try:
        with TestClient(create_app()) as c:
            r = c.get("/api/config")
            assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"
            assert "default-src 'none'" in r.headers["content-security-policy"]
            big = c.post("/api/tasks", content=b"x" * 3000, headers={"content-type": "application/json"})
            assert big.status_code == 413
            codes = [c.get("/api/tools").status_code for _ in range(4)]
            assert 429 in codes
    finally:
        get_settings.cache_clear()


def test_cors_allows_only_configured_origin(client):
    ok = client.options("/api/tasks", headers={"Origin": "http://127.0.0.1:5430", "Access-Control-Request-Method": "POST"})
    bad = client.options("/api/tasks", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    assert ok.headers.get("access-control-allow-origin") == "http://127.0.0.1:5430"
    assert "access-control-allow-origin" not in bad.headers
