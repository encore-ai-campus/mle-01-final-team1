/** Display-only helpers for the consultation result. Never rank, recalculate or drop facts. */

export type TextPiece = { text: string; tag?: string }
export type BodyLine =
  | { kind: 'row'; label: string; value: string; tag?: string }
  | { kind: 'text'; pieces: TextPiece[] }

// "(가정)", "(계산 입력)", "(가정·세전 기준)" 처럼 값 뒤에 붙는 출처 꼬리표
const TAG = /\s?\(((?:가정|계산 입력|계획|추정|동일 기준)[^()]{0,20})\)/g
// "세전 만기액 6,050,000원 (가정)입니다." → 항목 | 값 | 꼬리표
const ROW = /^(.{1,24}?) (-?[0-9][0-9,]*(?:\.[0-9]+)?(?:원|%|개월|년|회))(?:\s?\(([^()]{1,24})\))?입니다\.$/

/** Split a sentence into plain text and small source tags. Text order is kept. */
export function splitTags(line: string): TextPiece[] {
  const out: TextPiece[] = []
  let last = 0
  for (const m of line.matchAll(TAG)) {
    const at = m.index ?? 0
    if (at > last) out.push({ text: line.slice(last, at) })
    out.push({ text: '', tag: m[1] })
    last = at + m[0].length
  }
  if (last < line.length) out.push({ text: line.slice(last) })
  return out.length ? out : [{ text: line }]
}

/** One line per body line; a single "항목 값 (꼬리표)입니다." sentence becomes a row. */
export function bodyLines(body: string): BodyLine[] {
  return body.split('\n').filter(l => l.trim()).map(line => {
    const m = ROW.exec(line.trim())
    if (m) return { kind: 'row', label: m[1], value: m[2], ...(m[3] ? { tag: m[3] } : {}) }
    return { kind: 'text', pieces: splitTags(line) }
  })
}

/** Drop a warning only when its whole text is contained in another shown warning. */
export function compactWarnings(warnings: string[]): string[] {
  const list = [...new Set(warnings.map(w => w.trim()).filter(Boolean))]
  return list.filter(w => !list.some(o => o !== w && o.includes(w)))
}

/** Index of the single candidate whose full name appears in the lead, else -1.
 *  A name that is part of another matched name (e.g. "정기적금" in "e-보다 정기적금") does not count. */
export function mentionedCandidate(lead: string, names: string[]): number {
  const hits = names.map((n, i) => ({ n: n.trim(), i })).filter(x => x.n && lead.includes(x.n))
  const own = hits.filter(x => !hits.some(o => o.n !== x.n && o.n.includes(x.n)))
  const distinct = new Set(own.map(x => x.n))
  return distinct.size === 1 && own.length === 1 ? own[0].i : -1
}

const won = (v: unknown) => typeof v === 'number' && Number.isFinite(v) ? `${Math.round(v).toLocaleString('ko-KR')}원` : ''

/** Common calculation basis of a table, e.g. "월 1,000,000원 × 6개월". Empty unless all rows share it. */
export function sharedBasis(inputsPerRow: Record<string, unknown>[][]): string {
  const labels = inputsPerRow.map(list => {
    const each = list.map(i => {
      const months = typeof i.term_months === 'number' ? `${i.term_months}개월` : ''
      const monthly = won(i.monthly_contribution_krw), principal = won(i.principal_krw)
      const amount = monthly ? `월 ${monthly}` : principal ? `예치 ${principal}` : ''
      return amount && months ? `${amount} × ${months}` : ''
    })
    return new Set(each).size === 1 ? each[0] : ''
  })
  return labels.length && labels.every(l => l && l === labels[0]) ? labels[0] : ''
}

type Rec = Record<string, unknown>
const rec = (v: unknown): Rec => v && typeof v === 'object' && !Array.isArray(v) ? v as Rec : {}
const numOf = (v: unknown): number | null => {
  const n = typeof v === 'string' && v.trim() !== '' ? Number(v) : v
  return typeof n === 'number' && Number.isFinite(n) ? n : null
}

export interface ContractDecision {
  monthly: number | null
  currentRate: number | null
  remainingMonths: number | null
  keepInterest: number | null
  keepMaturity: number | null
  termMonths: number | null
  refund: number | null
  breakEven: number
  valueKind: unknown
}

/** 유지·해지 판단 요약. 해지 손익분기 계산이 있을 때만 만든다.
 *  만기 금액은 같은 월 납입액·금리로 계산되고 이자도 같은 적금 만기 계산이 있을 때만 붙인다. */
export function contractDecision(calcs: unknown[]): ContractDecision | null {
  const list = calcs.map(rec)
  const be = list.find(c => c.tool === 'calculate_switch_break_even_rate' && numOf(rec(c.outputs).break_even_rate_pct) !== null)
  if (!be) return null
  const i = rec(be.inputs), o = rec(be.outputs)
  const monthly = numOf(i.monthly_contribution_krw), rate = numOf(o.annual_rate_pct ?? i.annual_rate_pct), keepInterest = numOf(o.keep_interest_krw)
  const maturity = list.find(c => {
    const ci = rec(c.inputs), co = rec(c.outputs)
    return c.tool === 'calculate_savings_maturity' && monthly !== null && numOf(ci.monthly_contribution_krw) === monthly
      && numOf(ci.annual_rate_pct) === rate && numOf(co.gross_interest_krw) === keepInterest
  })
  return {
    monthly, currentRate: rate, remainingMonths: numOf(o.remaining_months), keepInterest,
    keepMaturity: maturity ? numOf(rec(maturity.outputs).gross_maturity_krw) : null,
    termMonths: maturity ? numOf(rec(maturity.inputs).term_months) : null,
    refund: numOf(o.refund_krw), breakEven: numOf(o.break_even_rate_pct)!, valueKind: be.value_kind,
  }
}

/** 기존 계약 유지·해지 상담에서 입력 조건 칩이 새 저축 계획처럼 보이지 않게 이름을 바꾼다.
 *  값이 손익분기 계산의 기존 계약 값과 같을 때만 바꾼다. */
export function contractSummaryLabel(field: string, value: unknown, label: string, dashboard: unknown): string {
  const calcs = rec(dashboard).calculations
  const d = contractDecision(Array.isArray(calcs) ? calcs : [])
  if (!d) return label
  if (field === 'monthly_contribution_krw' && d.monthly !== null && numOf(value) === d.monthly) return '기존 계약 월 납입액'
  if (field === 'term_months' && d.termMonths !== null && numOf(value) === d.termMonths) return '기존 계약 기간'
  return label
}

/** 도구·입력·결과가 모두 같은 계산은 하나로 합치고, 나온 시나리오를 모은다. */
export function dedupeCalculations<T extends { calc: unknown }>(groups: T[]): { group: T; scenarioIds: unknown[] }[] {
  const out: { key: string; group: T; scenarioIds: unknown[] }[] = []
  for (const g of groups) {
    const c = rec(g.calc)
    const key = JSON.stringify([c.tool, c.inputs ?? null, c.outputs ?? null])
    const hit = out.find(o => o.key === key)
    if (hit) { if (!hit.scenarioIds.includes(c.scenario_id ?? null)) hit.scenarioIds.push(c.scenario_id ?? null) }
    else out.push({ key, group: g, scenarioIds: [c.scenario_id ?? null] })
  }
  return out.map(({ group, scenarioIds }) => ({ group, scenarioIds }))
}
