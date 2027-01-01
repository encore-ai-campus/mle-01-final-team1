
import { authFetch, errorMessage } from './authFetch.ts'

export type LoginResponse = {
  message: string
  user_id: string
  nickname: string
  access_token: string
  token_type: string
}

export type CurrentUserResponse = {
  user_id: string
  email: string
  nickname: string
  birth_date: string
  gender: string | null
}

export type RegisterRequest = {
  email: string
  password: string
  nickname: string
  birth_date: string
  gender: string
}

export async function loginApi(
  email: string,
  password: string
): Promise<LoginResponse> {
  let response: Response

  try {
    response = await fetch('/api/auth/login', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ email, password }),
    })
  } catch {
    throw new Error(
      '서버에 연결할 수 없습니다. 서버 실행 상태를 확인해 주세요.'
    )
  }

  if (!response.ok) {
    if (response.status === 401 || response.status === 403) {
      throw new Error(
        '이메일 또는 비밀번호가 올바르지 않습니다. 계정이 없다면 회원가입 후 이용해 주세요.'
      )
    }

    if (response.status === 422) {
      throw new Error(
        '이메일 형식과 비밀번호 입력값을 확인해 주세요.'
      )
    }

    if (response.status >= 500) {
      throw new Error(
        '서버에서 문제가 발생했습니다. 잠시 후 다시 시도해 주세요.'
      )
    }

    throw new Error(
      '로그인을 처리하지 못했습니다. 입력 정보를 확인해 주세요.'
    )
  }

  return response.json() as Promise<LoginResponse>
}

export async function registerApi(
  data: RegisterRequest
): Promise<void> {
  let response: Response

  try {
    response = await fetch('/api/auth/register', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(data),
    })
  } catch {
    throw new Error(
      '서버에 연결할 수 없습니다. 서버 실행 상태를 확인해 주세요.'
    )
  }

  if (!response.ok) {
    if (response.status === 409) {
      throw new Error('이미 가입된 이메일입니다.')
    }

    if (response.status >= 500) {
      throw new Error(
        '서버에서 문제가 발생했습니다. 잠시 후 다시 시도해 주세요.'
      )
    }

    const error = await response.json().catch(() => null)

    const message =
      typeof error?.detail === 'string'
        ? error.detail
        : '회원가입 요청에 실패했습니다.'

    throw new Error(message)
  }
}

export async function currentUserApi(): Promise<CurrentUserResponse> {
  const response = await authFetch('/api/users/me', { method: 'GET' })
  if (!response.ok) {
    throw new Error('사용자 정보를 불러오지 못했습니다.')
  }
  return response.json() as Promise<CurrentUserResponse>
}

export async function deleteAccountApi(password: string): Promise<void> {
  const response = await authFetch('/api/users/me', {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ password }),
  })

  if (response.ok) return

  const data = await response.json().catch(() => null)
  throw new Error(
    errorMessage(data?.detail, '회원탈퇴 요청을 처리하지 못했습니다. 잠시 후 다시 시도해 주세요.')
  )
}
