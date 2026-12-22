import type { InfoCategory, InfoItem } from './mock'
import { infoItems } from './mock'
import type { MatchRow } from './match'
import { obj, rows, safeUrl, str, policyCardDetails, type Obj } from '../components/consultationView'

// 상담 결과 카드 → 상품·정책 상세 페이지(/info/:id) 연결
// 카드의 candidate_id는 data/processed의 product_id·policy_id와 같다.
// 정보 목록(infoItems)에 있으면 그 페이지로, 없으면 카드에 담긴 내용으로 같은 상세 화면을 만든다.

const KEY = 'finpath:card-info.v1'
const MAX = 60

export type CardInfo = { item: InfoItem; match: MatchRow[] }

export const cardInfoId = (card: Obj) => str(obj(card.ref).candidate_id).trim()
export const detailPath = (id: string) => `/info/${encodeURIComponent(id)}`

function categoryOf(card: Obj, id: string): InfoCategory {
  if (card.agent === 'policy') return 'policy'
  const hint = `${id} ${str(obj(card.key_attributes).product_type)} ${(Array.isArray(card.evidence_refs) ? card.evidence_refs : []).join(' ')}`
  if (/deposit|예금/.test(hint)) return 'deposit'
  if (/rent|loan|대출/.test(hint)) return 'loan'
  return 'saving'
}

const pct = (v: unknown) => {
  const n = obj(v).value
  return typeof n === 'number' && Number.isFinite(n) ? `연 ${n}%` : ''
}
const krw = (v: unknown) => {
  const n = obj(v).value
  return typeof n === 'number' && Number.isFinite(n) ? `${n.toLocaleString('ko-KR')}원` : ''
}

const statusToMatch: Record<string, MatchRow['m']> = {
  satisfied: 'ok', met: 'ok', eligible: 'ok', no_restriction: 'ok',
  needs_check: 'check', ambiguous: 'check', source_unresolved: 'check', disclosed: 'check',
  not_satisfied: 'fail', not_met: 'fail', ineligible: 'fail',
}

export function cardToInfo(card: Obj): CardInfo | null {
  const id = cardInfoId(card)
  const name = str(card.name).trim()
  if (!id || !name) return null
  const category = categoryOf(card, id)
  const attrs = obj(card.key_attributes)
  const conds = rows(obj(card.condition_assessment).conditions)
  const conditions: InfoItem['conditions'] = []
  const add = (label: string, value: string) => { if (value && !conditions.some((c) => c.label === label)) conditions.push({ label, value }) }
  const asOf = str(card.as_of)
  let summary = str(card.summary_reason)
  let status: InfoItem['status']

  if (category === 'policy') {
    const p = policyCardDetails(card)
    summary = p.support || p.policyDescription || summary
    add('지원내용', p.support)
    add('연령', p.age)
    add('소득', p.income)
    add('신청기간', p.applicationPeriod)
    add('신청방법', p.applicationMethod)
    const end = str(attrs.application_end_date)
    if (/^\d{4}-\d{2}-\d{2}$/.test(end)) status = end < new Date().toISOString().slice(0, 10) ? '마감' : '모집중'
  } else {
    const options = rows(attrs.rate_options)
    const first = options[0] || {}
    const term = obj(first.term_months).value
    const termText = typeof term === 'number' ? ` (${term}개월)` : ''
    if (category === 'loan') add('금리', [pct(first.min_rate), pct(first.max_rate)].filter(Boolean).join(' ~ ') || pct(first.average_rate))
    else add(`기본금리${termText}`, pct(first.base_rate))
    if (options.length > 1) {
      add('기간별 기본금리', options.map((o) => {
        const t = obj(o.term_months).value
        const b = obj(o.base_rate).value
        return typeof t === 'number' && typeof b === 'number' ? `${t}개월 ${b}%` : ''
      }).filter(Boolean).join(' · '))
    }
    add('월 납입한도', krw(attrs.monthly_limit_krw))
    add('예치 한도', krw(attrs.principal_limit_krw))
  }

  for (const c of conds) {
    const text = str(c.source_text).trim()
    if (!text || /^[YN]$/i.test(text)) continue
    const field = str(c.field)
    const label = field === 'special_condition' ? '우대조건' : field === 'eligible_member' ? '가입대상' : str(c.label) || field
    add(label, text)
  }

  const url = safeUrl(card.application_url) || safeUrl(card.official_url) || (category === 'policy' ? 'https://www.youthcenter.go.kr' : 'https://finlife.fss.or.kr')
  const item: InfoItem = {
    id, category, name,
    provider: str(card.institution_name) || (category === 'policy' ? '운영기관 확인 필요' : '금융기관 확인 필요'),
    summary,
    tags: [],
    highlight: '',
    conditions,
    cautions: [
      '상담 결과에 담긴 정보로 만든 화면이에요. 최신 내용은 공식 출처에서 확인하세요.',
      ...(str(obj(card.condition_assessment).note) ? [str(obj(card.condition_assessment).note)] : []),
    ],
    source: {
      name: category === 'policy' ? '온통청년' : '금융감독원 금융상품한눈에',
      url,
      doc: category === 'policy' ? `정책 ID ${id}` : `상품 ID ${id}`,
    },
    baseDate: str(attrs.source_updated_on) || asOf || '확인 필요',
    collectedAt: asOf,
    freshness: 'unknown',
    status,
  }
  const match: MatchRow[] = category === 'policy'
    ? conds.filter((c) => str(c.label) || str(c.field)).map((c) => ({
      label: str(c.label) || str(c.field),
      m: statusToMatch[str(c.status)] ?? 'unknown',
      note: str(c.source_text).slice(0, 40),
    }))
    : []
  return { item, match }
}

function readAll(): Record<string, CardInfo> {
  try { return JSON.parse(localStorage.getItem(KEY) || '{}') || {} } catch { return {} }
}

/** 카드 내용을 저장하고 상세 페이지 주소를 돌려준다. 정보 목록에 있는 항목이면 저장 없이 그 주소. */
export function rememberCard(card: Obj): string | null {
  const id = cardInfoId(card)
  if (!id) return null
  if (infoItems.some((i) => i.id === id)) return detailPath(id)
  const info = cardToInfo(card)
  if (!info) return null
  try {
    const all = readAll()
    delete all[id]
    all[id] = info
    const keys = Object.keys(all)
    for (const k of keys.slice(0, Math.max(0, keys.length - MAX))) delete all[k]
    localStorage.setItem(KEY, JSON.stringify(all))
  } catch { /* 저장 실패해도 이번 이동은 state로 처리 */ }
  return detailPath(id)
}

export function loadCardInfo(id: string): CardInfo | null {
  return readAll()[id] ?? null
}
