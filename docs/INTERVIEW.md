# Interview notes: design decisions and trade-offs

*Context: this project was built with an AI coding assistant under the owner's direction. These notes explain the
design so it can be discussed and defended; they do not claim the code was written by hand.*

**Why LangGraph?** Explicit graph + typed state + a built-in checkpointer + `interrupt()` for human-in-the-loop. The
alternative (a hand-written state machine over a jobs table) is simpler but would re-implement checkpoint/resume.

**Why deterministic agents in the demo?** Reproducible tests and evaluation without paid keys. The interesting part
— scopes, policy, approvals, budgets, recovery — is independent of whether a proposal came from rules or a model.
Trade-off: it says nothing about LLM quality; an LLM router exists but only with mocked tests.

**Where do side effects happen?** Only in the executor node, after approval, keyed by the approval. Agents can only
*propose* writes. This is the main safety property and it is checked by tests and by the `approval_compliance`
metric.

**Checkpoint granularity vs. idempotency.** LangGraph checkpoints after each node, so a crash re-runs the interrupted
node. To make that safe, every tool call is keyed by `hash(task, agent, tool, args)`: a successful call is replayed
from the log, and side effects have a unique key. Trade-off: correct only for systems we control; a real API needs its
own idempotency keys.

**Concurrency.** A Postgres advisory lock per task means two workers (or a recovery during a live run) cannot execute
the same task. Budgets are charged under a row lock. Trade-off: worker threads inside the API process — fine for a
demo, not for scale.

**Bounded retries.** 3 attempts with backoff for transient/timeout errors, no retry for permanent ones; the failure
degrades the agent's section and the task ends `completed_with_errors` with a partial report rather than failing
everything.

**Budgets.** Tool calls, simulated cost and active seconds; exhaustion stops further work and still produces a report.
Real token costs would replace the fixed price table.

**Prompt injection.** Retrieved text is data. Even if an agent were fooled, it cannot call the export tool (not in any
scope) and cannot write without approval — defence in depth instead of trusting a detector.

**Metrics honesty.** The 20 scenarios and the rules were written together; 20/20 validates mechanisms, not
generalisation. Task success is 90% because two scenarios *expect* a non-`completed` end state; the tool-recovery
rate is 66.7% because one injected fault is a permanent outage.

**What I would do next.** Real connectors, LLM specialists evaluated on held-out requests, a durable queue with
separate workers, SSO with per-user approval rights, OpenTelemetry.
