import type { HeldProduct, Goal, Profile } from './mock'
import type { MyProfileResponse } from '../api/profile'

const employmentLabels: Record<string, Profile['employment']> = {
  employed: '재직 중',
  self_employed: '재직 중',
  student: '미재직',
  job_seeking: '구직 중',
  unemployed: '미재직',
}

export function ageFromBirthDate(value: unknown): number | null {
  if (typeof value !== 'string') return null
  const birth = new Date(`${value}T00:00:00`)
  if (Number.isNaN(birth.getTime())) return null
  const today = new Date()
  let age = today.getFullYear() - birth.getFullYear()
  const beforeBirthday =
    today.getMonth() < birth.getMonth() ||
    (today.getMonth() === birth.getMonth() && today.getDate() < birth.getDate())
  if (beforeBirthday) age -= 1
  return age >= 0 ? age : null
}

function monthEndAfter(months: number): string {
  const target = new Date()
  target.setMonth(target.getMonth() + months + 1, 0)
  return target.toISOString().slice(0, 10)
}

function monthsUntil(value: unknown): number | null {
  if (typeof value !== 'string') return null
  const target = new Date(`${value}T00:00:00`)
  if (Number.isNaN(target.getTime())) return null
  const today = new Date()
  return Math.max(
    1,
    (target.getFullYear() - today.getFullYear()) * 12 +
      target.getMonth() - today.getMonth(),
  )
}

export function mapProfile(data: MyProfileResponse): Profile {
  const basic = data.basic_profile
  const financial = data.financial_profile
  const income = financial?.monthly_net_income_krw ?? null
  const expenses = financial?.monthly_living_expenses_krw ?? null
  const debtPayment = financial?.monthly_debt_payment_krw ?? null
  const totalDebt = financial?.total_debt_krw ?? null
  // 총부채가 0원이면 별도 월 상환액이 없어도 상환 부담은 0원이다.
  const effectiveDebtPayment = totalDebt === 0 ? 0 : debtPayment

  return {
    monthlyIncome: income ?? Number.NaN,
    monthlyExpense: expenses ?? Number.NaN,
    assets: financial?.total_assets_krw ?? Number.NaN,
    debt: totalDebt ?? Number.NaN,
    savings: financial?.available_assets_krw ?? Number.NaN,
    monthlySavable: financial?.reported_monthly_savings_capacity_krw
      ?? (income !== null && expenses !== null && effectiveDebtPayment !== null
        ? Math.max(0, income - expenses - effectiveDebtPayment)
        : Number.NaN),
    region:
      [basic?.region_sido, basic?.region_sigungu]
        .filter((value): value is string => typeof value === 'string' && !!value)
        .join(' ') || '',
    employment:
      typeof basic?.employment_status === 'string'
        ? employmentLabels[basic.employment_status] ?? '' as Profile['employment']
        : '' as Profile['employment'],
    age: ageFromBirthDate(basic?.birth_date) ?? Number.NaN,
    householdSize:
      typeof basic?.household_size === 'number' ? basic.household_size : Number.NaN,
  }
}

function goalKind(value: string): Goal['kind'] {
  if (/emergency|비상/i.test(value)) return '비상금'
  if (/housing|주거|rent|독립|independence/i.test(value)) return '독립 자금'
  if (/saving|저축/i.test(value)) return '저축'
  return '저축'
}

export function mapGoals(data: MyProfileResponse): Goal[] {
  const raw = data.basic_profile?.goals
  if (!Array.isArray(raw)) return []

  return raw.flatMap((item) => {
    const id = typeof item.goal_id === 'string' ? item.goal_id : null
    const goalType = typeof item.goal_type === 'string' ? item.goal_type : null
    if (!id || !goalType) return []
    const target =
      typeof item.target_amount_krw === 'number' ? item.target_amount_krw : Number.NaN
    const targetDate = typeof item.target_date === 'string' ? item.target_date : null
    return [{
      id,
      name: goalType,
      kind: goalKind(goalType),
      target,
      current: typeof item.current_amount_krw === 'number' ? item.current_amount_krw : Number.NaN,
      months: monthsUntil(targetDate) ?? Number.NaN,
      startedAt: '',
      priority: typeof item.priority === 'number' ? item.priority : Number.NaN,
      targetDate,
      targetDatePrecision:
        item.target_date_precision === 'year' ||
        item.target_date_precision === 'month' ||
        item.target_date_precision === 'day'
          ? item.target_date_precision
          : null,
      consultationPlanRef: typeof item.consultation_plan_ref === 'string' ? item.consultation_plan_ref : null,
    }]
  })
}

export function mapHeldProducts(data: MyProfileResponse): HeldProduct[] {
  const holdings = data.financial_profile?.holdings
  if (!Array.isArray(holdings)) return []

  return holdings.flatMap((item, index) => {
    const id = typeof item.holding_id === 'string' ? item.holding_id : `holding-${index}`
    const name = typeof item.product_name === 'string' ? item.product_name : null
    const monthly = typeof item.monthly_contribution_krw === 'number' ? item.monthly_contribution_krw : null
    const rate = typeof item.annual_rate_pct === 'number' ? item.annual_rate_pct : null
    if (!name || monthly === null || rate === null) return []
    return [{
      id,
      name,
      bank: typeof item.institution_name === 'string' ? item.institution_name : '정보 없음',
      type: item.product_type === 'deposit' ? '예금' : '적금',
      monthly,
      rate,
      joinedAt: typeof item.opened_at === 'string' ? item.opened_at : '정보 없음',
      termMonths: 0,
      paidMonths: 0,
      earlyRate: 0,
    }]
  })
}

export function toGoalReplacement(goal: Goal): {
  goal_id?: string
  goal_type: string
  target_amount_krw: number
  current_amount_krw: number | null
  target_date: string | null
  target_date_precision: 'year' | 'month' | 'day' | null
  priority: number
  status: 'active'
  consultation_plan_ref?: string
} {
  return {
    ...(goal.id ? { goal_id: goal.id } : {}),
    goal_type: goal.name.trim() || goal.kind,
    target_amount_krw: goal.target,
    current_amount_krw: Number.isFinite(goal.current) ? goal.current : null,
    target_date: goal.targetDate ?? (goal.months ? monthEndAfter(goal.months) : null),
    target_date_precision: goal.targetDatePrecision ?? (goal.months ? 'month' : null),
    priority: goal.priority ?? 1,
    status: 'active',
    ...(goal.consultationPlanRef ? { consultation_plan_ref: goal.consultationPlanRef } : {}),
  }
}
