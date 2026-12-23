import { test } from 'node:test'
import assert from 'node:assert/strict'
import { heldBlocker, heldRequest, parseHeldComparison } from '../src/data/heldComparison.ts'

const held = { id: 'h', name: '청년적금', bank: '은행', type: '적금', monthly: 300000, rate: 3.5, joinedAt: '2026-02-01', termMonths: 24, paidMonths: 10, earlyRate: 1 }

test('only savings with remaining months can be compared', () => {
  assert.equal(heldBlocker(held), null)
  assert.match(heldBlocker({ ...held, type: '예금' }), /적금만/)
  assert.match(heldBlocker({ ...held, paidMonths: 24 }), /만기/)
  assert.match(heldBlocker({ ...held, monthly: 0 }), /월 납입액/)
})

test('request keeps the horizon at least the remaining months', () => {
  assert.deepEqual(heldRequest(held, 4.999, 6), {
    monthly_contribution_krw: 300000, annual_rate_pct: 3.5, contract_term_months: 24, paid_months: 10,
    early_termination_rate_pct: 1, new_rate_pct: 5, horizon_months: 14,
  })
})

test('response needs all three scenarios', () => {
  const s = (key) => ({ key, name: key, total_krw: 10, principal_krw: 8, interest_krw: 2, desc: '' })
  const out = parseHeldComparison({ scenarios: [s('keep'), s('swap'), s('cancel')], refund_krw: 5, remaining_months: 14, break_even_rate_pct: 4.06, assumptions: ['a'] })
  assert.equal(out.breakEvenRate, 4.06)
  assert.equal(out.scenarios[1].total, 10)
  assert.throws(() => parseHeldComparison({ scenarios: [s('keep')] }))
})
