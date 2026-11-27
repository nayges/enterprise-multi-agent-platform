# Architecture

## Components
```mermaid
flowchart LR
  subgraph UI["React UI (127.0.0.1:5430)"]
    T[Tasks + fault injection] --- D[Task detail]
    A[Approvals inbox] --- E[Event log]
    DB1[Dashboard] --- EV[Evaluation]
  end
  subgraph API["FastAPI (127.0.0.1:8330)"]
    SEC[Auth: loopback demo / X-API-Key roles<br/>rate + body limits, headers]
    R[tasks / events / insights routers]
    W[Worker threads<br/>advisory lock per task]
    subgraph G["LangGraph StateGraph"]
      RT[router] --> SA[sales] & SU[support] & FI[finance]
      SA & SU & FI --> PG[policy gate]
      PG --> AG[approval gate<br/>interrupt] --> EX[executor] --> RP[reporting]
      PG --> RP
    end
    TOOLS[Scoped tool executor<br/>validation · budget · retries · timeout · idempotency]
  end
  PGDB[(PostgreSQL<br/>tasks · budgets · agent_runs · tool_calls · approvals<br/>events · checkpoints_index · side_effects<br/>+ LangGraph checkpoint tables)]
  DATA[(Synthetic CRM / helpdesk / billing<br/>sample-data/business.json)]
  UI --> SEC --> R --> W --> G
  SA & SU & FI & RP & EX --> TOOLS
  TOOLS --> DATA
  TOOLS --> PGDB
  G -. PostgresSaver .-> PGDB
  RT -. optional .-> LLM[(OpenAI-compatible API)]
```

## Graph and state
`GraphState` (TypedDict): `task_id, request, options, plan, queue, findings, proposals, decisions, executed, errors,
halted, report`. Nodes validate what they read and write with Pydantic models (`Plan`, `Finding`, `Proposal`,
`Decision`).

```mermaid
stateDiagram-v2
  [*] --> router
  router --> sales: queue
  router --> support: queue
  router --> finance: queue
  sales --> dispatch
  support --> dispatch
  finance --> dispatch
  dispatch --> sales
  dispatch --> support
  dispatch --> finance
  dispatch --> policy_gate: queue empty
  dispatch --> reporting: budget exhausted
  policy_gate --> approval_gate: approvals pending
  policy_gate --> executor: all decided, some approved
  policy_gate --> reporting: nothing to execute
  approval_gate --> executor: human decided (resume)
  executor --> reporting
  reporting --> [*]
```
(`dispatch` is a conditional edge, not a node.)

## Approval sequence
```mermaid
sequenceDiagram
  participant U as Operator
  participant API
  participant W as Worker
  participant G as LangGraph
  participant H as Approver
  U->>API: POST /tasks (Idempotency-Key)
  API->>W: submit(task)
  W->>G: stream(input) — checkpoint after each node
  G-->>W: interrupt() at approval_gate
  W->>API: status = waiting_approval
  H->>API: POST /tasks/{id}/approve
  API->>API: decide (row lock, idempotent)
  API->>W: submit(task, resume)
  W->>G: Command(resume) — executor writes side effects (unique per approval)
  G-->>W: report
```

## Data model
`tasks` (status, options, plan, report, idempotency key, source event id, recoveries, heartbeat) 1–1 `budgets`
(limits, used, exhausted reason) · 1–n `agent_runs` (agent, attempt, status, latency, simulated cost) · 1–n `tool_calls`
(tool, args, idempotency key **unique**, attempts, reuse count, status, approval) · 1–n `approvals` (action key
**unique**, risk, status, decided by) · 1–n `checkpoints_index` (LangGraph checkpoint id, step, node) · 1–n `events`
(append-only, dedupe key **unique**) · 1–n `side_effects` (idempotency key **unique**, approval FK required) ·
`evaluation_runs`. Check constraints on statuses and budget limits. Schema by Alembic `0001`; LangGraph's
`PostgresSaver` owns its own tables.

## Trust boundaries
| Boundary | Control |
|---|---|
| Browser/network → API | Demo: loopback clients only; production: role API keys (constant-time compare), refuse to start with missing/equal keys |
| Request text → router | Untrusted: rules or LLM may only choose allow-listed departments/actions; LLM JSON validated, fallback to rules |
| Agent → tools | Agent-specific read scope; writes cannot be called directly; restricted tools callable by nobody; args validated |
| Retrieved content (tickets) → agent | Treated as data, scanned for injected instructions, never followed |
| Proposal → write | Policy gate (scope, args, limits, content rules) → human approval → executor checks the approval again |
| Worker → external systems | None in demo: writes are local `side_effects` rows |

## Failure paths
| Failure | Behaviour |
|---|---|
| Tool transient error / timeout | Retry with backoff (max 3 attempts); `tool.retry`, `tool.recovered` events |
| Tool permanent error | No retry; agent section `degraded`; task `completed_with_errors`; partial report |
| Out-of-scope / restricted tool call | Denied before execution; `policy.denied` event; denied tool-call row |
| Budget exceeded | Charge refused atomically; remaining agents skipped; `budget_exhausted` with partial report |
| Worker crash | Task stays `running`; recovery (`/recover`, stale scan or startup) resumes from last checkpoint; interrupted node re-runs, its tool calls are replayed from the log; side effects cannot repeat |
| Two workers / double click | Per-task advisory lock: second run is skipped (`run.skipped`) |
| Duplicate request / event | Same task returned (`Idempotency-Key`, `event_id`) |
| Approval decided twice | Ignored (only `pending` rows change) |
| Unexpected exception | Task `failed` with error type; event `task.failed`; no partial writes beyond already-approved effects |
| LLM router failure | Two attempts, then rules (`router.fallback`) |

## n8n
Optional in the brief; **not included**. `POST /api/events/inbound` is the integration point an n8n webhook would
call; no workflow JSON is shipped because none was built and validated.
