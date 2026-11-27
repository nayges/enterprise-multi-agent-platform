# Changelog

## 0.1.0 — 2026-11-27
- LangGraph orchestration (router, sales, support, finance, policy gate, approval gate, executor, reporting) with
  PostgreSQL checkpoints.
- Scoped tool runtime with validation, budgets, retries, timeouts, idempotent replay and fault injection.
- Human approvals, append-only event log, crash recovery (startup, stale scan, manual).
- FastAPI API, React dashboard, 20-scenario evaluation, benchmark script.
- Tests: 66 pytest (96% coverage), 7 Playwright; CI with backend, frontend, e2e and secret scan.
