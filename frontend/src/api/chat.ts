
import { authFetch } from './authFetch'

export type ChatResponse = {
  consultation_id: string | null
  final_advice: unknown
  post_response: unknown
  pending_input: unknown[]
  basic_profile_changes: unknown[]
  financial_profile_changes: unknown[]
  status?: string | null
  response?: unknown
  error_message?: string | null
}

export async function chatApi(message: string): Promise<ChatResponse> {
  const response = await authFetch('/api/chat', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ message }),
  })

  const data = await response.json()

  if (!response.ok) {
    throw new Error(
      typeof data.detail === 'string'
        ? data.detail
        : '상담 요청에 실패했습니다.'
    )
  }

  return data as ChatResponse
}
