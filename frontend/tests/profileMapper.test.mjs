import { test } from 'node:test'
import assert from 'node:assert/strict'
import { contractMonths, fullMonthsBetween, mapHeldProducts } from '../src/data/profileMapper.ts'

test('full months between dates', () => {
  assert.equal(fullMonthsBetween('2026-02-01', '2028-02-01'), 24)
  assert.equal(fullMonthsBetween('2026-02-15', '2026-12-14'), 9)
  assert.equal(fullMonthsBetween('2026-02-15', '2026-02-01'), null)
  assert.equal(fullMonthsBetween(null, '2026-02-01'), null)
})

test('paid installments count the signup date and stop at maturity', () => {
  assert.deepEqual(contractMonths('2026-02-01', '2028-02-01', '2026-12-23'), { termMonths: 24, paidMonths: 11 })
  assert.deepEqual(contractMonths('2026-02-01', '2027-02-01', '2027-03-01'), { termMonths: 12, paidMonths: 12 })
  assert.deepEqual(contractMonths('2026-02-01', null, '2026-12-23'), { termMonths: 0, paidMonths: 0 })
  assert.deepEqual(contractMonths('2027-01-01', '2028-01-01', '2026-12-23'), { termMonths: 12, paidMonths: 0 })
})

test('holdings map contract months from stored dates', () => {
  const [h] = mapHeldProducts({ financial_profile: { holdings: [{
    holding_id: 'h1', product_name: '청년적금', institution_name: 'OO은행', product_type: 'savings',
    monthly_contribution_krw: 300000, annual_rate_pct: 3.5, opened_at: '2026-02-01', maturity_date: '2028-02-01',
  }] } }, '2026-12-23')
  assert.equal(h.type, '적금')
  assert.equal(h.termMonths, 24)
  assert.equal(h.paidMonths, 11)
  assert.equal(h.earlyRate, 0)
})
