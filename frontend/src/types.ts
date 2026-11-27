export interface Config {
  app_name: string; mode: 'demo' | 'production'; principal: string; roles: string[]; router: string; agents: string
  systems: string; cost_model: string; agent_step_cost_usd: Record<string, number>; tool_max_attempts: number
  tool_timeout_seconds: number; credit_limit_usd: number
  default_budget: { max_tool_calls: number; max_cost_usd: number; max_seconds: number }
  scopes: Record<string, { read: string[]; propose: string[] }>
}
export interface Budget { max_tool_calls: number; tool_calls_used: number; max_cost_usd: number; cost_usd_used: number; max_seconds: number; exhausted_reason: string | null }
export interface TaskSummary {
  id: string; title: string; status: string; requested_by: string; scenario_id: string | null; is_evaluation: boolean
  recoveries: number; created_at: string; finished_at: string | null; pending_approvals: number; tool_calls_used: number; cost_usd_used: number
}
export interface Approval {
  id: string; task_id: string; agent: string; tool: string; args: Record<string, unknown>; reason: string; risk: string
  status: 'pending' | 'approved' | 'rejected'; decided_by: string | null; decision_note: string | null; created_at: string
  decided_at: string | null; task_title?: string
}
export interface AgentRun { id: number; agent: string; attempt: number; status: string; summary: Record<string, unknown> | null; error: string | null; latency_ms: number | null; simulated_cost_usd: number; started_at: string }
export interface ToolCall { id: number; agent: string; tool: string; args: Record<string, unknown>; status: string; attempts: number; reuse_count: number; is_write: boolean; approval_id: string | null; error: string | null; latency_ms: number | null; simulated_cost_usd: number }
export interface CheckpointRow { id: number; checkpoint_id: string; step: number; node: string; next: string[]; state: Record<string, unknown>; created_at: string }
export interface SideEffect { id: number; tool: string; system: string; approval_id: string; payload: Record<string, unknown>; created_at: string }
export interface Section { agent: string; status: string; headline: string; metrics: Record<string, unknown>; notes: string[]; flags: string[]; items: Record<string, unknown>[] }
export interface ReportAction { key: string; agent: string; tool: string; summary: string; decision: string; decision_reason: string; approval_id: string | null; decided_by: string | null; executed: boolean; execution_note: string }
export interface Report { markdown: string; sections: Section[]; actions: ReportAction[]; halted: string | null; errors: { agent: string; error: string }[]; kpis?: Record<string, number | string>; plan: { departments: string[]; account_ids: string[]; router: string; out_of_scope: boolean; notes: string[] } }
export interface TaskDetail extends TaskSummary {
  request: string; options: Record<string, unknown>; plan: Report['plan'] | null; report: Report | null; error: string | null
  started_at: string | null; heartbeat_at: string | null; active_seconds: number; budget: Budget; agent_runs: AgentRun[]
  tool_calls: ToolCall[]; approvals: Approval[]; checkpoints: CheckpointRow[]; side_effects: SideEffect[]; duplicate?: boolean
}
export interface EventRow { id: number; task_id: string | null; task_title: string | null; type: string; agent: string | null; level: string; message: string; data: Record<string, unknown>; created_at: string }
export interface ToolStat { tool: string; succeeded: number; failed: number; denied: number; retries: number }
export interface Metrics {
  tasks: number; by_status: Record<string, number>; finished: number; task_success_rate: number | null; tool_calls: number
  tool_attempts: number; tool_retries: number; tool_calls_failed: number; tool_calls_denied: number; tool_error_rate: number | null
  tool_attempt_failure_rate: number | null; tool_calls_reused: number; tool_recovery_rate: number | null; tool_recovered: number
  tool_failed_final: number; crash_recoveries: number; crash_recovery_rate: number | null; policy_denials: number
  budget_exhaustions: number; duplicate_events_ignored: number; latency_active_seconds_p50: number | null
  latency_active_seconds_p95: number | null; agent_latency_ms_p50: Record<string, number | null>; simulated_cost_usd_total: number
  simulated_cost_usd_mean: number | null; approvals: Record<string, number>; approval_decision_seconds_p50: number | null
  side_effects: number; side_effects_with_approval: number; approval_compliance: number | null; writes_without_approval: number
  by_tool: ToolStat[]
  capacity_estimate: { label: string; tasks_completed: number; assumed_minutes_per_task: number; estimated_minutes: number; formula: string }
}
export interface EvalCheck { check: string; ok: boolean; detail: string }
export interface EvalResult { id: string; category: string; title: string; task_id: string; status: string; passed: boolean; checks: EvalCheck[]; wall_ms: number }
export interface EvalMetrics extends Metrics { scenarios: number; passed: number; scenario_pass_rate: number; wall_seconds: number; scenario_wall_ms_p50: number; scenario_wall_ms_p95: number; run_id?: number }
export interface EvalRun { id?: number; suite?: string; created_at?: string; metrics: EvalMetrics; results?: EvalResult[] }
export interface ToolRow { tool: string; system: string; description: string; write: boolean; restricted: boolean; risk: string; simulated_cost_usd: number; read_by: string[]; proposed_by: string[] }
export interface TaskCreate {
  title?: string; request: string
  options: { faults?: { tool: string; mode: string; times?: number }[]; crash_after?: string; misbehave?: { agent: string; tool: string; args?: Record<string, unknown> } }
  budget: { max_tool_calls?: number; max_cost_usd?: number; max_seconds?: number }
}
