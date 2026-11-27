import { useApp } from '../state'
import { PageTitle } from '../ui'

export default function AboutPage() {
  const { config } = useApp()
  return (
    <div className="max-w-3xl space-y-4 text-sm leading-6 text-slate-700">
      <PageTitle title="How it works" />
      <p><strong>Flow:</strong> request → router → specialist agents (sales, support, finance — one at a time) → policy gate → approval gate
        (graph pauses) → executor → reporting agent → consolidated report. Built on LangGraph; state is checkpointed in PostgreSQL after every node,
        so a crashed worker resumes from the last checkpoint and tool calls already made are replayed from the tool-call log instead of being run again.</p>
      <p><strong>What is real:</strong> the LangGraph orchestration, PostgreSQL checkpoints, scoped tool execution with validation, retries,
        timeouts and budgets, the approval workflow, the event log, idempotency, crash recovery, and every number on the dashboard (computed from stored records).</p>
      <p><strong>What is simulated:</strong> the agents are deterministic rule-based specialists (no LLM is called in demo mode); the CRM, helpdesk and billing
        systems are a synthetic JSON dataset for a fictional company; write actions only insert rows into a local <code>side_effects</code> table — no email,
        message or external system is touched; costs come from a fixed price table.</p>
      {config && <p className="text-xs text-slate-500">Mode: {config.mode} · router: {config.router} · signed in as {config.principal} ({config.roles.join(', ')}).</p>}
    </div>
  )
}
