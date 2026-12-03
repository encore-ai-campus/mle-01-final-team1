import { authFetch } from './authFetch'

export type ConsultationStatus = 'completed' | 'partial' | 'waiting_for_user' | 'failed'
export type ConsultationResponse = {
  schema_version: string
  answer: string
  candidate_cards: unknown[]
  comparisons: unknown[]
  dashboard: unknown
  questions?: unknown[]
}
export type ExecutionReport = {
  route: string
  route_reason: string
  llm_calls: number
  max_llm_calls: number
  elapsed_ms: number
  budget_error: string | null
  events: { name: string; elapsed_ms: number; status: string }[]
}
export type ChatResponse = {
  consultation_id: string | null
  status: ConsultationStatus
  error_code: string | null
  response: ConsultationResponse
  final_advice: unknown
  post_response: unknown
  pending_input: unknown[]
  basic_profile_changes: unknown[]
  financial_profile_changes: unknown[]
  execution: ExecutionReport
}

export async function chatApi(message: string, consultationId: string | null = null, signal?: AbortSignal): Promise<ChatResponse> {
  const response = await authFetch('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, ...(consultationId ? { consultation_id: consultationId } : {}) }),
    signal,
  })
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    throw new Error(typeof data?.detail === 'string' ? data.detail : '상담 요청에 실패했습니다.')
  }
  if (!data || !['completed', 'partial', 'waiting_for_user', 'failed'].includes(data.status) ||
      typeof data.response?.answer !== 'string' || !data.response.answer.trim()) {
    throw new Error('상담 응답 형식이 올바르지 않습니다. 백엔드와 프론트 버전을 확인해 주세요.')
  }
  return data as ChatResponse
}
