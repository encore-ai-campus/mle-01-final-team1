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
