import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../api'
import { usePoll } from '../state'
import type { Section, TaskDetail } from '../types'
import { Args, Badge, Bar, Empty, ErrorBox, Spinner, usd, when } from '../ui'
import ApprovalCard from './ApprovalCard'

const LIVE = ['queued', 'running', 'waiting_approval']

function ReportSection({ s }: { s: Section }) {
  return (
    <div className="rounded-lg border border-slate-200 p-3" data-testid={`section-${s.agent}`}>
      <div className="flex items-center gap-2"><h4 className="font-medium capitalize text-slate-900">{s.agent}</h4><Badge status={s.status} /></div>
      <p className="mt-1 text-sm text-slate-700">{s.headline}</p>
      {s.notes.length > 0 && <ul className="mt-1 list-disc pl-5 text-sm text-slate-600">{s.notes.map((n) => <li key={n}>{n}</li>)}</ul>}
      {s.flags.length > 0 && <ul className="mt-1 space-y-1 text-sm">{s.flags.map((f) => <li key={f} className="rounded bg-rose-50 px-2 py-1 text-rose-800">⚠ {f}</li>)}</ul>}
    </div>
  )
}

export default function TaskPage() {
  const { id = '' } = useParams()
  const [poll, setPoll] = useState(1000)
  const q = usePoll(async () => {
    const t = await api.task(id)
    setPoll(LIVE.includes(t.status) ? 1000 : 0)
    return t
  }, poll, [id])
  const ev = usePoll(() => api.events({ task_id: id, limit: 500 }), poll, [id])
  const [recErr, setRecErr] = useState<string | null>(null)
  const t: TaskDetail | null = q.data
  if (q.error && !t) return <ErrorBox error={q.error} onRetry={q.refresh} />
  if (!t) return <Spinner />
  const crashed = t.status === 'running' && (ev.data ?? []).some((e) => e.type === 'worker.crashed') &&
    !(ev.data ?? []).slice(-1).some((e) => e.type === 'task.recovering')
  const recover = async () => {
    setRecErr(null)
    try { await api.recover(t.id); setPoll(1000); q.refresh() } catch (e) { setRecErr((e as Error).message) }
  }
  const refreshAll = () => { setPoll(1000); q.refresh(); ev.refresh() }
  return (
    <div className="space-y-5">
      <div>
        <Link to="/" className="text-sm text-indigo-700 hover:underline">← Tasks</Link>
        <div className="mt-2 flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-semibold text-slate-900">{t.title}</h1>
          <Badge status={t.status} testId="task-status" />
          {t.recoveries > 0 && <span className="badge bg-sky-50 text-sky-800">recovered ×{t.recoveries}</span>}
        </div>
        <p className="mt-1 text-sm text-slate-600">“{t.request}” · {t.id} · requested by {t.requested_by} · {when(t.created_at)}</p>
        {Object.keys(t.options || {}).length > 0 && JSON.stringify(t.options) !== '{"faults":[]}' &&
          <div className="mt-1 text-xs text-amber-800">Fault injection: <code>{JSON.stringify(t.options)}</code></div>}
        {t.error && <div className="mt-2"><ErrorBox error={t.error} /></div>}
        {crashed && (
          <div role="alert" className="mt-3 flex flex-wrap items-center gap-3 rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800">
            The worker running this task died (simulated). Its state is safe in the last checkpoint.
            <button className="btn-primary py-1.5" onClick={recover}>Recover from checkpoint</button>
            {recErr && <span>{recErr}</span>}
          </div>
        )}
      </div>

      <div className="grid gap-5 lg:grid-cols-3">
        <section className="card lg:col-span-2" aria-label="Graph progress">
          <h2 className="mb-3 font-semibold text-slate-900">Graph progress (PostgreSQL checkpoints)</h2>
          {t.checkpoints.length === 0 ? <Empty>No checkpoint yet.</Empty> : (
            <ol className="flex flex-wrap items-center gap-2 text-sm" data-testid="checkpoints">
              {t.checkpoints.map((c, i) => (
                <li key={c.id} className="flex items-center gap-2">
                  {i > 0 && <span aria-hidden className="text-slate-400">→</span>}
                  <span className="rounded-md border border-indigo-200 bg-indigo-50 px-2 py-1" title={`checkpoint ${c.checkpoint_id}`}>
                    <span className="font-medium text-indigo-900">{c.node}</span>
                    <span className="ml-1 text-xs text-indigo-700">step {c.step}</span>
                  </span>
                </li>
              ))}
              {t.status === 'waiting_approval' && <li className="flex items-center gap-2"><span className="text-slate-400">→</span>
                <span className="rounded-md border border-violet-300 bg-violet-50 px-2 py-1 font-medium text-violet-900">approval_gate (paused)</span></li>}
            </ol>
          )}
          {t.plan && <p className="mt-3 text-xs text-slate-600">Plan ({t.plan.router}): {t.plan.departments.join(', ') || 'out of scope'}
            {t.plan.account_ids.length > 0 && <> · accounts {t.plan.account_ids.join(', ')}</>}</p>}
        </section>
        <section className="card space-y-3" aria-label="Budget">
          <h2 className="font-semibold text-slate-900">Budget</h2>
          <Bar label="Tool calls" used={t.budget.tool_calls_used} max={t.budget.max_tool_calls} />
          <Bar label="Simulated cost" used={Number(t.budget.cost_usd_used.toFixed(4))} max={t.budget.max_cost_usd} unit="$" />
          <Bar label="Active seconds" used={Number(t.active_seconds.toFixed(2))} max={t.budget.max_seconds} />
          {t.budget.exhausted_reason && <p className="text-sm text-orange-800">Exhausted: {t.budget.exhausted_reason}</p>}
        </section>
      </div>

      {t.approvals.length > 0 && (
        <section className="card" aria-label="Approvals">
          <h2 className="mb-3 font-semibold text-slate-900">Human approvals</h2>
          <div className="grid gap-3 md:grid-cols-2">{t.approvals.map((a) => <ApprovalCard key={a.id} a={a} onDone={refreshAll} />)}</div>
        </section>
      )}

      <section className="card" aria-label="Report">
        <h2 className="mb-3 font-semibold text-slate-900">Consolidated report</h2>
        {!t.report ? <Empty>{t.status === 'waiting_approval' ? 'The report is written after the approvals are decided.' : 'Not finished yet.'}</Empty> : (
          <div className="space-y-3" data-testid="report">
            {t.report.plan.out_of_scope && <p className="text-sm text-slate-700">Request is outside the sales/support/finance scope; no tools were run.</p>}
            {t.report.halted && <p className="rounded bg-orange-50 p-2 text-sm text-orange-900">Stopped early: {t.report.halted}. Results are partial.</p>}
            <div className="grid gap-3 md:grid-cols-3">{t.report.sections.map((s) => <ReportSection key={s.agent} s={s} />)}</div>
            {t.report.kpis && <p className="text-sm text-slate-700" data-testid="kpis">KPI snapshot: weighted pipeline ${Number(t.report.kpis.weighted_pipeline_usd).toLocaleString()} ·
              {' '}{t.report.kpis.open_tickets} open tickets ({t.report.kpis.sla_breaches} breaching SLA) · overdue AR ${Number(t.report.kpis.overdue_ar_usd).toLocaleString()}</p>}
            {t.report.actions.length > 0 && (
              <table className="w-full text-left text-sm">
                <thead className="text-xs uppercase text-slate-500"><tr><th className="py-1">Action</th><th>Decision</th><th>Executed</th></tr></thead>
                <tbody>{t.report.actions.map((a) => (
                  <tr key={a.key} className="border-t border-slate-100">
                    <td className="py-1.5 pr-2">{a.summary}<div className="font-mono text-xs text-slate-500">{a.tool}</div></td>
                    <td><Badge status={a.decision} />{a.decision === 'denied' && <div className="text-xs text-rose-700">{a.decision_reason}</div>}</td>
                    <td className="text-xs">{a.executed ? 'yes (simulated)' : a.execution_note || 'no'}</td>
                  </tr>))}</tbody>
              </table>
            )}
          </div>
        )}
      </section>

      <div className="grid gap-5 lg:grid-cols-2">
        <section className="card" aria-label="Agent runs">
          <h2 className="mb-3 font-semibold text-slate-900">Agent runs</h2>
          <table className="w-full text-left text-sm">
            <thead className="text-xs uppercase text-slate-500"><tr><th className="py-1">Agent</th><th>Attempt</th><th>Status</th><th>ms</th><th>Cost (sim.)</th></tr></thead>
            <tbody>{t.agent_runs.map((r) => (
              <tr key={r.id} className="border-t border-slate-100"><td className="py-1.5 capitalize">{r.agent}</td><td>{r.attempt}</td><td><Badge status={r.status} /></td>
                <td>{r.latency_ms ?? '—'}</td><td>{usd(r.simulated_cost_usd)}</td></tr>))}</tbody>
          </table>
        </section>
        <section className="card" aria-label="Tool calls">
          <h2 className="mb-3 font-semibold text-slate-900">Tool calls</h2>
          {t.tool_calls.length === 0 ? <Empty>No tool calls.</Empty> : (
            <table className="w-full text-left text-sm" data-testid="tool-calls">
              <thead className="text-xs uppercase text-slate-500"><tr><th className="py-1">Tool</th><th>Agent</th><th>Status</th><th>Attempts</th><th>Reused</th></tr></thead>
              <tbody>{t.tool_calls.map((c) => (
                <tr key={c.id} className="border-t border-slate-100 align-top">
                  <td className="py-1.5 pr-2 font-mono text-xs">{c.tool}{c.is_write && <span className="ml-1 badge bg-violet-50 text-violet-800">write</span>}
                    {c.error && <div className="font-sans text-rose-700">{c.error}</div>}</td>
                  <td className="capitalize">{c.agent}</td><td><Badge status={c.status} /></td><td>{c.attempts}</td><td>{c.reuse_count || ''}</td>
                </tr>))}</tbody>
            </table>
          )}
        </section>
      </div>

      {t.side_effects.length > 0 && (
        <section className="card" aria-label="Side effects">
          <h2 className="mb-1 font-semibold text-slate-900">Side effects (simulated systems — nothing was sent)</h2>
          <ul className="space-y-2 text-sm">{t.side_effects.map((s) => (
            <li key={s.id}><span className="font-mono">{s.tool}</span> → {s.system} · approval {s.approval_id}<Args value={s.payload} /></li>))}</ul>
        </section>
      )}

      <section className="card" aria-label="Task events">
        <h2 className="mb-3 font-semibold text-slate-900">Event log ({ev.data?.length ?? 0})</h2>
        {ev.error && <ErrorBox error={ev.error} />}
        <ol className="max-h-96 space-y-1 overflow-y-auto font-mono text-xs" data-testid="task-events">
          {(ev.data ?? []).map((e) => (
            <li key={e.id} className={e.level === 'error' ? 'text-rose-700' : e.level === 'warn' ? 'text-amber-800' : 'text-slate-700'}>
              <span className="text-slate-400">#{e.id} {new Date(e.created_at).toLocaleTimeString('en-CA')}</span> <strong>{e.type}</strong>{e.agent ? ` [${e.agent}]` : ''} {e.message}
            </li>))}
        </ol>
      </section>
    </div>
  )
}
