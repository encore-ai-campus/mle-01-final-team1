// 사용자 데이터(프로필·목표·가입상품·상담 이력)는 백엔드 연동 전까지 쓰는 목업입니다.
// 금융상품·청년정책은 실데이터(real.gen.ts)를 사용합니다.
import { DATA_INFO } from './real.gen'

export type Profile = {
  monthlyIncome: number
  monthlyExpense: number
  assets: number
  debt: number
  savings: number
  monthlySavable: number
  region: string
  employment: '재직 중' | '미재직' | '구직 중'
  age: number
  householdSize: number
}

export type Goal = {
  id: string
  name: string
  kind: '독립 자금' | '비상금' | '주거 마련' | '저축'
  target: number
  current: number
  months: number
  startedAt: string
  priority: number
  targetDate?: string | null
  targetDatePrecision?: 'year' | 'month' | 'day' | null
  consultationPlanRef?: string | null
}

export type HeldProduct = {
  id: string
  name: string
  bank: string
  type: '적금' | '예금'
  monthly: number
  rate: number
  joinedAt: string
  termMonths: number
  paidMonths: number
  earlyRate: number
}

export type InfoCategory = 'deposit' | 'saving' | 'loan' | 'policy'

export type InfoItem = {
  id: string
  category: InfoCategory
  name: string
  provider: string
  summary: string
  tags: string[]
  highlight: string
  conditions: { label: string; value: string }[]
  cautions: string[]
  source: { name: string; url: string; doc: string }
  baseDate: string
  collectedAt: string
  freshness: 'ok' | 'stale' | 'unknown'
  status?: '모집중' | '상시' | '마감'
}

// 금융상품·청년정책 정보는 data/processed 에서 생성한 실데이터 (scripts/build_real_data.py)
export { infoItems, rateOptions, policyRules, realChecklist, DATA_INFO } from './real.gen'
export const DATA_VERSION = `${DATA_INFO.disclosureMonth.slice(0, 4)}.${DATA_INFO.disclosureMonth.slice(4)} 공시`

export const defaultProfile: Profile = {
  monthlyIncome: 2_800_000,
  monthlyExpense: 1_500_000,
  assets: 12_000_000,
  debt: 0,
  savings: 8_000_000,
  monthlySavable: 1_200_000,
  region: '서울특별시 마포구',
  employment: '재직 중',
  age: 27,
  householdSize: 1,
}

export const emptyProfile: Profile = {
  monthlyIncome: Number.NaN,
  monthlyExpense: Number.NaN,
  assets: Number.NaN,
  debt: Number.NaN,
  savings: Number.NaN,
  monthlySavable: Number.NaN,
  region: '',
  employment: '' as Profile['employment'],
  age: Number.NaN,
  householdSize: Number.NaN,
}

export const defaultGoals: Goal[] = [
  { id: 'g1', name: '2년 뒤 독립', kind: '독립 자금', target: 20_000_000, current: 8_000_000, months: 24, startedAt: '2026-09-01', priority: 1 },
  { id: 'g2', name: '비상금 마련', kind: '비상금', target: 5_000_000, current: 3_500_000, months: 10, startedAt: '2026-06-01', priority: 2 },
]

export const heldProducts: HeldProduct[] = [
  { id: 'h1', name: '첫급여 자유적금', bank: 'A은행', type: '적금', monthly: 300_000, rate: 3.1, joinedAt: '2026-03-15', termMonths: 12, paidMonths: 8, earlyRate: 1.0 },
]

export type ChecklistGroup = {
  id: string
  title: string
  infoId: string
  deadline: string
  url: string
  items: { id: string; label: string; detail?: string; originalLabel?: string; edited?: boolean; kind: '자격' | '서류' | '절차'; done: boolean }[]
}

export const consultHistory = [
  { id: 'cs3', date: '2026-11-25', title: '독립 자금 2천만원 모으는 방법', agents: ['Profile', 'Product', 'Policy', 'Fund'] },
  { id: 'cs2', date: '2026-11-19', title: '서울 청년 월세 지원 신청 가능 여부', agents: ['Policy'] },
  { id: 'cs1', date: '2026-11-12', title: '기존 적금 유지 vs 갈아타기', agents: ['Product', 'Fund'] },
]
