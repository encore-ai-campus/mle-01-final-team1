import { test } from 'node:test'
import assert from 'node:assert/strict'
import { catalogItemId, catalogSearchParams, pagerWindow, parseCatalogDetail, parseCatalogPage, termRates } from '../src/data/catalog.ts'
import { matchPolicyRule } from '../src/data/policyRule.ts'

test('search params skip defaults and trim the query', () => {
  assert.equal(catalogSearchParams({ category: 'all', q: '  ', openOnly: false, page: 1, size: 12 }), 'page=1&size=12')
  assert.equal(
    catalogSearchParams({ category: 'policy', q: ' 청년 월세 ', openOnly: true, page: 3, size: 12 }),
    'page=3&size=12&category=policy&q=%EC%B2%AD%EB%85%84+%EC%9B%94%EC%84%B8&open_only=true',
  )
})

test('page response fills missing counts with zero', () => {
  const page = parseCatalogPage({ items: [{ id: 'a' }], total: 1, page: 1, size: 12, counts: { all: 1, saving: 1 }, as_of: '2026-12-23', disclosure: '2026.10 공시' })
  assert.deepEqual(page.counts, { all: 1, saving: 1, deposit: 0, loan: 0, policy: 0 })
  assert.equal(page.asOf, '2026-12-23')
  assert.deepEqual(parseCatalogPage(null).items, [])
})

test('detail response requires an item', () => {
  assert.throws(() => parseCatalogDetail({}))
  const detail = parseCatalogDetail({ item: { id: 'x' }, rate_options: null, policy_rule: null })
  assert.equal(detail.eligibility, null)
  assert.deepEqual(parseCatalogDetail({ item: { id: 'p' }, eligibility: [{ label: '거주지역', m: 'ok' }] }).eligibility, [{ label: '거주지역', m: 'ok' }])
  assert.deepEqual(detail.rateOptions, [])
  assert.deepEqual(detail.related, [])
})

test('term rates prefer simple interest, else compound, by term', () => {
  const o = (term, compound) => ({ productId: 'p', name: 'n', provider: 'b', kind: 'saving', term, base: 3, max: 4, compound })
  assert.deepEqual(termRates([o(24, false), o(12, true), o(12, false)]).map((r) => [r.term, r.compound]), [[12, false], [24, false]])
  assert.deepEqual(termRates([o(24, true), o(12, true)]).map((r) => r.term), [12, 24])
})

test('pager shows a window around the current page', () => {
  assert.deepEqual(pagerWindow(1, 1), [1])
  assert.deepEqual(pagerWindow(1, 5), [1, 2, 3, 4, 5])
  assert.deepEqual(pagerWindow(1, 9), [1, 2, 3, 0, 9])
  assert.deepEqual(pagerWindow(10, 335), [1, 0, 8, 9, 10, 11, 12, 0, 335])
  assert.deepEqual(pagerWindow(335, 335), [1, 0, 333, 334, 335])
})

test('policy rule matching handles merged sido codes and missing rules', () => {
  const rule = { minAge: 19, maxAge: 34, sidos: ['12'], nationwide: false, incomeLimited: true }
  const rows = matchPolicyRule(rule, { age: 27, region: '광주광역시 북구' })
  assert.deepEqual(rows.map((r) => r.m), ['ok', 'ok', 'check'])
  assert.equal(matchPolicyRule(rule, { age: 40, region: '서울특별시' }).filter((r) => r.m === 'fail').length, 2)
  assert.equal(matchPolicyRule({ ...rule, minAge: null, maxAge: null }, { age: 27, region: '' })[0].m, 'unknown')
  assert.equal(matchPolicyRule(null, { age: 27, region: '서울' })[0].note, '조건 데이터 없음')
})

test('consultation card ids map to graph ids', () => {
  assert.equal(catalogItemId('product:fss:saving:0011551:310024'), 'fss:saving:0011551:310024')
  assert.equal(catalogItemId('policy:20261109005400214804'), '20261109005400214804')
  assert.equal(catalogItemId('fss:saving:0011551:310024'), 'fss:saving:0011551:310024')
})
