// 가입 상품 유지·교체·해지 비교 요청·응답 변환. 계산은 백엔드 POST /api/simulation/held-comparison(Fund Agent 계산식)이 한다.
import type { HeldProduct } from './mock'

export type HeldScenarioKey = 'keep' | 'swap' | 'cancel'
export type HeldScenario = { key: HeldScenarioKey; name: string; total: number; principal: number; interest: number; desc: string }
export type HeldComparison = { scenarios: HeldScenario[]; refund: number; remaining: number; breakEvenRate: number | null; assumptions: string[] }

const round2 = (n: number) => Math.round(n * 100) / 100

export const remainingMonths = (h: Pick<HeldProduct, 'termMonths' | 'paidMonths'>) => Math.max(0, h.termMonths - h.paidMonths)

/** 비교할 수 없는 상품이면 이유를, 가능하면 null을 돌려준다. */
export function heldBlocker(h: HeldProduct): string | null {
  if (h.type !== '적금') return '매달 납입하는 적금만 유지·교체·해지를 비교할 수 있어요.'
  if (h.termMonths <= 0 || !Number.isFinite(h.monthly) || h.monthly <= 0) return '가입 상품의 월 납입액·만기 정보가 없어 비교를 계산할 수 없어요.'
  if (remainingMonths(h) <= 0) return '이미 만기까지 납입한 상품이에요.'
  return null
}

export function heldRequest(h: HeldProduct, newRate: number, horizon: number) {
  return {
    monthly_contribution_krw: Math.round(h.monthly),
    annual_rate_pct: round2(Math.max(0, h.rate || 0)),
    contract_term_months: h.termMonths,
    paid_months: Math.max(0, Math.min(h.paidMonths, h.termMonths)),
    early_termination_rate_pct: round2(Math.max(0, h.earlyRate || 0)),
    new_rate_pct: round2(Math.max(0, newRate)),
    horizon_months: Math.max(horizon, remainingMonths(h)),
  }
}

const num = (v: unknown) => (typeof v === 'number' && Number.isFinite(v) ? v : 0)

export function parseHeldComparison(data: any): HeldComparison {
  const scenarios: HeldScenario[] = (Array.isArray(data?.scenarios) ? data.scenarios : []).map((s: any) => ({
    key: s.key, name: String(s.name ?? ''), total: num(s.total_krw), principal: num(s.principal_krw),
    interest: num(s.interest_krw), desc: String(s.desc ?? ''),
  }))
  if (scenarios.length !== 3) throw new Error('서버 응답 형식 오류')
  return {
    scenarios,
    refund: num(data.refund_krw),
    remaining: num(data.remaining_months),
    breakEvenRate: typeof data.break_even_rate_pct === 'number' ? data.break_even_rate_pct : null,
    assumptions: Array.isArray(data.assumptions) ? data.assumptions.map(String) : [],
  }
}
