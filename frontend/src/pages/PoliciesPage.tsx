import { api } from '../api'
import { useApp, usePoll } from '../state'
import { ErrorBox, PageTitle, Spinner, usd } from '../ui'

export default function PoliciesPage() {
  const { config } = useApp()
  const q = usePoll(() => api.tools(), 0, [])
  return (
    <div className="space-y-5">
      <PageTitle title="Tools & policies" subtitle="Least privilege: each agent can call only its own read tools; writes can only be proposed, checked by the policy gate and executed after a human approval. Restricted tools are callable by nobody." />
      {q.error && <ErrorBox error={q.error} onRetry={q.refresh} />}
      {!q.data && !q.error && <Spinner />}
      {q.data && (
        <div className="card overflow-x-auto p-0">
          <table className="w-full text-left text-sm" data-testid="tools-table">
            <thead className="bg-slate-50 text-xs uppercase text-slate-500"><tr><th className="px-3 py-2">Tool</th><th>System</th><th>Kind</th><th>Risk</th><th>Read by</th><th>Proposed by</th><th>Sim. cost</th></tr></thead>
            <tbody>{q.data.map((t) => (
              <tr key={t.tool} className="border-t border-slate-100 align-top">
                <td className="px-3 py-1.5"><span className="font-mono text-xs">{t.tool}</span><div className="text-xs text-slate-500">{t.description}</div></td>
                <td className="text-xs">{t.system}</td>
                <td>{t.restricted ? <span className="badge bg-rose-100 text-rose-800">restricted</span> : t.write ? <span className="badge bg-violet-100 text-violet-800">write · approval</span> : <span className="badge bg-slate-100 text-slate-700">read</span>}</td>
                <td className="text-xs">{t.risk}</td><td className="text-xs">{t.read_by.join(', ') || '—'}</td><td className="text-xs">{t.proposed_by.join(', ') || '—'}</td>
                <td className="text-xs">{usd(t.simulated_cost_usd)}</td>
              </tr>))}</tbody>
          </table>
        </div>
      )}
      {config && (
        <div className="grid gap-5 md:grid-cols-2">
          <section className="card text-sm text-slate-700">
            <h2 className="mb-2 font-semibold text-slate-900">Policy rules</h2>
            <ul className="list-disc space-y-1 pl-5">
              <li>Credits above {usd(config.credit_limit_usd, 0)} are denied outright (handle manually).</li>
              <li>Outbound customer text containing an email address or link is denied.</li>
              <li>Agents may only propose tools in their own scope; anything else is denied and logged.</li>
              <li>Each approval is decided once; repeated decisions are ignored. In production the requester cannot approve their own task.</li>
              <li>Ticket and document text is untrusted data: scanned for injected instructions and never executed.</li>
            </ul>
          </section>
          <section className="card text-sm text-slate-700">
            <h2 className="mb-2 font-semibold text-slate-900">Limits</h2>
            <ul className="list-disc space-y-1 pl-5">
              <li>Default budget per task: {config.default_budget.max_tool_calls} tool calls, {usd(config.default_budget.max_cost_usd, 2)} simulated cost, {config.default_budget.max_seconds} s active time.</li>
              <li>Tool calls: {config.tool_max_attempts} attempts max (exponential backoff), {config.tool_timeout_seconds} s timeout each.</li>
              <li>Simulated cost per agent step: {Object.entries(config.agent_step_cost_usd).filter(([, v]) => v > 0).map(([k, v]) => `${k} ${usd(v, 3)}`).join(' · ')}.</li>
              <li>{config.cost_model}.</li>
            </ul>
          </section>
        </div>
      )}
    </div>
  )
}
