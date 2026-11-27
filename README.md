# Enterprise Multi-Agent Platform

[![CI](https://github.com/nayges/enterprise-multi-agent-platform/actions/workflows/ci.yml/badge.svg)](https://github.com/nayges/enterprise-multi-agent-platform/actions/workflows/ci.yml)

Cross-functional AI orchestration on **LangGraph**: a router sends a business request to **sales, support and
finance** agents, each limited to its own tools; every write passes a **policy gate** and waits for a **human
approval**; state is **checkpointed in PostgreSQL** after every step so a crashed worker resumes where it stopped;
**budgets**, **bounded retries** and an **append-only event log** keep every run controlled and auditable. A
**reporting** agent consolidates the result.

> **Demo mode, honestly labelled.** The agents are deterministic rule-based specialists — no LLM is called. The CRM,
> helpdesk and billing systems are a synthetic dataset for a fictional company ("Acme Cloud Co."). Write actions only
> insert rows into a local `side_effects` table; nothing is emailed, messaged or sent to any system. Costs come from
> a fixed price table. An optional LLM router (OpenAI-compatible) exists but was only tested against a mocked HTTP
> transport.

![Task paused for human approval](screenshots/03-task-paused-for-human-approval.png)

## Problem
Companies want agents that work across departments ("prepare the weekly brief", "this customer was charged twice —
fix it and reply"). The hard part is not calling a model; it is control: which agent may touch which system, what
happens when a tool fails or the process dies halfway, how to stop a runaway task, and how to prove no write happened
without a human saying yes.

## Solution
`Request → router → specialist agents → policy gate → (human approval) → executor → consolidated report`

| Concern | Implementation |
|---|---|
| Orchestration | LangGraph `StateGraph`; specialists run one at a time via a typed queue |
| Typed state | `GraphState` TypedDict; plans, findings, proposals and decisions validated with Pydantic at every node boundary |
| Scoped tools | Per-agent read scopes and propose scopes; restricted tools callable by nobody; arguments validated (extra fields rejected) |
| Bounded retries | Up to 3 attempts, exponential backoff, per-call timeout; permanent errors are not retried |
| Persistent checkpoints | `langgraph-checkpoint-postgres` (`PostgresSaver`), thread = task; indexed in `checkpoints_index` |
| Human approvals | Graph `interrupt()` in an approval gate; resumes with `Command(resume=…)` when nothing is pending |
| Event log | Append-only `events` table, deduplication keys, live in the UI |
| Budgets | Tool calls, simulated cost and active seconds per task, charged atomically under a row lock |
| Failure recovery | Idempotent tool-call log (replay instead of re-execution), unique side-effect keys, advisory lock per task, startup/stale recovery |
| Dashboard | Metrics computed from records: success, tool error rate, recovery, latency, cost, approval compliance |

## Features
- **Tasks UI** with request templates and fault injection (transient/timeout/permanent tool faults, simulated worker
  crash after any node, a misbehaving agent, tight budgets).
- **Task detail**: graph progress by checkpoint, budget bars, approvals, consolidated report, agent runs, tool calls
  (attempts, reuse), simulated side effects and the task's event log, all live.
- **Approvals inbox** across tasks; decisions are idempotent; production mode forbids approving your own task.
- **Event log** with type/level filters; **Dashboard**; **Evaluation** (20 scenarios in-app); **Tools & policies** page.
- **Duplicate protection**: `Idempotency-Key` on `POST /tasks`, `event_id` dedupe on inbound events, idempotent
  approvals, tool-call replay, unique side-effect keys.
- **Untrusted content**: ticket text is scanned for injected instructions and never executed (a synthetic ticket
  tries to make the AI export all contacts).

## Quick start (Linux / macOS)
Requirements: Python 3.12+, Node 22+, PostgreSQL 15+ (17 tested).
```bash
git clone https://github.com/nayges/enterprise-multi-agent-platform && cd enterprise-multi-agent-platform
createdb agents                                # or use docker compose below
cp .env.example backend/.env                   # set DATABASE_URL
cd backend && python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
python -m scripts.seed --reset                 # migrations + 7 demo tasks in different states
uvicorn app.main:app --host 127.0.0.1 --port 8330
# second terminal
cd frontend && npm ci && npm run dev           # http://127.0.0.1:5430
```

### Windows (PowerShell)
```powershell
cd backend; py -3.12 -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
copy ..\.env.example .env   # edit DATABASE_URL
python -m scripts.seed --reset
uvicorn app.main:app --host 127.0.0.1 --port 8330
# another window: cd frontend; npm ci; npm run dev
```

### Docker Compose
```bash
cp .env.example .env   # set POSTGRES_PASSWORD
docker compose up --build            # http://127.0.0.1:8080 (ports bound to 127.0.0.1)
```
*The compose file is provided but was **not** executed during development (Docker was unavailable in the build
environment); the same services were run natively and tested.*

## Demo
Five-minute script: [docs/DEMO.md](docs/DEMO.md).

| | |
|---|---|
| ![](screenshots/04-approved-actions-report-and-side-effects.png) | ![](screenshots/06-recovered-from-checkpoint-with-retries.png) |
| ![](screenshots/07-prompt-injection-and-unauthorized-tool-blocked.png) | ![](screenshots/10-dashboard.png) |
| ![](screenshots/11-evaluation-20-scenarios.png) | ![](screenshots/02-approvals-inbox.png) |

## Architecture
See [ARCHITECTURE.md](ARCHITECTURE.md) (Mermaid diagrams, trust boundaries, failure paths). Stack: Python 3.12/3.13 ·
LangGraph 1.2 + PostgresSaver · FastAPI 0.115 · SQLAlchemy 2 · Alembic · PostgreSQL 17 · React 19 + TypeScript + Vite +
Tailwind · Recharts · Playwright.

## API
OpenAPI at `http://127.0.0.1:8330/docs`.

| Method & path | Role | Purpose |
|---|---|---|
| `POST /api/tasks` | operator | Create and start a task (`Idempotency-Key` header supported) |
| `GET /api/tasks` · `GET /api/tasks/{id}` | operator | List · full detail (runs, tool calls, approvals, checkpoints, side effects, report) |
| `POST /api/tasks/{id}/approve` | approver | Decide approvals (`decisions[]` or `all`); resumes the graph when none are pending |
| `POST /api/tasks/{id}/recover` | admin | Resume a task whose worker died (refused if a live worker holds it) |
| `GET /api/events` | operator | Append-only event log (`task_id`, `after_id`, `type_prefix`, `level`, `newest_first`) |
| `POST /api/events/inbound` | operator | Start a task from an external event; duplicate `event_id`s are ignored |
| `GET /api/approvals` | approver | Approval inbox |
| `GET /api/dashboard` | operator | Metrics from records |
| `POST/GET /api/evaluations` | admin/operator | Run / list the 20-scenario evaluation |
| `POST /api/admin/recover` | admin | Resume all stale tasks |
| `GET /api/tools` · `GET /api/config` · `GET /api/health` | operator / public | Scopes table · labelled config · health |

Demo mode: no login, loopback clients only. Production: `X-API-Key` for operator / approver / admin.

## Data provenance
All data is synthetic and written for this project: 8 fictional accounts, 12 opportunities, 12 tickets (one
containing a prompt-injection attempt), 11 invoices (one duplicate charge) and two quarters of revenue in
[`sample-data/business.json`](sample-data/business.json); 20 scenarios with hand-written expectations in
[`sample-data/scenarios.json`](sample-data/scenarios.json).

## Tests (actual results, 2026-11-27)
| Suite | Command | Result |
|---|---|---|
| Backend unit + integration (graph, runtime, API, security, real process-kill recovery, LLM router with mock transport, migrations, logging) | `python -m pytest --cov=backend/app` | **66 passed**, 96% line coverage |
| Scenario evaluation | `cd backend && python -m scripts.evaluate` | **20/20 scenarios** passed (3 runs) |
| Browser E2E | `cd tests/e2e && npm test` | **7 passed** |
| Frontend | `npm run lint && npm run build` | clean |
| Secret scan | `gitleaks` | no leaks |

Evaluation metrics (details and caveats in [BENCHMARKS.md](BENCHMARKS.md)): task success 90% (18/20 end `completed`;
the other two are the scenarios that *expect* `completed_with_errors` and `budget_exhausted`), tool error rate 1.4%
(1 of 70 executed calls: the injected permanent outage), 2 of 3 injected tool faults recovered by retry, 2/2 crashed
tasks recovered, approval compliance 100% (5/5 side effects had an approved approval, 0 writes without approval),
3 policy denials (2 out-of-scope tool calls, 1 over-limit credit), simulated cost $0.0149 per task, scenario latency p50 ≈ 150 ms.

## Security
See [SECURITY.md](SECURITY.md): loopback-only demo, role keys in production (refuses to start otherwise), least-privilege
tool scopes, policy gate, human approval for every write, idempotency everywhere, untrusted-content handling,
metadata-only logs, rate/body limits, security headers.

## Limitations
- **No real AI in demo mode**: agents are deterministic rules; the optional LLM router is untested against a live API.
- **Synthetic systems**: tools read a JSON dataset; writes are rows in `side_effects`. No real CRM/helpdesk/billing integration.
- **Scenario-tuned**: the rules and the 20 scenarios were written together, so 20/20 shows the controls work as
  designed, not that the router generalises to arbitrary requests.
- **Single process**: worker threads in the API process; an advisory lock prevents double execution, but there is no
  separate queue/worker fleet. Rate limiting is in-memory.
- **Recovery granularity**: a crash re-runs the interrupted node; read tools are replayed from the log and writes are
  unique, but a tool with external side effects outside this system would need its own idempotency key.
- Docker Compose was not executed; no n8n workflow is included (see [workflows/README.md](workflows/README.md); the inbound-event endpoint is where n8n would call in).
- Not production-ready: no SSO/users, no secrets manager, no load testing.

## Roadmap
LLM specialists behind the same typed proposals and policy gate; real connectors (Salesforce, Zendesk, Stripe) with
per-connector idempotency keys; separate worker processes with a durable queue; SSO with per-user approval rights;
OpenTelemetry traces; a validated n8n workflow that posts inbound events.

## Repository description and topics
*Description:* LangGraph multi-agent orchestration for sales, support and finance: typed state, scoped tools,
retries, PostgreSQL checkpoints, human approvals, budgets, event log, crash recovery and a metrics dashboard.

*Topics:* `langgraph`, `multi-agent`, `ai-agents`, `orchestration`, `fastapi`, `react`, `postgresql`,
`human-in-the-loop`, `typescript`, `playwright`, `ai-governance`, `portfolio`

## AI-assisted development
Built with an AI coding assistant working under the owner's direction: the assistant wrote the code, tests and
documentation, ran them and recorded the actual results above. Design decisions and trade-offs are explained in
[docs/INTERVIEW.md](docs/INTERVIEW.md).

## More
[CASE_STUDY.md](CASE_STUDY.md) · [BENCHMARKS.md](BENCHMARKS.md) · [docs/PORTFOLIO.md](docs/PORTFOLIO.md) ·
[CHANGELOG.md](CHANGELOG.md) · [CONTRIBUTING.md](CONTRIBUTING.md) · License: MIT ([LICENSE](LICENSE); the owner may change it).
