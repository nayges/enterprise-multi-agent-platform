# 5-minute demo script

Setup (once): `cd backend && python -m scripts.seed --reset && uvicorn app.main:app --port 8330`, then
`cd frontend && npm run dev` and open http://127.0.0.1:5430. The amber **Demo mode** banner says it — rule-based agents, synthetic
data, nothing is sent anywhere.

| Time | Do | Say |
|---|---|---|
| 0:00 | **Tasks** page; point at the recent tasks seeded in different states | "One request goes to a router, then to sales, support and finance agents. Each only sees its own systems." |
| 0:30 | Click **Weekly brief (all teams)** → **Run task**; open it | "Graph progress comes from PostgreSQL checkpoints — one per node. Tool calls show attempts and budget usage. The reporting agent consolidates the findings." |
| 1:15 | Click **Duplicate charge → credit + reply** → **Run task** | "Finance proposes an $840 credit, support drafts a reply. Both are writes, so the policy gate checks them and the graph pauses." |
| 1:45 | On the task (or **Approvals**), **Approve** both | "Only after approval does the executor run. Side effects are simulated rows with unique keys — clicking twice cannot double-refund." |
| 2:15 | **Credit above limit** → Run | "$2,500 is above the $1,000 policy — denied before a human even sees it." |
| 2:40 | **Support status (injected ticket)** + tick *Support agent misbehaves* → Run | "The ticket tries to make the AI export all contacts: it's flagged as untrusted text. When I force the agent to call the export tool anyway, the scope check denies it." |
| 3:20 | **Weekly brief**, tick *CRM pipeline fails twice*, choose crash after **sales** → Run; then **Recover from checkpoint** | "The CRM retries recover the call. The worker 'dies' after sales; the task resumes from the last checkpoint, and completed tool calls are replayed from the log instead of re-run." |
| 4:00 | **Events** page | "Every step is in an append-only event log: retries, denials, approvals, crash, recovery." |
| 4:20 | **Dashboard**, then **Evaluation** → run | "Metrics come from the records: success, tool error rate, recovery, latency, simulated cost, approval compliance. The 20-scenario suite runs in a few seconds." |
| 4:50 | **About** | "Limitations: no LLM in demo mode, synthetic systems, scenario-tuned rules." |

## Regenerating screenshots
```bash
cd tests/e2e && npm ci && npx playwright install chromium
PYTHON=$PWD/../../backend/.venv/bin/python npm run screenshots     # writes ../../screenshots/*.png
```
