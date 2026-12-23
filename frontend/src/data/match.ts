// 번들 데이터(real.gen.ts) 기반 조회 도우미. 랜딩·목업 상담(chatEngine)용이고, 정보 화면은 /api/catalog를 쓴다.
import type { Match } from '../components/ui'
import { matchPolicyRule, type MatchRow } from './policyRule'
import { infoItems, policyRules, type InfoCategory, type InfoItem, type Profile } from './mock'

export type { MatchRow }

export const matchPolicy = (id: string, p: Profile): MatchRow[] => matchPolicyRule(policyRules[id], p)

export const summarize = (rows: MatchRow[]): Match =>
  rows.some((r) => r.m === 'fail') ? 'fail' : rows.some((r) => r.m === 'check' || r.m === 'unknown') ? 'check' : 'ok'

export const byCategory = (c: InfoCategory) => infoItems.filter((i) => i.category === c)
export const findItem = (pred: (i: InfoItem) => boolean) => infoItems.find(pred)

/** 프로필 조건에 맞는(불충족 없는) 정책, 금융목표 관련도 순 */
export const policiesFor = (p: Profile) => byCategory('policy').filter((i) => i.status !== '마감' && summarize(matchPolicy(i.id, p)) !== 'fail')

export const sourceOf = (i: InfoItem) => ({ name: i.source.name, doc: `${i.name} · ${i.source.doc}`, url: i.source.url, baseDate: i.baseDate })
