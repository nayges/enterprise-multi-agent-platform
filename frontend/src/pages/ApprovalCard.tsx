import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api'
import type { Approval } from '../types'
import { Args, Badge, ErrorBox } from '../ui'

export default function ApprovalCard({ a, onDone, showTask }: { a: Approval; onDone: () => void; showTask?: boolean }) {
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const decide = async (decision: 'approve' | 'reject') => {
    setBusy(true); setErr(null)
    try { await api.decide(a.task_id, [{ approval_id: a.id, decision, note: note || undefined }]); onDone() }
    catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  return (
    <div className="rounded-lg border border-slate-200 p-3" data-testid={`approval-${a.tool}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-sm font-medium text-slate-900">{a.tool}</span>
        <Badge status={a.status} />
        <span className={`badge ${a.risk === 'high' ? 'bg-rose-50 text-rose-700' : 'bg-amber-50 text-amber-800'}`}>risk: {a.risk}</span>
        <span className="text-xs text-slate-500">proposed by {a.agent}</span>
      </div>
      {showTask && a.task_title && <div className="mt-1 text-xs text-slate-600">Task: <Link className="text-indigo-700 hover:underline" to={`/tasks/${a.task_id}`}>{a.task_title}</Link></div>}
      <p className="mt-1 text-sm text-slate-700">{a.reason}</p>
      <div className="mt-1"><Args value={a.args} /></div>
      {a.status === 'pending' ? (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <input aria-label="Decision note" className="input max-w-xs py-1" placeholder="Note (optional)" value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />
          <button className="btn-primary py-1.5" disabled={busy} onClick={() => decide('approve')}>Approve</button>
          <button className="btn-secondary" disabled={busy} onClick={() => decide('reject')}>Reject</button>
        </div>
      ) : (
        <p className="mt-1 text-xs text-slate-500">{a.status} by {a.decided_by}{a.decision_note ? ` — “${a.decision_note}”` : ''}</p>
      )}
      {err && <div className="mt-2"><ErrorBox error={err} /></div>}
    </div>
  )
}
