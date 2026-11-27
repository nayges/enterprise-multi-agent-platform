"""Security middleware and auth.

Demo mode: no login; only loopback clients are accepted (the server binds to 127.0.0.1 by default).
Production mode: `X-API-Key` maps to one role — operator (create tasks), approver (decide approvals),
admin (everything incl. recovery and evaluation). Keys are compared in constant time."""
from __future__ import annotations

import ipaddress
import secrets
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException, Request, status
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from .config import Settings, get_settings


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Sliding-window, per-client-IP limiter (in-memory; suitable for a single instance)."""

    def __init__(self, app, limit_per_minute: int):
        super().__init__(app)
        self.limit = limit_per_minute
        self.hits: dict[str, deque] = defaultdict(deque)
        self.lock = threading.Lock()

    async def dispatch(self, request: Request, call_next):
        if not request.url.path.startswith("/api") or request.url.path == "/api/health":
            return await call_next(request)
        key = request.client.host if request.client else "unknown"
        now = time.monotonic()
        with self.lock:
            q = self.hits[key]
            while q and now - q[0] > 60:
                q.popleft()
            if len(q) >= self.limit:
                retry = int(60 - (now - q[0])) + 1
                return JSONResponse({"detail": "Rate limit exceeded"}, status_code=429, headers={"Retry-After": str(retry)})
            q.append(now)
        return await call_next(request)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if not request.url.path.startswith(("/docs", "/redoc")):
            response.headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
        response.headers.setdefault("Cache-Control", "no-store")
        return response


class BodySizeLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, max_bytes: int):
        super().__init__(app)
        self.max_bytes = max_bytes

    async def dispatch(self, request: Request, call_next):
        cl = request.headers.get("content-length")
        if cl and cl.isdigit() and int(cl) > self.max_bytes:
            return JSONResponse({"detail": "Request body too large"}, status_code=413)
        return await call_next(request)


def is_loopback(host: str | None) -> bool:
    if host in (None, "testclient", "localhost"):
        return host is not None
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


ROLE_RANK = {"operator": 1, "approver": 1, "admin": 2}


@dataclass(frozen=True)
class Principal:
    name: str
    roles: frozenset[str]


def production_problems(settings: Settings) -> list[str]:
    if settings.app_mode != "production":
        return []
    problems = []
    keys = {"OPERATOR_API_KEY": settings.operator_api_key, "APPROVER_API_KEY": settings.approver_api_key,
            "ADMIN_API_KEY": settings.admin_api_key}
    vals = []
    for name, k in keys.items():
        v = k.get_secret_value() if k else ""
        if len(v) < 24:
            problems.append(f"{name} must be set (24+ characters)")
        vals.append(v)
    if len(set(vals)) != len(vals):
        problems.append("operator, approver and admin keys must be different (separation of duties)")
    if settings.demo_allow_remote:
        problems.append("DEMO_ALLOW_REMOTE has no meaning in production; unset it")
    if "*" in settings.cors_origin_list:
        problems.append("CORS_ORIGINS must not be '*'")
    return problems


def current_principal(request: Request, x_api_key: str | None = Header(default=None),
                      settings: Settings = Depends(get_settings)) -> Principal:
    if settings.app_mode == "demo":
        host = request.client.host if request.client else None
        if not settings.demo_allow_remote and not is_loopback(host):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Demo mode only accepts loopback clients")
        return Principal("demo-user", frozenset({"operator", "approver", "admin"}))
    for role, key in (("operator", settings.operator_api_key), ("approver", settings.approver_api_key),
                      ("admin", settings.admin_api_key)):
        if key and x_api_key and secrets.compare_digest(key.get_secret_value(), x_api_key):
            roles = {"operator", "approver", "admin"} if role == "admin" else {role}
            return Principal(role, frozenset(roles))
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Valid X-API-Key required")


def require(role: str):
    def dep(p: Principal = Depends(current_principal)) -> Principal:
        if role not in p.roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"{role} role required")
        return p
    return dep
