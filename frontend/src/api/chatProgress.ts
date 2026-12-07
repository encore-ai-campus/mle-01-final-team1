/** Only public progress metadata from the consultation stream. No financial data. */
export const agentLabels = {
  supervisor: '상담 분석 및 계획',
  profile: '프로필 정보 확인',
  product: '금융상품 검색',
  policy: '지원 정책 검색',
  fund: '재무 계산 및 분석',
  evidence: '근거 확인',
  reflection: '결과 검증',
  final_advice: '상담 결과 종합',
} as const
export type Agent = keyof typeof agentLabels
export type AgentStatus = 'running' | 'completed' | 'failed' | 'needs_input' | 'skipped' | 'cancelled'
export type RunStatus = 'running' | 'completed' | 'partial' | 'waiting_for_user' | 'failed' | 'cancelled'
type BaseEvent = { run_id: string; sequence: number }
export type ProgressEvent =
  | (BaseEvent & { kind: 'run'; status: RunStatus })
  | (BaseEvent & { kind: 'agent'; agent: Agent; execution_id: string; status: AgentStatus })
  | { kind: 'gap'; run_id: string }
export type AgentExecution = { agent: Agent; execution_id: string; status: AgentStatus }
export type ProgressState = {
  runId: string | null
  sequence: number
  runStatus: RunStatus | null
  gap: boolean
  executions: Record<string, AgentExecution>
}
export const initialProgress = (): ProgressState => ({ runId: null, sequence: 0, runStatus: null, gap: false, executions: {} })
const agentEvents: Record<string, AgentStatus> = {
  'agent.started': 'running', 'agent.completed': 'completed', 'agent.failed': 'failed',
  'agent.needs_input': 'needs_input', 'agent.skipped': 'skipped', 'agent.cancelled': 'cancelled',
}
const runEvents: Record<string, RunStatus[]> = {
  'run.started': ['running'], 'run.completed': ['completed', 'partial'],
  'run.waiting_for_input': ['waiting_for_user'], 'run.failed': ['failed'], 'run.cancelled': ['cancelled'],
}
const own = (obj: object, key: string) => Object.prototype.hasOwnProperty.call(obj, key)
const runIdPattern = /^obs_[0-9a-f]{32}$/
const execIdPattern = /^(run|exec)_[0-9a-f]{32}$/
export function parseProgress(kind: string, value: unknown): ProgressEvent | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null
  const v = value as Record<string, unknown>
  if (typeof v.run_id !== 'string' || !runIdPattern.test(v.run_id)) return null
  const run_id = v.run_id
  if (kind === 'progress_gap') return { kind: 'gap', run_id }
  if (kind !== 'progress' || typeof v.event !== 'string' || typeof v.sequence !== 'number' || !Number.isSafeInteger(v.sequence) || v.sequence < 1) return null
  const sequence = v.sequence
  if (own(runEvents, v.event)) {
    const status = runEvents[v.event].find(s => s === v.status)
    return status ? { kind: 'run', run_id, sequence, status } : null
  }
  if (!own(agentEvents, v.event) || agentEvents[v.event] !== v.status || typeof v.agent !== 'string' || !own(agentLabels, v.agent) || typeof v.execution_id !== 'string' || !execIdPattern.test(v.execution_id)) return null
  return { kind: 'agent', run_id, sequence, status: agentEvents[v.event], agent: v.agent as Agent, execution_id: v.execution_id }
}

export function reduceProgress(prev: ProgressState, event: ProgressEvent): ProgressState {
  if (prev.runId && prev.runId !== event.run_id) return prev
  if (prev.runStatus && prev.runStatus !== 'running') return prev
  if (event.kind === 'gap') return { ...prev, runId: event.run_id, gap: true, executions: {} }
  if (event.sequence <= prev.sequence) return prev
  // Missing events invalidate earlier running statuses; never claim unknown work is still running.
  const missed = event.sequence !== prev.sequence + 1
  const base = { ...prev, runId: event.run_id, sequence: event.sequence, gap: prev.gap || missed,
    executions: missed ? {} : prev.executions }
  if (event.kind === 'run') return { ...base, runStatus: event.status }
  const old = base.executions[event.execution_id]
  if (old && (old.agent !== event.agent || old.status !== 'running')) return base
  return { ...base, executions: { ...base.executions, [event.execution_id]: {
    agent: event.agent, execution_id: event.execution_id, status: event.status,
  } } }
}

export function progressGroups(state: ProgressState) {
  const grouped = new Map<Agent, { agent: Agent; running: number; completed: number; failed: number; needs_input: number; skipped: number; cancelled: number }>()
  for (const execution of Object.values(state.executions)) {
    const counts = grouped.get(execution.agent) || { agent: execution.agent, running: 0, completed: 0, failed: 0, needs_input: 0, skipped: 0, cancelled: 0 }
    counts[execution.status]++
    grouped.set(execution.agent, counts)
  }
  return [...grouped.values()]
}
