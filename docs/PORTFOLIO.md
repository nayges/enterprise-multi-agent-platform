# Portfolio summary

**Enterprise Multi-Agent Platform** — LangGraph · FastAPI · PostgreSQL · React · TypeScript · Playwright (AI-assisted build)

Resume bullets (truthful to what exists in the repository):
- Built (AI-assisted) a LangGraph multi-agent orchestrator for sales, support and finance with scoped tools, a policy
  gate and human approval for every write; 0 writes without approval across a 20-scenario evaluation (5/5 compliant).
- Implemented failure handling with PostgreSQL checkpoints, idempotent tool-call replay, bounded retries and budgets;
  simulated worker crashes recovered in 2/2 scenarios without repeating side effects.
- Delivered a React dashboard and API with an append-only event log and record-based metrics, covered by 66 backend
  tests (96% coverage), 7 Playwright browser tests and GitHub Actions CI.

All data is synthetic; agents are rule-based in demo mode (no LLM).
