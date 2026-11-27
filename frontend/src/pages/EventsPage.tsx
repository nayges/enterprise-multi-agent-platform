import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api'
import { usePoll } from '../state'
import { Badge, Empty, ErrorBox, PageTitle, Spinner } from '../ui'

const TYPES = ['', 'task.', 'agent.', 'tool.', 'policy.', 'approval.', 'budget.', 'checkpoint.', 'fault.', 'worker.', 'inbound.']

export default function EventsPage() {
  const [prefix, setPrefix] = useState('')
  const [level, setLevel] = useState('')
  const q = usePoll(() => api.events({ newest_first: true, limit: 300, type_prefix: prefix || undefined, level: level || undefined }), 2000, [prefix, level])
  return (
    <div>
      <PageTitle title="Event log" subtitle="Append-only record of everything the platform did: plans, tool calls, retries, denials, approvals, checkpoints, crashes and recoveries. Newest first; refreshes every 2 s." />
      <div className="mb-4 flex flex-wrap gap-3">
        <label className="text-sm text-slate-700">Type <select className="input ml-1 w-auto py-1" value={prefix} onChange={(e) => setPrefix(e.target.value)}>
          {TYPES.map((t) => <option key={t} value={t}>{t ? `${t}*` : 'all'}</option>)}</select></label>
        <label className="text-sm text-slate-700">Level <select className="input ml-1 w-auto py-1" value={level} onChange={(e) => setLevel(e.target.value)}>
          {['', 'info', 'warn', 'error'].map((t) => <option key={t} value={t}>{t || 'all'}</option>)}</select></label>
      </div>
      {q.error && <ErrorBox error={q.error} onRetry={q.refresh} />}
      {!q.data && !q.error && <Spinner />}
      {q.data && q.data.length === 0 && <Empty>No events match.</Empty>}
      {q.data && q.data.length > 0 && (
        <div className="card overflow-x-auto p-0">
          <table className="w-full text-left text-sm" data-testid="events-table">
            <thead className="bg-slate-50 text-xs uppercase text-slate-500"><tr><th className="px-3 py-2">#</th><th>Time</th><th>Level</th><th>Type</th><th>Agent</th><th>Message</th><th>Task</th></tr></thead>
            <tbody>{q.data.map((e) => (
              <tr key={e.id} className="border-t border-slate-100 align-top">
                <td className="px-3 py-1.5 text-xs text-slate-400">{e.id}</td>
                <td className="whitespace-nowrap text-xs text-slate-500">{new Date(e.created_at).toLocaleTimeString('en-CA')}</td>
                <td><Badge status={e.level} /></td>
                <td className="font-mono text-xs">{e.type}</td><td className="text-xs capitalize">{e.agent ?? ''}</td>
                <td className="pr-2">{e.message}</td>
                <td className="text-xs">{e.task_id && <Link className="text-indigo-700 hover:underline" to={`/tasks/${e.task_id}`}>{e.task_title ?? e.task_id}</Link>}</td>
              </tr>))}</tbody>
          </table>
        </div>
      )}
    </div>
  )
}
