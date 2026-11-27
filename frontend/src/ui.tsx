import type { ReactNode } from 'react'

export function Spinner({ label = 'Loading…' }: { label?: string }) {
  return (
    <div role="status" className="flex items-center gap-2 text-sm text-slate-500">
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-slate-300 border-t-indigo-700" aria-hidden />
      {label}
    </div>
  )
}

export function ErrorBox({ error, onRetry }: { error: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800">
      <strong>Error:</strong> {error}
      {onRetry && <button className="ml-3 underline" onClick={onRetry}>Retry</button>}
    </div>
  )
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="rounded-lg border border-dashed border-slate-300 p-6 text-center text-sm text-slate-500">{children}</div>
}

export function Kpi({ label, value, hint, testId }: { label: string; value: ReactNode; hint?: string; testId?: string }) {
  return (
    <div className="card" data-testid={testId}>
      <div className="text-xs font-medium uppercase tracking-wide text-slate-500">{label}</div>
      <div className="mt-1 text-2xl font-semibold text-slate-900">{value}</div>
      {hint && <div className="mt-1 text-xs text-slate-500">{hint}</div>}
    </div>
  )
}

export function PageTitle({ title, subtitle }: { title: string; subtitle?: string }) {
  return (
    <div className="mb-5">
      <h1 className="text-2xl font-semibold text-slate-900">{title}</h1>
      {subtitle && <p className="mt-1 text-sm text-slate-600">{subtitle}</p>}
    </div>
  )
}

// eslint-disable-next-line react-refresh/only-export-components
export const fmt = (v: unknown, suffix = '') => (v === null || v === undefined ? '—' : `${v}${suffix}`)

const STATUS_STYLE: Record<string, string> = {
  completed: 'bg-emerald-100 text-emerald-800', completed_with_errors: 'bg-amber-100 text-amber-900',
  waiting_approval: 'bg-violet-100 text-violet-800', running: 'bg-sky-100 text-sky-800', queued: 'bg-slate-100 text-slate-700',
  failed: 'bg-rose-100 text-rose-800', budget_exhausted: 'bg-orange-100 text-orange-900', cancelled: 'bg-slate-200 text-slate-700',
  succeeded: 'bg-emerald-100 text-emerald-800', degraded: 'bg-amber-100 text-amber-900', skipped: 'bg-slate-200 text-slate-700',
  interrupted: 'bg-rose-100 text-rose-800', denied: 'bg-rose-100 text-rose-800', timeout: 'bg-amber-100 text-amber-900',
  pending: 'bg-violet-100 text-violet-800', approved: 'bg-emerald-100 text-emerald-800', rejected: 'bg-slate-200 text-slate-700',
  ok: 'bg-emerald-100 text-emerald-800', info: 'bg-slate-100 text-slate-700', warn: 'bg-amber-100 text-amber-900',
  error: 'bg-rose-100 text-rose-800',
}

export function Badge({ status, testId }: { status: string; testId?: string }) {
  return <span data-testid={testId} className={`badge ${STATUS_STYLE[status] ?? 'bg-slate-100 text-slate-700'}`}>{status.replace(/_/g, ' ')}</span>
}

export function Bar({ label, used, max, unit = '' }: { label: string; used: number; max: number; unit?: string }) {
  const pctv = Math.min(100, max ? (used / max) * 100 : 0)
  const color = pctv >= 100 ? 'bg-rose-500' : pctv > 75 ? 'bg-amber-500' : 'bg-indigo-600'
  return (
    <div>
      <div className="flex justify-between text-xs text-slate-600"><span>{label}</span><span>{unit}{used}{' / '}{unit}{max}</span></div>
      <div className="mt-1 h-2 rounded bg-slate-200" role="progressbar" aria-label={label} aria-valuenow={Math.round(pctv)} aria-valuemin={0} aria-valuemax={100}>
        <div className={`h-2 rounded ${color}`} style={{ width: `${pctv}%` }} />
      </div>
    </div>
  )
}

// eslint-disable-next-line react-refresh/only-export-components
export const pct = (v: number | null | undefined) => (v === null || v === undefined ? '—' : `${(v * 100).toFixed(1)}%`)
// eslint-disable-next-line react-refresh/only-export-components
export const usd = (v: number | null | undefined, d = 4) => (v === null || v === undefined ? '—' : `$${v.toFixed(d)}`)
// eslint-disable-next-line react-refresh/only-export-components
export const when = (s: string | null | undefined) => (s ? new Date(s).toLocaleString('en-CA', { dateStyle: 'short', timeStyle: 'medium' }) : '—')

export function Args({ value }: { value: unknown }) {
  return <code className="block max-w-full overflow-x-auto whitespace-pre-wrap break-all rounded bg-slate-50 px-2 py-1 text-xs text-slate-700">{JSON.stringify(value)}</code>
}
