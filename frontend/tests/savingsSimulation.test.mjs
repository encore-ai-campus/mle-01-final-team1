import { test } from 'node:test'
import assert from 'node:assert/strict'
import { parseSimulation, simulationRequest } from '../src/data/savingsSimulation.ts'

test('request rounds slider values and defaults to payment on the signup date', () => {
  assert.deepEqual(simulationRequest({ monthly: 333333.4, months: 24, annualRate: 3.3500000004, interestType: 'simple', current: -5 }), {
    monthly_contribution_krw: 333333,
    term_months: 24,
    annual_rate_pct: 3.35,
    interest_type: 'simple',
    contribution_timing: 'beginning',
    current_savings_krw: 0,
  })
})

test('response becomes chart points and totals', () => {
  const result = parseSimulation({
    maturity: { gross_interest_krw: 625000 },
    total_with_current_krw: 12625000,
    series: [
      { month: 0, principal_krw: 0, balance_krw: 0 },
      { month: 24, principal_krw: 12000000, balance_krw: 12625000 },
    ],
    assumptions: ['단리 · 가입일 납입 · 세전', 3],
    warnings: [],
  })
  assert.equal(result.total, 12625000)
  assert.equal(result.interest, 625000)
  assert.deepEqual(result.points.at(-1), { month: 24, label: '24개월', balance: 12625000, principal: 12000000 })
  assert.deepEqual(result.assumptions, ['단리 · 가입일 납입 · 세전'])
})

test('malformed responses are rejected instead of drawn', () => {
  assert.throws(() => parseSimulation({ series: [], total_with_current_krw: 1, maturity: { gross_interest_krw: 0 } }))
  assert.throws(() => parseSimulation({ series: [{ month: 1, principal_krw: '1', balance_krw: 1 }], total_with_current_krw: 1, maturity: { gross_interest_krw: 0 } }))
})
