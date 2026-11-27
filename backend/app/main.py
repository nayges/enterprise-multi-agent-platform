"""FastAPI application entry point."""
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from .config import get_settings
from .logging_setup import setup_logging
from .routers import events, insights, system, tasks
from .security import BodySizeLimitMiddleware, RateLimitMiddleware, SecurityHeadersMiddleware, production_problems

log = logging.getLogger("agents")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    problems = production_problems(settings)
    if problems:
        raise RuntimeError("Refusing to start in production mode: " + "; ".join(problems))
    if os.environ.get("AUTO_MIGRATE", "true").lower() == "true":
        from .migrate import upgrade

        upgrade(settings.database_url)
    from .orchestrator import runner

    runner.graph()  # opens the checkpoint pool and creates LangGraph's tables if needed
    if settings.recover_on_startup:
        # Nothing of this process is running yet, so every 'running'/'queued' task is orphaned.
        ids = runner.recover(force=True)
        if ids:
            log.info("recovered tasks on startup", extra={"count": len(ids)})
    yield
    runner.shutdown()


def create_app() -> FastAPI:
    settings = get_settings()
    setup_logging()
    app = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        description=(
            "Cross-functional multi-agent orchestration on LangGraph: router -> sales/support/finance specialists -> "
            "policy gate -> human approval -> executor -> consolidated report. Typed state, scoped tools, bounded "
            "retries, PostgreSQL checkpoints, budgets and an append-only event log. Demo mode uses deterministic agents "
            "over synthetic data (no LLM, no external writes) and only accepts loopback clients; production mode "
            "requires X-API-Key (operator / approver / admin)."
        ),
        lifespan=lifespan,
    )
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(RateLimitMiddleware, limit_per_minute=settings.rate_limit_per_minute)
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_request_bytes)
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origin_list, allow_methods=["GET", "POST"],
                       allow_headers=["Content-Type", "X-API-Key", "Idempotency-Key"])

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError):
        errors = [{"loc": [str(x) for x in e.get("loc", [])], "msg": e.get("msg"), "type": e.get("type")}
                  for e in exc.errors()]
        return JSONResponse({"detail": "Validation failed", "errors": errors}, status_code=422)

    @app.exception_handler(SQLAlchemyError)
    async def db_handler(request: Request, exc: SQLAlchemyError):
        log.error("database error", extra={"exc_type": type(exc).__name__, "path": request.url.path})
        return JSONResponse({"detail": "Database error"}, status_code=503)

    @app.exception_handler(Exception)
    async def generic_handler(request: Request, exc: Exception):
        log.error("unhandled error", extra={"exc_type": type(exc).__name__, "path": request.url.path})
        return JSONResponse({"detail": "Internal server error"}, status_code=500)

    for r in (system.router, tasks.router, events.router, insights.router):
        app.include_router(r)
    return app


app = create_app()
