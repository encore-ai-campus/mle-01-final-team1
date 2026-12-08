import type { SavedItem } from '../api/savedConsultations'

export type GoalPlanDraft = {
  consultationId: string
  saveRef: string
  calculationId: string
  productName: string
  inputs: Record<string, unknown>
  metrics: Record<string, unknown>[]
}

function finiteNumber(value: unknown): number | null {
  const parsed = typeof value === 'number' ? value : typeof value === 'string' && value.trim() ? Number(value) : NaN
  return Number.isFinite(parsed) ? parsed : null
}

export function planSummary(plan: SavedItem['plan'] | GoalPlanDraft | undefined) {
  if (!plan) return null
  const monthly = finiteNumber(plan.inputs.monthly_contribution_krw)
  const months = finiteNumber(plan.inputs.term_months)
  const metric = plan.metrics.find(row => row.name === 'net_maturity_krw')
    ?? plan.metrics.find(row => row.name === 'gross_maturity_krw')
  const maturity = finiteNumber(metric?.value)
  if (monthly === null || monthly <= 0 || months === null || !Number.isInteger(months) || months < 1 || months > 120 || maturity === null || maturity < monthly * months) return null
  return { monthly, months, maturity, basis: metric?.name === 'net_maturity_krw' ? '세후' : '세전' }
}

export function planProjection(summary: NonNullable<ReturnType<typeof planSummary>>) {
  const { monthly, months, maturity } = summary
  const principal = monthly * months
  const interest = maturity - principal
  return Array.from({ length: months + 1 }, (_, month) => ({
    month,
    balance: Math.round(monthly * month + interest * month * (2 * months - month + 1) / (months * (months + 1))),
  }))
}

export function goalPlanProjection(summary: NonNullable<ReturnType<typeof planSummary>>, current: number) {
  return planProjection(summary).map(point => ({
    ...point,
    balance: current + point.balance,
    principal: current + summary.monthly * point.month,
  }))
}
