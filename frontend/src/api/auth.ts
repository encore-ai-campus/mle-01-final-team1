
export type LoginResponse = {
  message: string
  user_id: string
  nickname: string
  access_token: string
  token_type: string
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
  const response = await fetch('/api/auth/login', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ email, password }),
  })

  if (!response.ok) {
    if (response.status === 401) {
      throw new Error('이메일 또는 비밀번호가 올바르지 않습니다.')
    }
    throw new Error('로그인 요청에 실패했습니다.')
  }

  return response.json() as Promise<LoginResponse>
}

export async function registerApi(
  data: RegisterRequest
): Promise<void> {
  const response = await fetch('/api/auth/register', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(data),
  })

  if (!response.ok) {
    if (response.status === 409) {
      throw new Error('이미 가입된 이메일입니다.')
    }

    const error = await response.json().catch(() => null)

    const message =
      typeof error?.detail === 'string'
        ? error.detail
        : '회원가입 요청에 실패했습니다.'

    throw new Error(message)
  }
}
