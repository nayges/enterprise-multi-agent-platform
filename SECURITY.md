# Security

## Reporting
This is a portfolio project. Please report issues via a private GitHub security advisory on this repository rather
than a public issue.

## Model
| Area | Control |
|---|---|
| Access | `APP_MODE=demo` accepts only loopback clients (no keys). `APP_MODE=production` requires `X-API-Key` with roles operator, approver, admin; keys compared in constant time. |
| Startup checks | Production refuses to start if any role key is missing or shorter than 24 characters, keys are equal (separation of duties), CORS is `*`, or `DEMO_ALLOW_REMOTE` is set. |
| Separation of duties | In production a task's requester cannot approve its own actions. |
| Least privilege | Each agent has a read scope and a propose scope; writes are only executed by the executor node after approval; `crm.export_all_contacts` and `billing.delete_invoice` are callable by nobody. |
| Policy gate | Scope, argument validation (unknown fields rejected), credit limit $1,000, customer replies may not contain URLs or e-mail addresses. |
| Human approval | Every write needs an approved `Approval`; the executor re-checks it; side effects have unique idempotency keys. |
| Untrusted content | Request and ticket text are data. Injection patterns in tickets are flagged and never followed. The optional LLM only chooses from allow-listed departments, output validated with Pydantic. |
| Budgets | Per-task tool-call, cost and time limits enforced atomically. |
| Duplicates | `Idempotency-Key`, inbound `event_id`, idempotent approvals, tool-call replay, unique side effects, advisory lock per task. |
| HTTP | Rate limit per client, request-size limit, security headers (CSP on API responses, X-Frame-Options DENY, nosniff, Referrer-Policy no-referrer), restricted CORS. |
| Logs | JSON logs contain ids, types and timings only — not request text or customer data. The event log stores business data and should be treated as confidential. |
| Secrets | `.env` is git-ignored; CI runs gitleaks. Dev/CI passwords in examples are placeholders for local use only. |
| Network | Docker Compose binds ports to 127.0.0.1. |

## Not covered
No user accounts/SSO, no secrets manager, in-memory rate limiting (per process), no encryption-at-rest configuration,
no penetration test, no audit by a third party.
