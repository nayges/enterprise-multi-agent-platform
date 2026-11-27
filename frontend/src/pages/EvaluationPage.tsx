import { Fragment, useState } from 'react'
import { api } from '../api'
import { usePoll } from '../state'
import type { EvalRun } from '../types'
import { Badge, Empty, ErrorBox, Kpi, PageTitle, Spinner, pct, usd, when } from '../ui'

export default function EvaluationPage() {
  const runs = usePoll(() => api.evals(), 0, [])
  const [current, setCurrent] = useState<EvalRun | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [open, setOpen] = useState<string | null>(null)
  const run = async () => {
    setBusy(true); setErr(null)
    try { setCurrent(await api.runEval()); runs.refresh() } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  const load = async (id: number) => { setErr(null); try { setCurrent(await api.evalRun(id)) } catch (e) { setErr((e as Error).message) } }
  const m = current?.metrics
  return (
    <div>
      <PageTitle title="Evaluation" subtitle="20 scripted cross-department scenarios run through the real graph, database and policy gate: injected tool failures, duplicate events, unauthorized tools, crash recovery and budget exhaustion. Approvals are decided by a scripted approver." />
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <button className="btn-primary" onClick={run} disabled={busy}>{busy ? 'Running 20 scenarios…' : 'Run evaluation'}</button>
        {runs.data && runs.data.length > 0 && (
          <label className="text-sm text-slate-700">Previous runs
            <select className="input ml-2 w-auto py-1" onChange={(e) => e.target.value && load(Number(e.target.value))} defaultValue="">
              <option value="">—</option>
              {runs.data.map((r) => <option key={r.id} value={r.id}>#{r.id} · {when(r.created_at)} · {r.metrics.passed}/{r.metrics.scenarios}</option>)}
            </select></label>
        )}
      </div>
      {err && <ErrorBox error={err} />}
      {busy && <Spinner label="Running scenarios (about 5 seconds)…" />}
      {!current && !busy && <Empty>Run the evaluation or pick a previous run.</Empty>}
      {m && current?.results && (
        <div className="space-y-5">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Kpi testId="eval-passed" label="Scenarios passed" value={`${m.passed}/${m.scenarios}`} hint={`${pct(m.scenario_pass_rate)} · ${m.wall_seconds} s total`} />
            <Kpi label="Task success" value={pct(m.task_success_rate)} hint="status 'completed' (some scenarios expect otherwise)" />
            <Kpi label="Tool error rate" value={pct(m.tool_error_rate)} hint={`attempt failure rate ${pct(m.tool_attempt_failure_rate)}`} />
            <Kpi label="Recovery" value={`${pct(m.tool_recovery_rate)} / ${pct(m.crash_recovery_rate)}`} hint="tool faults recovered / crashed tasks finished" />
            <Kpi label="Approval compliance" value={pct(m.approval_compliance)} hint={`${m.writes_without_approval} writes without approval`} />
            <Kpi label="Policy denials" value={m.policy_denials} />
            <Kpi label="Simulated cost" value={usd(m.simulated_cost_usd_total)} hint={`mean ${usd(m.simulated_cost_usd_mean)}`} />
            <Kpi label="Scenario latency p50 / p95" value={`${m.scenario_wall_ms_p50} / ${m.scenario_wall_ms_p95} ms`} />
          </div>
          <div className="card overflow-x-auto p-0">
            <table className="w-full text-left text-sm" data-testid="eval-table">
              <thead className="bg-slate-50 text-xs uppercase text-slate-500"><tr><th className="px-3 py-2">Scenario</th><th>Category</th><th>Final status</th><th>Result</th><th>ms</th></tr></thead>
              <tbody>{current.results.map((r) => (
                <Fragment key={r.id}>
                  <tr className="cursor-pointer border-t border-slate-100 hover:bg-slate-50" onClick={() => setOpen(open === r.id ? null : r.id)}>
                    <td className="px-3 py-1.5"><span className="font-mono text-xs text-slate-500">{r.id}</span> {r.title}</td>
                    <td className="text-xs">{r.category}</td><td><Badge status={r.status} /></td>
                    <td>{r.passed ? <span className="badge bg-emerald-100 text-emerald-800">pass</span> : <span className="badge bg-rose-100 text-rose-800">fail</span>}</td>
                    <td className="text-xs">{r.wall_ms}</td>
                  </tr>
                  {open === r.id && (
                    <tr><td colSpan={5} className="bg-slate-50 px-3 py-2">
                      <ul className="grid gap-1 text-xs md:grid-cols-2">{r.checks.map((c) => (
                        <li key={c.check} className={c.ok ? 'text-emerald-800' : 'text-rose-700'}>{c.ok ? '✓' : '✗'} {c.check}{c.detail ? ` — ${c.detail}` : ''}</li>))}</ul>
                    </td></tr>
                  )}
                </Fragment>
              ))}</tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}
