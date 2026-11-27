import { useState } from 'react'
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api } from '../api'
import { usePoll } from '../state'
import { ErrorBox, Kpi, PageTitle, Spinner, pct, usd } from '../ui'

export default function DashboardPage() {
  const [minutes, setMinutes] = useState(20)
  const q = usePoll(() => api.dashboard(minutes), 5000, [minutes])
  const d = q.data
  return (
    <div>
      <PageTitle title="Dashboard" subtitle="Computed from stored tasks, tool calls, events, approvals and side effects (evaluation runs excluded). Costs are simulated from a fixed price table." />
      {q.error && <ErrorBox error={q.error} onRetry={q.refresh} />}
      {!d && !q.error && <Spinner />}
      {d && (
        <div className="space-y-5">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Kpi testId="kpi-tasks" label="Tasks" value={d.tasks} hint={`${d.finished} finished`} />
            <Kpi label="Task success" value={pct(d.task_success_rate)} hint="completed / finished" />
            <Kpi label="Tool error rate" value={pct(d.tool_error_rate)} hint={`${d.tool_calls_failed} failed of ${d.tool_calls - d.tool_calls_denied} executed`} />
            <Kpi label="Tool recovery" value={pct(d.tool_recovery_rate)} hint={`${d.tool_recovered} recovered by retry, ${d.tool_failed_final} gave up`} />
            <Kpi label="Approval compliance" value={pct(d.approval_compliance)} hint={`${d.side_effects_with_approval}/${d.side_effects} writes had an approved approval`} testId="kpi-compliance" />
            <Kpi label="Policy denials" value={d.policy_denials} hint={`${d.tool_calls_denied} denied tool calls`} />
            <Kpi label="Crash recoveries" value={d.crash_recoveries} hint={d.crash_recovery_rate === null ? 'none yet' : `${pct(d.crash_recovery_rate)} finished after recovery`} />
            <Kpi label="Simulated cost" value={usd(d.simulated_cost_usd_total)} hint={`mean ${usd(d.simulated_cost_usd_mean)} per task`} />
            <Kpi label="Active time p50 / p95" value={`${d.latency_active_seconds_p50 ?? '—'} / ${d.latency_active_seconds_p95 ?? '—'} s`} hint="excludes time waiting for approval" />
            <Kpi label="Approvals" value={`${d.approvals.pending ?? 0} pending`} hint={`${d.approvals.approved ?? 0} approved · ${d.approvals.rejected ?? 0} rejected`} />
            <Kpi label="Budget exhaustions" value={d.budget_exhaustions} />
            <Kpi label="Duplicate events ignored" value={d.duplicate_events_ignored} />
          </div>
          <div className="grid gap-5 lg:grid-cols-2">
            <section className="card" aria-label="Tool calls by tool">
              <h2 className="mb-2 font-semibold text-slate-900">Tool calls by tool</h2>
              <div className="h-96">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={d.by_tool} layout="vertical" margin={{ left: 10 }}>
                    <CartesianGrid strokeDasharray="3 3" /><XAxis type="number" allowDecimals={false} />
                    <YAxis type="category" dataKey="tool" width={190} interval={0} tick={{ fontSize: 11 }} /><Tooltip /><Legend />
                    <Bar dataKey="succeeded" stackId="a" fill="#4f46e5" /><Bar dataKey="failed" stackId="a" fill="#f59e0b" />
                    <Bar dataKey="denied" stackId="a" fill="#e11d48" /><Bar dataKey="retries" fill="#94a3b8" />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </section>
            <section className="card" aria-label="Agent latency">
              <h2 className="mb-2 font-semibold text-slate-900">Agent step latency (p50, ms)</h2>
              <div className="h-96">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={Object.entries(d.agent_latency_ms_p50).map(([agent, ms]) => ({ agent, ms }))}>
                    <CartesianGrid strokeDasharray="3 3" /><XAxis dataKey="agent" /><YAxis /><Tooltip />
                    <Bar dataKey="ms" fill="#0f766e" />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </section>
          </div>
          <section className="card" aria-label="Capacity estimate">
            <h2 className="font-semibold text-slate-900">{d.capacity_estimate.label}</h2>
            <p className="mt-1 text-sm text-slate-700">
              {d.capacity_estimate.tasks_completed} completed tasks × <label>
                <input aria-label="Assumed minutes per task" type="number" min={1} max={480} className="input inline w-20 py-0.5" value={minutes}
                  onChange={(e) => setMinutes(Math.max(1, Number(e.target.value) || 1))} /></label> assumed analyst minutes per task
              = <strong>{d.capacity_estimate.estimated_minutes} minutes</strong> of analyst time that may be freed.
            </p>
            <p className="mt-1 text-xs text-slate-500">This is an assumption-based capacity estimate, not realised cash savings: it ignores review time, error correction, and whether the freed time is used. Status counts: {Object.entries(d.by_status).map(([k, v]) => `${k} ${v}`).join(' · ') || 'none'}.</p>
          </section>
        </div>
      )}
    </div>
  )
}
