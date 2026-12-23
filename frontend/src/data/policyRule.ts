// 프로필 ↔ 청년정책 조건 비교. 조건(PolicyRule)은 /api/catalog 상세 응답이나 번들 데이터에서 온다.
// TODO(API): 백엔드 Policy Agent의 조건 판정 결과(POST /api/eligibility)로 교체
import type { Match } from '../components/ui'
import type { Profile } from './mock'
import type { PolicyRule } from './real.gen'

export type MatchRow = { label: string; m: Match; note?: string }

const SIDO_CODE: [RegExp, string][] = [
  [/^서울/, '11'], [/^부산/, '26'], [/^대구/, '27'], [/^인천/, '28'], [/^광주/, '29'], [/^대전/, '30'], [/^울산/, '31'],
  [/^세종/, '36'], [/^경기/, '41'], [/^강원/, '51'], [/^충청북|^충북/, '43'], [/^충청남|^충남/, '44'], [/^전북|^전라북/, '52'],
  [/^전라남|^전남/, '46'], [/^경상북|^경북/, '47'], [/^경상남|^경남/, '48'], [/^제주/, '50'],
]
// 개편 전후 코드가 섞여 있다: 강원 42→51, 전북 45→52, 광주·전남은 통합 코드 12로도 들어온다.
const SAME_SIDO: Record<string, string[]> = {
  '51': ['51', '42'], '52': ['52', '45'], '29': ['29', '46', '12'], '46': ['46', '29', '12'],
}

export const sidoOf = (region: string) => SIDO_CODE.find(([re]) => re.test(region.trim()))?.[1]

export function matchPolicyRule(r: PolicyRule | null | undefined, p: Profile): MatchRow[] {
  if (!r) return [{ label: '자격 조건', m: 'unknown', note: '조건 데이터 없음' }]
  const rows: MatchRow[] = []
  if (r.minAge != null && r.maxAge != null && r.maxAge > 0) {
    rows.push(Number.isFinite(p.age)
      ? { label: `만 ${r.minAge}~${r.maxAge}세`, m: p.age >= r.minAge && p.age <= r.maxAge ? 'ok' : 'fail', note: `만 ${p.age}세` }
      : { label: `만 ${r.minAge}~${r.maxAge}세`, m: 'unknown', note: '나이 정보 없음' })
  }
  const code = sidoOf(p.region || '')
  const sameSido = !!code && (SAME_SIDO[code] ?? [code]).some((c) => r.sidos.includes(c))
  rows.push(r.nationwide
    ? { label: '거주지역 전국', m: 'ok' }
    : { label: '거주지역', m: code ? (sameSido ? 'ok' : 'fail') : 'unknown', note: p.region || '지역 정보 없음' })
  if (r.incomeLimited) rows.push({ label: '소득 기준', m: 'check', note: '가구·소득 증빙 필요' })
  return rows
}
