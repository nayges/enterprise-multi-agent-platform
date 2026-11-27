import type { Approval, Config, EvalRun, EventRow, Metrics, TaskCreate, TaskDetail, TaskSummary, ToolRow } from './types'

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) { super(message); this.status = status }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers)
  if (init.body) headers.set('Content-Type', 'application/json')
  const key = sessionStorage.getItem('apiKey')
  if (key) headers.set('X-API-Key', key)
  let res: Response
  try {
    res = await fetch(path, { ...init, headers })
  } catch {
    throw new ApiError(0, 'Cannot reach the API server. Is the backend running?')
  }
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`
    try {
      const body = await res.json()
      if (typeof body.detail === 'string') detail = body.detail
      if (Array.isArray(body.errors)) detail += ': ' + body.errors.map((e: { loc: string[]; msg: string }) => `${e.loc.slice(1).join('.')} ${e.msg}`).join('; ')
    } catch { /* non-JSON error */ }
    throw new ApiError(res.status, detail)
  }
  return res.json() as Promise<T>
}

export const newKey = () => 'ui-' + Math.random().toString(36).slice(2, 10) + Date.now().toString(36)

export const api = {
  config: () => request<Config>('/api/config'),
  tools: () => request<ToolRow[]>('/api/tools'),
  createTask: (body: TaskCreate, idem: string) =>
    request<TaskDetail>('/api/tasks', { method: 'POST', body: JSON.stringify(body), headers: { 'Idempotency-Key': idem } }),
  tasks: (status?: string) => request<TaskSummary[]>(`/api/tasks${status ? `?status=${status}` : ''}`),
  task: (id: string) => request<TaskDetail>(`/api/tasks/${id}`),
  decide: (id: string, decisions: { approval_id: string; decision: 'approve' | 'reject'; note?: string }[]) =>
    request<{ changed: number; remaining: number; task: TaskDetail }>(`/api/tasks/${id}/approve`, { method: 'POST', body: JSON.stringify({ decisions }) }),
  recover: (id: string) => request<{ submitted: boolean }>(`/api/tasks/${id}/recover`, { method: 'POST' }),
  approvals: (status = 'pending') => request<Approval[]>(`/api/approvals?status=${status}`),
  events: (q: { task_id?: string; after_id?: number; type_prefix?: string; level?: string; newest_first?: boolean; limit?: number }) => {
    const p = new URLSearchParams()
    Object.entries(q).forEach(([k, v]) => { if (v !== undefined && v !== '' && v !== null) p.set(k, String(v)) })
    return request<EventRow[]>(`/api/events?${p}`)
  },
  dashboard: (minutes: number) => request<Metrics>(`/api/dashboard?minutes_per_task=${minutes}`),
  runEval: () => request<EvalRun>('/api/evaluations', { method: 'POST' }),
  evals: () => request<EvalRun[]>('/api/evaluations'),
  evalRun: (id: number) => request<EvalRun>(`/api/evaluations/${id}`),
}
