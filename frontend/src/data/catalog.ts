// 금융상품·청년정책 조회 API(/api/catalog) 요청·응답 변환. 데이터는 백엔드가 Neo4j 그래프에서 읽어 온다.
import type { Match } from '../components/ui'
import type { InfoCategory, InfoItem } from './mock'
import type { PolicyRule, RateOption } from './real.gen'

export type CatalogTab = 'all' | InfoCategory
export type CatalogCounts = Record<CatalogTab, number>

export type CatalogQuery = { category: CatalogTab; q: string; openOnly: boolean; page: number; size: number }

export type CatalogPage = {
  items: InfoItem[]
  total: number
  page: number
  size: number
  counts: CatalogCounts
  asOf: string
  disclosure: string
}

/** 정책 조건 ↔ 내 프로필 비교 한 줄 (서버 판정, 참고용) */
export type MatchRow = { label: string; m: Match; note?: string }

export type CatalogDetail = {
  item: InfoItem
  rateOptions: RateOption[]
  policyRule: PolicyRule | null
  eligibility: MatchRow[] | null
  related: InfoItem[]
}

const TABS: CatalogTab[] = ['all', 'saving', 'deposit', 'loan', 'policy']

export function catalogSearchParams({ category, q, openOnly, page, size }: CatalogQuery): string {
  const params = new URLSearchParams({ page: String(page), size: String(size) })
  if (category !== 'all') params.set('category', category)
  const query = q.trim().slice(0, 100)
  if (query) params.set('q', query)
  if (openOnly) params.set('open_only', 'true')
  return params.toString()
}

const list = <T>(value: unknown): T[] => (Array.isArray(value) ? (value as T[]) : [])
const num = (value: unknown, fallback = 0) => (typeof value === 'number' && Number.isFinite(value) ? value : fallback)

export function parseCatalogPage(data: any): CatalogPage {
  const counts = Object.fromEntries(TABS.map((t) => [t, num(data?.counts?.[t])])) as CatalogCounts
  return {
    items: list<InfoItem>(data?.items),
    total: num(data?.total),
    page: num(data?.page, 1),
    size: num(data?.size, 12),
    counts,
    asOf: typeof data?.as_of === 'string' ? data.as_of : '',
    disclosure: typeof data?.disclosure === 'string' ? data.disclosure : '',
  }
}

export function parseCatalogDetail(data: any): CatalogDetail {
  if (!data?.item?.id) throw new Error('서버 응답 형식 오류')
  return {
    item: data.item as InfoItem,
    rateOptions: list<RateOption>(data.rate_options),
    policyRule: data.policy_rule ?? null,
    eligibility: Array.isArray(data.eligibility) ? data.eligibility : null,
    related: list<InfoItem>(data.related),
  }
}

/** 상담 카드 ID(`product:…`, `policy:…`)를 그래프 ID로 바꾼다. 정보 목록 ID는 그대로 둔다. */
export const catalogItemId = (id: string) => id.trim().replace(/^(product|policy):/, '')

export const parseRateOptions = (data: any): RateOption[] => list<RateOption>(data?.options)

/** 상세 상단의 기간별 금리: 단리 옵션이 있으면 단리만, 없으면 복리 옵션을 기간순으로. */
export function termRates(options: RateOption[]): RateOption[] {
  const simple = options.filter((o) => !o.compound)
  return [...(simple.length ? simple : options)].sort((a, b) => a.term - b.term)
}

/** 페이지 번호 창: 현재 페이지 주변 몇 개와 처음·끝만 보여 준다. 0은 생략(…) 자리. */
export function pagerWindow(page: number, pages: number, around = 2): number[] {
  if (pages <= 1) return [1]
  const keep = new Set([1, pages])
  for (let p = page - around; p <= page + around; p++) if (p >= 1 && p <= pages) keep.add(p)
  const sorted = [...keep].sort((a, b) => a - b)
  const out: number[] = []
  sorted.forEach((p, k) => {
    const gap = k > 0 ? p - sorted[k - 1] : 1
    if (gap === 2) out.push(p - 1)  // 한 칸만 빠지면 생략 대신 번호를 보여 준다
    else if (gap > 2) out.push(0)
    out.push(p)
  })
  return out
}
