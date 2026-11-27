"""HTTP benchmark: submit N tasks concurrently to a running backend and measure end-to-end completion.

    RATE_LIMIT_PER_MINUTE=100000 uvicorn ...   # the default limit (240/min) would throttle the polling
    python tools/benchmark.py --base http://127.0.0.1:8330 --tasks 40 --out docs/benchmark-latest.json

Uses read-only requests (no approvals needed) so every task runs to completion. Not a load test."""
import argparse
import json
import statistics
import time
from concurrent.futures import ThreadPoolExecutor

import httpx

REQUESTS = [
    "Prepare the weekly cross-functional brief for Northwind.",
    "Review the open pipeline and flag deals at risk.",
    "Which Harbor Point tickets are breaching SLA?",
    "Summarise overdue invoices and Q4 revenue.",
]


def pct(v, q):
    v = sorted(v)
    k = (len(v) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(v) - 1)
    return round(v[lo] + (v[hi] - v[lo]) * (k - lo), 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8330")
    ap.add_argument("--tasks", type=int, default=40)
    ap.add_argument("--clients", type=int, default=8)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    c = httpx.Client(base_url=a.base, timeout=30)

    def one(i):
        t0 = time.perf_counter()
        r = c.post("/api/tasks", json={"title": f"bench {i}", "request": REQUESTS[i % len(REQUESTS)]})
        r.raise_for_status()
        create_ms = (time.perf_counter() - t0) * 1000
        tid = r.json()["id"]
        while True:
            t = c.get(f"/api/tasks/{tid}").json()
            if t["status"] not in ("queued", "running"):
                return {"status": t["status"], "create_ms": create_ms, "e2e_ms": (time.perf_counter() - t0) * 1000,
                        "active_s": t["active_seconds"], "tool_calls": t["budget"]["tool_calls_used"]}
            time.sleep(0.2)

    t0 = time.perf_counter()
    with ThreadPoolExecutor(a.clients) as ex:
        res = list(ex.map(one, range(a.tasks)))
    wall = time.perf_counter() - t0
    e2e = [r["e2e_ms"] for r in res]
    out = {"tasks": a.tasks, "concurrent_clients": a.clients, "completed": sum(r["status"] == "completed" for r in res),
           "wall_seconds": round(wall, 2), "tasks_per_second": round(a.tasks / wall, 2),
           "create_ms_p50": pct([r["create_ms"] for r in res], 0.5), "create_ms_p95": pct([r["create_ms"] for r in res], 0.95),
           "end_to_end_ms_p50": pct(e2e, 0.5), "end_to_end_ms_p95": pct(e2e, 0.95), "end_to_end_ms_mean": round(statistics.mean(e2e), 1),
           "tool_calls_total": sum(r["tool_calls"] for r in res),
           "note": "Single uvicorn process, 4 worker threads (8 clients, so tasks queue), PostgreSQL on the same machine, "
                   "polling each task every 200 ms (adds up to ~200 ms to end-to-end). Deterministic agents, no LLM. Not a load test."}
    print(json.dumps(out, indent=1))
    if a.out:
        with open(a.out, "w") as f:
            json.dump(out, f, indent=1)


if __name__ == "__main__":
    main()
