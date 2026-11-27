# Benchmarks and evaluation

All numbers below were measured on 2026-11-27 on the development box (Linux VM, PostgreSQL 17 on the same machine,
Python 3.13, single uvicorn process). They describe this demo on synthetic data with deterministic agents — they are
**not** production or customer measurements.

## 1. Scenario evaluation (`backend/scripts/evaluate.py`)
**Method.** 20 scenarios in `sample-data/scenarios.json` (cross-functional, sales, support, finance, policy, security,
scope, injected tool faults, duplicate events, worker crash + recovery, budget). Each one creates a task through the
same code path as the API, applies a scripted approver (approve / reject / mixed per scenario), drives crash →
recovery where requested, and checks hand-written expectations (final status, departments, approvals, side effects,
denials, recovered tools, report content). Metrics are then computed from the stored records by `app/metrics.py`
(the same function behind the dashboard). Raw output: [`docs/eval-latest.json`](docs/eval-latest.json).

**Sample size.** 20 scenarios = 20 tasks, 72 tool calls, 10 approval decisions, 5 side effects, 2 crashes. Run 3
times; correctness metrics were identical every run, only latency varies.

| Metric | Definition | Result |
|---|---|---|
| Scenario pass rate | expectations met | **20/20** (runs 1–3) |
| Task success | finished tasks ending `completed` | **90%** (18/20). The other two are s16 (permanent billing outage → `completed_with_errors`) and s20 (`budget_exhausted`), both the *expected* outcome |
| Tool error rate | executed calls that finally failed / executed calls (denied calls excluded; a call refused for budget not counted as an error) | **1.43%** (1/70: the injected permanent outage) |
| Attempt failure rate | (retries + final failures) / attempts | 5.56% (4/72) |
| Tool recovery rate | `tool.recovered` / (`tool.recovered` + `tool.failed`) | **66.7%** (2/3). The unrecovered one is the permanent outage, which is not retried by design |
| Crash recovery rate | crashed tasks that finished after resume | **100%** (2/2: crash mid-task, crash right after a write) |
| Approval compliance | side effects linked to an approved, decided approval | **100%** (5/5); writes without approval: **0** |
| Policy denials | `policy.denied` events | 3 (credit above limit, restricted export tool, cross-department read) |
| Duplicates ignored | duplicate inbound events | 2 |
| Tool calls replayed after crash | `reuse_count` | 2 |
| Active latency per task | worker time, excluding time waiting for a human | p50 0.128 s, p95 0.323 s |
| Scenario wall time (incl. scripted approval, crash/recover) | per scenario | p50 160.8 / 147.2 / 153.5 ms; p95 346 / 328 / 329 ms (runs 1/2/3) |
| Simulated cost | fixed price table (router $0.002, specialist $0.004, reporting $0.006, read tool $0.0005, write tool $0.001) | $0.2985 total, $0.0149 mean per task |

s15's 1.19 s wall time is the injected timeout (default 1.0 s tool timeout) plus the retry.

**Limitations.** The rules and the scenarios were written together, so 20/20 proves the control mechanisms behave as
specified, not that routing generalises. Latency excludes any LLM. Faults are injected by flags, not real outages.
The capacity estimate in the JSON (`completed tasks × 20 assumed analyst minutes`) is an assumption, not a measured
saving.

## 2. API throughput smoke test (`tools/benchmark.py`)
**Method.** 40 tasks (cycling read-only request templates), 8 concurrent HTTP clients, against one uvicorn process
with 4 worker threads (so tasks queue), rate limit raised for the run, polling each task every 200 ms until it
finishes. Raw output: [`docs/benchmark-latest.json`](docs/benchmark-latest.json).

| Metric | Result |
|---|---|
| Completed | 40/40 |
| Throughput | 5.06 tasks/s (7.91 s wall) |
| `POST /tasks` latency | p50 73.3 ms, p95 131.9 ms |
| End-to-end (create → finished, seen by polling) | p50 1496 ms, p95 1964 ms, mean 1506 ms |
| Tool calls executed | 150 |

**Limitations.** One run, one machine, same-host database; polling adds up to ~200 ms; queueing behind 4 workers
dominates end-to-end time. A smoke test, not a load test.

## Reproduce
```bash
cd backend && python -m scripts.evaluate --out ../docs/eval-latest.json     # or --no-persist
uvicorn app.main:app --port 8330 &  # with RATE_LIMIT_PER_MINUTE=100000
.venv/bin/python ../tools/benchmark.py --base http://127.0.0.1:8330 --tasks 40 --clients 8 --out ../docs/benchmark-latest.json
```
