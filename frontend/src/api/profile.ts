import { authFetch } from './authFetch'

type ChangeRequest = {
  change_id: string
  status: string
  domain: string
  field: string
  expected_version: number
}

async function profileRequest(
  path: string,
  body?: unknown,
  method: 'GET' | 'POST' = 'POST'
) {
  const token = sessionStorage.getItem('finpath:access_token')

  if (!token) {
    throw new Error('로그인이 필요합니다.')
  }

  const response = await fetch(`/api/profile${path}`, {
    method,
    headers: {
      Authorization: `Bearer ${token}`,
      ...(body !== undefined
        ? { 'Content-Type': 'application/json' }
        : {}),
    },
    ...(body !== undefined
      ? { body: JSON.stringify(body) }
      : {}),
  })

  const data = await response.json()

  if (!response.ok) {
    throw new Error(
      typeof data.detail === 'string'
        ? data.detail
        : '프로필 요청에 실패했습니다.'
    )
  }

  return data
}

export async function createInitialProfile(
  domain: 'basic' | 'financial',
  field: string,
  value: unknown
): Promise<ChangeRequest> {
  return profileRequest('/initial', {
    domain,
    field,
    value,
  })
}

export async function createFinancialChange(
  field: string,
  value: unknown,
  expectedVersion: number,
  operation: 'create' | 'update' = 'update'
): Promise<ChangeRequest> {
  return profileRequest('/changes', {
    field,
    value,
    expected_version: expectedVersion,
    operation,
  })
}

export async function createBasicChange(
  field: string,
  value: unknown,
  expectedVersion: number
): Promise<ChangeRequest> {
  return profileRequest('/basic/changes', {
    field,
    value,
    expected_version: expectedVersion,
  })
}

export type GoalReplacement = {
  goal_id?: string
  goal_type: string
  target_amount_krw: number
  current_amount_krw?: number | null
  target_date: string | null
  target_date_precision: 'year' | 'month' | 'day' | null
  priority: number
  status: 'active' | 'paused' | 'completed'
}

export async function replaceGoals(
  goals: GoalReplacement[],
  expectedVersion: number,
): Promise<ChangeRequest> {
  return profileRequest('/goals/changes/replace', {
    goals,
    expected_version: expectedVersion,
  })
}

export async function approveProfileChange(changeId: string) {
  return profileRequest(`/changes/${encodeURIComponent(changeId)}/approve`)
}

export async function rejectProfileChange(changeId: string) {
  return profileRequest(`/changes/${encodeURIComponent(changeId)}/reject`)
}

export async function getProfileChange(changeId: string) {
  return profileRequest(`/changes/${encodeURIComponent(changeId)}`, undefined, 'GET')
}


export type MyProfileResponse = {
  basic_profile: (Record<string, unknown> & {
    version?: number
    goals?: Record<string, unknown>[] | null
  }) | null
  financial_profile: (Record<string, unknown> & {
    monthly_net_income_krw: number | null
    monthly_living_expenses_krw: number | null
    total_assets_krw?: number | null
    available_assets_krw?: number | null
    total_debt_krw?: number | null
    monthly_debt_payment_krw?: number | null
    holdings?: Record<string, unknown>[] | null
    version: number
  }) | null
}

export async function getMyProfile(): Promise<MyProfileResponse> {
  const response = await authFetch('/api/profile/me', {
    method: 'GET',
  })

  if (!response.ok) {
    throw new Error('프로필 조회에 실패했습니다.')
  }

  return response.json() as Promise<MyProfileResponse>
}
