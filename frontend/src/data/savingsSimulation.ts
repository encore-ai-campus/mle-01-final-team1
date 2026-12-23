// 적금 시뮬레이션 요청·응답 변환. 계산은 백엔드 POST /api/simulation/savings(Fund Agent와 같은 계산식)가 한다.

export type InterestType = 'simple' | 'compound'
export type ContributionTiming = 'beginning' | 'end'

export type SavingsSimulationInput = {
  monthly: number
  months: number
  annualRate: number
  interestType: InterestType
  current: number
  timing?: ContributionTiming
}

export type SavingsSimulationRequest = {
  monthly_contribution_krw: number
  term_months: number
  annual_rate_pct: number
  interest_type: InterestType
  contribution_timing: ContributionTiming
  current_savings_krw: number
}

export type SimulationPoint = { month: number; label: string; balance: number; principal: number }

export type SavingsSimulationResult = {
  points: SimulationPoint[]
  total: number
  interest: number
  assumptions: string[]
  warnings: string[]
}

export function simulationRequest(input: SavingsSimulationInput): SavingsSimulationRequest {
  return {
    monthly_contribution_krw: Math.max(0, Math.round(input.monthly)),
    term_months: Math.round(input.months),
    // 슬라이더 부동소수 오차(예: 3.3500000004)를 서버에 보내지 않는다.
    annual_rate_pct: Math.round(input.annualRate * 100) / 100,
    interest_type: input.interestType,
    contribution_timing: input.timing ?? 'beginning',
    current_savings_krw: Math.max(0, Math.round(input.current)),
  }
}

const isInt = (v: unknown): v is number => typeof v === 'number' && Number.isInteger(v)

export function parseSimulation(data: any): SavingsSimulationResult {
  const series = Array.isArray(data?.series) ? data.series : null
  const maturity = data?.maturity
  if (!series?.length || !isInt(data?.total_with_current_krw) || !isInt(maturity?.gross_interest_krw)) {
    throw new Error('시뮬레이션 응답 형식 오류')
  }
  const points = series.map((p: any) => {
    if (!isInt(p?.month) || !isInt(p?.balance_krw) || !isInt(p?.principal_krw)) throw new Error('시뮬레이션 응답 형식 오류')
    return { month: p.month, label: `${p.month}개월`, balance: p.balance_krw, principal: p.principal_krw }
  })
  return {
    points,
    total: data.total_with_current_krw,
    interest: maturity.gross_interest_krw,
    assumptions: Array.isArray(data.assumptions) ? data.assumptions.filter((x: unknown) => typeof x === 'string') : [],
    warnings: Array.isArray(data.warnings) ? data.warnings.filter((x: unknown) => typeof x === 'string') : [],
  }
}
