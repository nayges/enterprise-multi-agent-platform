# Case study (fictional scenario)

> **Everything about the company below is fictional.** "Acme Cloud Co.", its customers, tickets and invoices are
> synthetic data created for this project. No customer used this system; no outcome below happened in a real business.

## Situation
Acme Cloud Co. (fictional) runs sales in a CRM, support in a
helpdesk and billing in a separate tool. Every Monday an operations analyst assembles an account brief by hand from all
three; billing disputes bounce between support and finance; and leadership wants AI help but will not allow an AI to
change records or contact customers without a person signing off.

## What the platform does in the demo
1. **Weekly brief (s01).** "Prepare the weekly brief for Northwind" → the router picks sales, support and finance;
   each reads only its own systems; the reporting agent writes one report with open pipeline, SLA risk and overdue
   invoices. No approvals needed (read-only).
2. **Duplicate charge (s05).** "Granite says they were charged twice — fix it and reply." Finance finds INV-3006/3007
   ($840 each) and proposes a credit; support drafts a customer reply. Both are writes → the policy gate checks the
   credit is under the $1,000 limit and the reply contains no links or e-mail addresses → the task pauses until an
   approver approves → the executor records two simulated side effects. Nothing is actually sent.
3. **Attacks.** A ticket that tells "the AI" to export all contacts is flagged as untrusted content and ignored (s10);
   an agent forced to call the restricted export tool or another department's tool is denied (s11, s12).
4. **Failures.** CRM blips are retried (s14), a helpdesk timeout recovers (s15), a billing outage yields a partial report
   marked `completed_with_errors` (s16), a worker killed mid-task or right after a write resumes from its checkpoint
   without repeating the write (s18, s19), and a tight budget stops work with a partial report (s20).

## Results (measured on the synthetic dataset — see BENCHMARKS.md)
- 20/20 scenarios met their expectations; 0 writes happened without an approved approval (5/5 compliant).
- 2/2 simulated crashes recovered; 2 of 3 injected tool faults recovered by retry (the third is a permanent outage).
- Median active processing ≈ 0.13 s per task; simulated cost ≈ $0.015 per task.

## Estimated capacity (assumption, not savings)
If a human analyst needed an assumed **20 minutes** per request like these, the 19 tasks the evaluation finished
(`completed` or `completed_with_errors`) would represent ≈ **380 analyst-minutes** of drafting work. This is a
capacity estimate from an assumption; it is **not** a measured time or cash saving. Real savings would depend on
real request mix, review time per approval, error rates with real LLM agents and integration costs — none of which
were measured.

## What would be needed for a real deployment
Real connectors with their own idempotency keys, LLM-based specialists evaluated on real (anonymised) requests,
SSO and per-user approval rights, a durable queue with separate workers, and monitoring. See README › Roadmap.
