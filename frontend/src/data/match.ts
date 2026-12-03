// 프로필 ↔ 청년정책 조건 비교 (실데이터 policyRules 기반)
// TODO(API): 백엔드 Policy Agent의 조건 판정 결과(POST /api/eligibility)로 교체
import type { Match } from '../components/ui'
import { infoItems, policyRules, rateOptions, type InfoCategory, type InfoItem, type Profile } from './mock'
import type { RateOption } from './real.gen'

const SIDO_CODE: [RegExp, string][] = [
  [/^서울/, '11'], [/^부산/, '26'], [/^대구/, '27'], [/^인천/, '28'], [/^광주/, '29'], [/^대전/, '30'], [/^울산/, '31'],
  [/^세종/, '36'], [/^경기/, '41'], [/^강원/, '51'], [/^충청북|^충북/, '43'], [/^충청남|^충남/, '44'], [/^전북|^전라북/, '52'],
  [/^전라남|^전남/, '46'], [/^경상북|^경북/, '47'], [/^경상남|^경남/, '48'], [/^제주/, '50'],
]
const sidoOf = (region: string) => SIDO_CODE.find(([re]) => re.test(region))?.[1]

export type MatchRow = { label: string; m: Match; note?: string }

export function matchPolicy(id: string, p: Profile): MatchRow[] {
  const r = policyRules[id]
  if (!r) return [{ label: '자격 조건', m: 'unknown', note: '조건 데이터 없음' }]
  const rows: MatchRow[] = []
  if (r.minAge != null && r.maxAge != null) {
    rows.push(Number.isFinite(p.age)
      ? { label: `만 ${r.minAge}~${r.maxAge}세`, m: p.age >= r.minAge && p.age <= r.maxAge ? 'ok' : 'fail', note: `만 ${p.age}세` }
      : { label: `만 ${r.minAge}~${r.maxAge}세`, m: 'unknown', note: '나이 정보 없음' })
  }
  const code = sidoOf(p.region)
  const sameSido = code === '51' || code === '52' ? r.sidos.some((s) => s === code || s === (code === '51' ? '42' : '45')) : !!code && r.sidos.includes(code)
  rows.push(r.nationwide
    ? { label: '거주지역 전국', m: 'ok' }
    : { label: '거주지역', m: code ? (sameSido ? 'ok' : 'fail') : 'unknown', ...(p.region ? { note: p.region } : { note: '지역 정보 없음' }) })
  if (r.incomeLimited) rows.push({ label: '소득 기준', m: 'check', note: '가구·소득 증빙 필요' })
  return rows
}

export const summarize = (rows: MatchRow[]): Match =>
  rows.some((r) => r.m === 'fail') ? 'fail' : rows.some((r) => r.m === 'check' || r.m === 'unknown') ? 'check' : 'ok'

export const byCategory = (c: InfoCategory) => infoItems.filter((i) => i.category === c)
export const findItem = (pred: (i: InfoItem) => boolean) => infoItems.find(pred)

/** 프로필 조건에 맞는(불충족 없는) 정책, 금융목표 관련도 순 */
export const policiesFor = (p: Profile) => byCategory('policy').filter((i) => i.status !== '마감' && summarize(matchPolicy(i.id, p)) !== 'fail')

/** 적금 12개월 금리 옵션 (시뮬레이션 금리 불러오기용) */
export const savingRates12: RateOption[] = Object.values(
  rateOptions
    .filter((r) => r.kind === 'saving' && r.term === 12 && r.max != null)
    .reduce<Record<string, RateOption>>((acc, r) => {
      if (!acc[r.productId] || (r.max ?? 0) > (acc[r.productId].max ?? 0)) acc[r.productId] = r
      return acc
    }, {}),
).sort((a, b) => (b.max ?? 0) - (a.max ?? 0))

export const sourceOf = (i: InfoItem) => ({ name: i.source.name, doc: `${i.name} · ${i.source.doc}`, url: i.source.url, baseDate: i.baseDate })
