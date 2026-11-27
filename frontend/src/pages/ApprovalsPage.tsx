import { useState } from 'react'
import { api } from '../api'
import { usePoll } from '../state'
import { Empty, ErrorBox, PageTitle, Spinner } from '../ui'
import ApprovalCard from './ApprovalCard'

export default function ApprovalsPage() {
  const [status, setStatus] = useState('pending')
  const q = usePoll(() => api.approvals(status), 3000, [status])
  return (
    <div>
      <PageTitle title="Approvals" subtitle="Every write to CRM, helpdesk or billing — and every outbound message — waits here for a human decision. Decided approvals resume the paused graph." />
      <div className="mb-4 flex gap-2" role="group" aria-label="Filter approvals">
        {['pending', 'approved', 'rejected', 'all'].map((s) => (
          <button key={s} className={s === status ? 'btn-primary py-1.5' : 'btn-secondary'} onClick={() => setStatus(s)}>{s}</button>
        ))}
      </div>
      {q.error && <ErrorBox error={q.error} onRetry={q.refresh} />}
      {!q.data && !q.error && <Spinner />}
      {q.data && q.data.length === 0 && <Empty>No {status === 'all' ? '' : status} approvals.</Empty>}
      <div className="grid gap-3 md:grid-cols-2">{q.data?.map((a) => <ApprovalCard key={a.id} a={a} onDone={q.refresh} showTask />)}</div>
    </div>
  )
}
