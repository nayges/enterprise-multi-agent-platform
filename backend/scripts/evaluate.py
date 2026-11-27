"""Run the scenario suite from the command line.

    python -m scripts.evaluate [--only s01,s05] [--out ../docs/eval-latest.json] [--no-persist]
"""
import argparse
import json
import sys

from app.config import get_settings
from app.migrate import upgrade


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--no-persist", action="store_true")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    upgrade(get_settings().database_url)
    from app.evaluation import run_suite
    from app.orchestrator import runner

    res = run_suite(only=a.only.split(",") if a.only else None, persist=not a.no_persist)
    runner.shutdown()
    m = res["metrics"]
    for r in res["results"]:
        mark = "PASS" if r["passed"] else "FAIL"
        print(f"{mark} {r['id']} {r['category']:<16} {r['status']:<22} {r['wall_ms']:>8.1f} ms  {r['title']}")
        if not r["passed"] or a.verbose:
            for c in r["checks"]:
                if not c["ok"] or a.verbose:
                    print(f"      {'ok ' if c['ok'] else 'BAD'} {c['check']}: {c['detail']}")
    keys = ["scenarios", "passed", "scenario_pass_rate", "task_success_rate", "tool_calls", "tool_attempts",
            "tool_error_rate", "tool_attempt_failure_rate", "tool_recovery_rate", "crash_recovery_rate", "policy_denials",
            "approval_compliance", "writes_without_approval", "side_effects", "simulated_cost_usd_total",
            "simulated_cost_usd_mean", "latency_active_seconds_p50", "latency_active_seconds_p95",
            "scenario_wall_ms_p50", "scenario_wall_ms_p95", "wall_seconds"]
    print(json.dumps({k: m.get(k) for k in keys}, indent=1, default=str))
    if a.out:
        with open(a.out, "w") as f:
            json.dump(res, f, indent=1, default=str)
    return 0 if m["passed"] == m["scenarios"] else 1


if __name__ == "__main__":
    sys.exit(main())
