
export class AuthExpiredError extends Error {
  constructor() {
    super('로그인 시간이 만료되었습니다. 다시 로그인해 주세요.')
    this.name = 'AuthExpiredError'
  }
}

export async function authFetch(
  url: string,
  options: RequestInit = {}
): Promise<Response> {
  const token = sessionStorage.getItem('finpath:access_token')

  if (!token) {
    throw new AuthExpiredError()
  }

  const headers = new Headers(options.headers)
  headers.set('Authorization', `Bearer ${token}`)

  const response = await fetch(url, {
    ...options,
    headers,
  })

  if (response.status === 401) {
    // 요청 시점의 토큰이 그대로 남아 있을 때만 제거
    if (sessionStorage.getItem('finpath:access_token') === token) {
      sessionStorage.removeItem('finpath:access_token')
      sessionStorage.removeItem('finpath:user')
      window.dispatchEvent(new Event('finpath:auth-expired'))
    }

    throw new AuthExpiredError()
  }

  return response
}

/** FastAPI error detail: a string, or `{message}` for structured errors (e.g. clarification input). */
export function errorMessage(detail: unknown, fallback: string): string {
  if (typeof detail === 'string' && detail.trim()) return detail
  if (detail && typeof detail === 'object' && 'message' in detail && typeof detail.message === 'string' && detail.message.trim()) return detail.message
  return fallback
}

/** Read a JSON object response; non-2xx and non-JSON bodies become readable errors. */
export async function readJson<T = any>(response: Response, fallback: string): Promise<T> {
  const data = await response.json().catch(() => null)
  if (!response.ok) throw new Error(errorMessage(data?.detail, fallback))
  if (!data || typeof data !== 'object' || Array.isArray(data)) throw new Error('서버 응답 형식 오류')
  return data
}
