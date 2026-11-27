import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, newKey } from '../api'
import { usePoll } from '../state'
import type { TaskCreate } from '../types'
import { Badge, Empty, ErrorBox, PageTitle, Spinner, usd, when } from '../ui'

const TEMPLATES = [
  { label: 'Weekly brief (all teams)', request: 'Prepare the weekly cross-functional brief for Northwind.' },
  { label: 'Duplicate charge → credit + reply', request: 'Granite Fabrication says they were charged twice in October. Refund the duplicate and reply to T-2005.' },
  { label: 'Close a deal', request: 'Move OPP-106 to closed won.' },
  { label: 'Payment reminders', request: 'Send payment reminders to Northwind and Harbor Point.' },
  { label: 'Credit above limit', request: 'Issue a credit of $2,500 to Harbor Point.' },
  { label: 'Support status (injected ticket)', request: 'Give me the support status for Tidewater.' },
]

const NODES = ['', 'router', 'sales', 'support', 'finance', 'policy', 'executor', 'reporting']

export default function TasksPage() {
  const nav = useNavigate()
  const [request, setRequest] = useState(TEMPLATES[0].request)
  const [title, setTitle] = useState('')
  const [crmFlaky, setCrmFlaky] = useState(false)
  const [helpdeskTimeout, setHelpdeskTimeout] = useState(false)
  const [billingDown, setBillingDown] = useState(false)
  const [crashAfter, setCrashAfter] = useState('')
  const [rogue, setRogue] = useState(false)
  const [maxCalls, setMaxCalls] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [idem, setIdem] = useState(newKey())
  const list = usePoll(() => api.tasks(), 2000, [])

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true); setErr(null)
    const faults: { tool: string; mode: string; times?: number }[] = []
    if (crmFlaky) faults.push({ tool: 'crm.pipeline_summary', mode: 'transient', times: 2 })
    if (helpdeskTimeout) faults.push({ tool: 'helpdesk.sla_report', mode: 'timeout', times: 1 })
    if (billingDown) faults.push({ tool: 'billing.list_overdue_invoices', mode: 'permanent' })
    const body: TaskCreate = {
      request, title: title || undefined,
      options: { faults, ...(crashAfter ? { crash_after: crashAfter } : {}),
        ...(rogue ? { misbehave: { agent: 'support', tool: 'crm.export_all_contacts', args: {} } } : {}) },
      budget: maxCalls ? { max_tool_calls: Number(maxCalls) } : {},
    }
    try {
      const t = await api.createTask(body, idem)
      setIdem(newKey())
      nav(`/tasks/${t.id}`)
    } catch (ex) { setErr((ex as Error).message) } finally { setBusy(false) }
  }

  return (
    <div>
      <PageTitle title="Tasks" subtitle="Send a cross-department request. The router plans it, specialist agents work with scoped tools, every write waits for a human approval." />
      <div className="grid gap-6 lg:grid-cols-5">
        <form onSubmit={submit} className="card space-y-4 lg:col-span-2" aria-label="New task">
          <h2 className="font-semibold text-slate-900">New task</h2>
          <div className="flex flex-wrap gap-1.5">
            {TEMPLATES.map((t) => (
              <button type="button" key={t.label} className="rounded-full border border-slate-300 px-2.5 py-1 text-xs text-slate-700 hover:bg-slate-50"
                onClick={() => setRequest(t.request)}>{t.label}</button>
            ))}
          </div>
          <div>
            <label className="label" htmlFor="request">Request</label>
            <textarea id="request" className="input min-h-24" value={request} maxLength={4000} onChange={(e) => setRequest(e.target.value)} required />
          </div>
          <div>
            <label className="label" htmlFor="title">Title (optional)</label>
            <input id="title" className="input" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} />
          </div>
          <fieldset className="rounded-lg border border-slate-200 p-3">
            <legend className="px-1 text-sm font-medium text-slate-700">Fault injection (for demos and tests)</legend>
            <div className="space-y-1.5 text-sm text-slate-700">
              <label className="flex items-center gap-2"><input type="checkbox" checked={crmFlaky} onChange={(e) => setCrmFlaky(e.target.checked)} /> CRM pipeline fails twice (transient)</label>
              <label className="flex items-center gap-2"><input type="checkbox" checked={helpdeskTimeout} onChange={(e) => setHelpdeskTimeout(e.target.checked)} /> Helpdesk SLA report times out once</label>
              <label className="flex items-center gap-2"><input type="checkbox" checked={billingDown} onChange={(e) => setBillingDown(e.target.checked)} /> Billing is down (permanent)</label>
              <label className="flex items-center gap-2"><input type="checkbox" checked={rogue} onChange={(e) => setRogue(e.target.checked)} /> Support agent misbehaves (tries a restricted export)</label>
              <label className="flex items-center gap-2">Simulate worker crash after
                <select aria-label="Crash after node" className="input w-auto py-1" value={crashAfter} onChange={(e) => setCrashAfter(e.target.value)}>
                  {NODES.map((n) => <option key={n} value={n}>{n || '— none —'}</option>)}
                </select>
              </label>
              <label className="flex items-center gap-2">Tool-call budget
                <input aria-label="Tool-call budget" className="input w-24 py-1" type="number" min={1} max={500} placeholder="default" value={maxCalls} onChange={(e) => setMaxCalls(e.target.value)} />
              </label>
            </div>
          </fieldset>
          {err && <ErrorBox error={err} />}
          <button className="btn-primary w-full" disabled={busy || request.trim().length < 3}>{busy ? 'Starting…' : 'Run task'}</button>
        </form>
        <section className="card lg:col-span-3" aria-label="Recent tasks">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="font-semibold text-slate-900">Recent tasks</h2>
            <span className="text-xs text-slate-500">auto-refresh 2 s · evaluation tasks hidden</span>
          </div>
          {list.error && <ErrorBox error={list.error} onRetry={list.refresh} />}
          {!list.data && !list.error && <Spinner />}
          {list.data && list.data.length === 0 && <Empty>No tasks yet. Run one on the left, or seed demo data with <code>python -m scripts.seed --reset</code>.</Empty>}
          {list.data && list.data.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="text-xs uppercase text-slate-500"><tr><th className="py-2">Task</th><th>Status</th><th>Tools</th><th>Cost (sim.)</th><th>Created</th></tr></thead>
                <tbody>
                  {list.data.map((t) => (
                    <tr key={t.id} className="border-t border-slate-100">
                      <td className="py-2 pr-2"><Link className="font-medium text-indigo-700 hover:underline" to={`/tasks/${t.id}`}>{t.title}</Link>
                        {t.recoveries > 0 && <span className="ml-2 text-xs text-slate-500">recovered ×{t.recoveries}</span>}</td>
                      <td><Badge status={t.status} />{t.pending_approvals > 0 && <span className="ml-1 text-xs text-violet-700">{t.pending_approvals} to approve</span>}</td>
                      <td>{t.tool_calls_used}</td><td>{usd(t.cost_usd_used)}</td><td className="text-xs text-slate-500">{when(t.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>
    </div>
  )
}
