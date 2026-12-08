import { test } from 'node:test'
import assert from 'node:assert/strict'
import { goalPlanProjection, planSummary } from '../src/data/goalPlan.ts'

test('goal projection adds saved current amount to the selected product plan', () => {
  const summary = planSummary({
    inputs: { monthly_contribution_krw: 500_000, term_months: 24 },
    metrics: [{ name: 'net_maturity_krw', value: 12_486_450 }],
  })
  assert.ok(summary)
  const points = goalPlanProjection(summary, 5_000_000)
  assert.equal(points[0].balance, 5_000_000)
  assert.equal(points.at(-1).balance, 17_486_450)
  assert.equal(20_000_000 - points.at(-1).balance, 2_513_550)
})
