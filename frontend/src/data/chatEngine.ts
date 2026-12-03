// 상담 응답 목업 엔진. 실제로는 POST /api/chat (SSE 스트리밍)으로 Supervisor → 전문 Agent 결과를 받습니다.
// 상품·정책 이름, 금리, 자격조건 판정은 실데이터(real.gen.ts)에서 가져오고, 문장 생성만 규칙 기반입니다.
import { heldProducts, type InfoItem, type Profile } from './mock'
import { compareHeld, projection } from './calc'
import { byCategory, findItem, matchPolicy, policiesFor, sourceOf, summarize, type MatchRow } from './match'
import type { GEdge, GNode, Match } from '../components/ui'

export type AgentName = 'Supervisor' | 'Profile' | 'Memory' | 'Product' | 'Policy' | 'Fund' | 'Guardrail'

export type Strategy = {
  id: string
  title: string
  tagline: string
  combo: string[]
  monthly: { label: string; amount: number }[]
  expected: string
  achieve: number
  rate: number
  conditions: { label: string; m: Match }[]
  cautions: string[]
  sources: { name: string; doc: string; url: string; baseDate: string }[]
  graph: { columns: GNode[][]; edges: GEdge[] }
}

export type Block =
  | { type: 'profileExtract'; fields: { key: keyof Profile; label: string; value: string | number; unit?: string }[] }
  | { type: 'strategies'; items: Strategy[] }
  | { type: 'eligibility'; title: string; rows: { name: string; items: { label: string; m: Match; note?: string }[]; source: Strategy['sources'][number] }[] }
  | { type: 'notice'; tone: 'info' | 'warn' | 'danger' | 'ok'; text: string }
  | { type: 'sources'; items: Strategy['sources'] }
  | { type: 'graph'; graph: Strategy['graph'] }
  | { type: 'actions'; items: { label: string; to: string; primary?: boolean }[] }
  | { type: 'compare'; head?: [string, string]; rows: { label: string; before: string; after: string }[] }

export type Reply = { agents: AgentName[]; text: string; blocks: Block[]; plan: string; intent: string }

// ---- 실데이터에서 고른 대표 상품·정책 --------------------------------------------
const savings = byCategory('saving')
const bankSaving = savings.find((i) => i.tags.includes('은행')) ?? savings[0]
const sbSaving = savings.find((i) => i.tags.includes('저축은행') && i.id !== bankSaving.id) ?? savings[1]
const deposit = byCategory('deposit')[0]
const loans = byCategory('loan')
const loan = loans.find((i) => i.name.includes('청년')) ?? loans[0]
const byName = (k: string) => findItem((i) => i.category === 'policy' && i.name.includes(k))
const P = {
  rent: byName('청년 월세 지원'),
  seed: byName('씨앗펀드'),
  younTech: byName('영테크'),
  guarantee: byName('전월세 대출보증'),
  doyak: byName('도약계좌'),
}

/** "최고 연 7% (12개월)" → 7 */
const maxRate = (i: InfoItem) => Number(i.conditions.find((c) => c.label.startsWith('최고금리'))?.value.match(/[\d.]+/)?.[0] ?? 0)
const baseRate = (i: InfoItem) => Number(i.conditions.find((c) => c.label.startsWith('기본금리'))?.value.match(/[\d.]+/)?.[0] ?? 0)
const short = (s: string) => s.replace(/^2026\s*/, '').replace(/\s*\(.*\)$/, '')
const man = (n: number) => Math.round(n / 10_000).toLocaleString() + '만원'

function rowsOf(item: InfoItem | undefined, p: Profile): (MatchRow & { label: string })[] {
  if (!item) return []
  return matchPolicy(item.id, p).map((r) => ({ ...r, label: `${short(item.name)} · ${r.label}` }))
}

function graphFor(p: Profile, goal: string, items: (InfoItem | undefined)[]): Strategy['graph'] {
  const list = items.filter(Boolean) as InfoItem[]
  const nodeType = (i: InfoItem): GNode['type'] => (i.category === 'policy' ? 'policy' : i.category === 'loan' ? 'housing' : 'product')
  const conds = list.slice(0, 2).map((i, k) => {
    const r = i.category === 'policy' ? matchPolicy(i.id, p)[0] : { label: i.conditions[0]?.value ?? '' }
    return { id: 'c' + k, label: r.label.slice(0, 14), type: 'cond' as const, from: i.id }
  })
  return {
    columns: [
      [{ id: 'u', label: '나', type: 'user' }],
      [{ id: 'g', label: goal, type: 'goal' }],
      list.slice(0, 3).map((i) => ({ id: i.id, label: short(i.name).slice(0, 14), type: nodeType(i) })),
      conds.map(({ id, label, type }) => ({ id, label, type })),
      [{ id: 'd1', label: '금융상품한눈에', type: 'doc' }, { id: 'd2', label: '온통청년', type: 'doc' }],
    ],
    edges: [
      { from: 'u', to: 'g', label: 'HAS_GOAL' },
      ...list.slice(0, 3).map((i) => ({ from: 'g', to: i.id, label: i.category === 'policy' ? 'SUPPORTED_BY' : 'RECOMMENDS' })),
      ...conds.map((c) => ({ from: c.from, to: c.id, label: 'REQUIRES' })),
      ...conds.map((c, k) => ({ from: c.id, to: list[k].category === 'policy' ? 'd2' : 'd1', label: 'SUPPORTED_BY' })),
    ],
  }
}

function expect(p: Profile, monthly: number, rate: number, months = 24) {
  const series = projection(p.savings, monthly, months, rate)
  const end = series[series.length - 1].balance
  return { text: `${months}개월 후 약 ${Math.round(end / 10_000).toLocaleString()}만원`, end }
}

export function strategiesFor(p: Profile): Strategy[] {
  if (!Number.isFinite(p.monthlySavable) || !Number.isFinite(p.savings) || !Number.isFinite(p.age) || !p.region) return []
  const m = p.monthlySavable
  const goal = 20_000_000
  const r1 = baseRate(bankSaving)
  const r2 = (maxRate(bankSaving) + maxRate(sbSaving)) / 2
  const e1 = expect(p, m, r1)
  const e2 = expect(p, m, r2)
  const c1 = [...rowsOf(P.seed, p), ...rowsOf(P.guarantee, p)]
  const c2 = [{ label: `${short(bankSaving.name)} · 우대조건 충족`, m: 'check' as Match }, ...rowsOf(P.younTech, p)]
  const c3 = [...rowsOf(P.guarantee, p), ...rowsOf(P.rent, p), { label: `${short(loan.name)} · 대출 심사`, m: 'check' as Match }]
  return [
    {
      id: 's1', title: '안정형 독립 준비', tagline: '은행 적금(기본금리) + 서울 주거정책',
      combo: [short(bankSaving.name), P.seed ? short(P.seed.name) : '', P.guarantee ? short(P.guarantee.name) : ''].filter(Boolean),
      monthly: [{ label: `${short(bankSaving.name)} (${bankSaving.provider})`, amount: Math.round(m * 0.7 / 10000) * 10000 }, { label: '비상금 (정기예금 예치)', amount: Math.round(m * 0.3 / 10000) * 10000 }],
      expected: e1.text, achieve: Math.min(100, Math.round(e1.end / goal * 100)), rate: r1,
      conditions: c1,
      cautions: [`기본금리 연 ${r1}%만 적용해 보수적으로 계산했어요.`, '정책 지원 금액은 선정 결과에 따라 달라져요.'],
      sources: [bankSaving, P.seed, P.guarantee].filter(Boolean).map((i) => sourceOf(i!)), graph: graphFor(p, '2년 뒤 독립', [bankSaving, P.seed, P.guarantee]),
    },
    {
      id: 's2', title: '저축 강화형', tagline: '고금리 적금 2개 분산 + 재무상담',
      combo: [short(bankSaving.name), short(sbSaving.name), P.younTech ? short(P.younTech.name) : ''].filter(Boolean),
      monthly: [{ label: `${short(bankSaving.name)} (${bankSaving.provider})`, amount: Math.round(m * 0.5 / 10000) * 10000 }, { label: `${short(sbSaving.name)} (${sbSaving.provider})`, amount: Math.round(m * 0.5 / 10000) * 10000 }],
      expected: e2.text, achieve: Math.min(100, Math.round(e2.end / goal * 100)), rate: r2,
      conditions: c2,
      cautions: ['최고금리는 우대조건을 모두 충족해야 적용돼요. 월 납입 한도도 상품 공시에서 확인하세요.', '저축은행 상품은 예금자보호 한도를 확인하세요.'],
      sources: [bankSaving, sbSaving, P.younTech].filter(Boolean).map((i) => sourceOf(i!)), graph: graphFor(p, '저축 강화', [bankSaving, sbSaving, P.younTech]),
    },
    {
      id: 's3', title: '주거 우선형', tagline: '전세대출 + 대출보증 + 월세 지원 비교',
      combo: [short(loan.name), P.guarantee ? short(P.guarantee.name) : '', P.rent ? short(P.rent.name) : ''].filter(Boolean),
      monthly: [{ label: '보증금 마련 적금', amount: Math.round(m * 0.7 / 10000) * 10000 }, { label: '비상금', amount: Math.round(m * 0.3 / 10000) * 10000 }],
      expected: `전세대출 ${loan.highlight}`, achieve: summarize(c3) === 'fail' ? 60 : 80, rate: r1,
      conditions: c3,
      cautions: ['대출 금리·한도는 금융회사 심사로 확정되며, 여기서는 승인 여부를 판단하지 않아요.'],
      sources: [loan, P.guarantee, P.rent].filter(Boolean).map((i) => sourceOf(i!)), graph: graphFor(p, '전세 독립', [loan, P.guarantee, P.rent]),
    },
  ]
}

function heldSummary() {
  const h = heldProducts[0]
  const r = compareHeld({ ...h, newRate: baseRate(bankSaving), horizon: 24 })
  return r.map((x) => `${x.name} → 약 ${Math.round(x.total / 10_000).toLocaleString()}만원`).join(' · ')
}

const has = (t: string, ...k: string[]) => k.some((x) => t.includes(x))

export function parseProfile(text: string, base: Profile) {
  const num = (re: RegExp) => {
    const m = text.match(re)
    if (!m) return undefined
    const v = parseFloat(m[1].replace(/,/g, ''))
    return /억/.test(m[0]) ? v * 100_000_000 : v * 10_000
  }
  return {
    ...base,
    monthlyIncome: num(/(?:월급|소득|월\s*수입)[^\d]{0,6}([\d,.]+)\s*만/) ?? base.monthlyIncome,
    monthlyExpense: num(/(?:지출|생활비|쓰는)[^\d]{0,6}([\d,.]+)\s*만/) ?? base.monthlyExpense,
    monthlySavable: num(/(?:저축|모으)[^\d]{0,6}([\d,.]+)\s*만/) ?? base.monthlySavable,
    savings: num(/(?:모아둔|모은|저축액|현재)[^\d]{0,6}([\d,.]+)\s*만/) ?? base.savings,
    region: (text.match(/(서울|경기|인천|부산|대구|대전|광주|울산|세종)[^\s,.]*/)?.[0]) ?? base.region,
  }
}

const eligRow = (i: InfoItem, p: Profile) => ({ name: i.name, source: sourceOf(i), items: matchPolicy(i.id, p) })

export function respond(input: string, ctx: { profile: Profile; profileConfirmedInChat: boolean; turn: number }): Reply {
  const t = input.replace(/\s+/g, ' ')
  const p = ctx.profile

  if (has(t, '확정', '무조건', '100%', '보장')) {
    return {
      intent: 'guardrail', plan: 'Guardrail → Policy', agents: ['Supervisor', 'Guardrail', 'Policy'],
      text: '가입·대출·정책 신청의 승인 여부를 확정해서 말씀드릴 수는 없어요. 대신 공식 자격조건과 비교해 충족·불충족·추가 확인이 필요한 항목으로 정리해 드릴게요. 최종 판단은 해당 기관의 심사를 통해 확인해 주세요.',
      blocks: [{ type: 'notice', tone: 'warn', text: '‘승인 확정’, ‘가입 가능 확정’ 같은 표현은 제공하지 않아요 (FR-019). 공식기관 확인이 필요합니다.' }, { type: 'actions', items: [{ label: '청년정책 자격 비교 보기', to: '?q=청년정책 신청 가능한지 알려줘' }] }],
    }
  }

  if (has(t, '바뀌', '올랐', '변경', '늘었', '줄었') && /\d/.test(t)) {
    const next = parseProfile(t, p)
    return {
      intent: 'profile_update', plan: 'Memory → Profile → (재분석 대기)', agents: ['Supervisor', 'Memory', 'Profile'],
      text: '저장된 프로필과 비교했어요. 바뀐 내용이 맞다면 확인을 눌러 주세요. 확인 후 추천을 다시 계산할게요.',
      blocks: [
        { type: 'compare', rows: [
          { label: '월 소득', before: p.monthlyIncome.toLocaleString() + '원', after: next.monthlyIncome.toLocaleString() + '원' },
          { label: '월 저축 가능액', before: p.monthlySavable.toLocaleString() + '원', after: next.monthlySavable.toLocaleString() + '원' },
        ] },
        { type: 'profileExtract', fields: [
          { key: 'monthlyIncome', label: '월 소득', value: next.monthlyIncome, unit: '원' },
          { key: 'monthlySavable', label: '월 저축 가능액', value: next.monthlySavable, unit: '원' },
        ] },
      ],
    }
  }

  if (!ctx.profileConfirmedInChat && (ctx.turn === 0 || has(t, '월급', '소득', '만원', '독립', '모으')) && !has(t, '금리', '비교', '정책', '전세', '대출')) {
    const x = parseProfile(t, p)
    return {
      intent: 'profile_extract', plan: 'Profile (추출) → 사용자 확인 → Product · Policy · Fund', agents: ['Supervisor', 'Memory', 'Profile'],
      text: '입력해 주신 내용으로 금융 프로필을 추출했어요. 맞는지 확인해 주세요. 확인한 정보만 저장돼요.',
      blocks: [{ type: 'profileExtract', fields: [
        { key: 'monthlyIncome', label: '월 소득', value: x.monthlyIncome, unit: '원' },
        { key: 'monthlyExpense', label: '월 지출', value: x.monthlyExpense, unit: '원' },
        { key: 'savings', label: '현재 저축액', value: x.savings, unit: '원' },
        { key: 'monthlySavable', label: '월 저축 가능액', value: x.monthlySavable, unit: '원' },
        { key: 'region', label: '지역', value: x.region },
        { key: 'employment', label: '재직 여부', value: x.employment },
      ] }],
    }
  }

  if (has(t, '전세', '보증', '대출', '주거', '월세')) {
    const top = loans.slice(0, 3).map((l) => `${l.provider} ${short(l.name)} ${l.highlight}`).join(' · ')
    return {
      intent: 'housing', plan: 'Product(전세대출) → Policy(주거지원) → 통합', agents: ['Supervisor', 'Memory', 'Product', 'Policy'],
      text: `만 ${p.age}세 · ${p.region} 기준으로 전세대출 금리와 주거 지원 정책 조건을 비교했어요. 대출·보증 승인 여부는 기관 심사로 확정되기 때문에, 아래는 조건 충족 여부만 안내드려요.`,
      blocks: [
        { type: 'notice', tone: 'info', text: `전세자금대출 최저금리 순 (${deposit.source.doc}): ${top}` },
        { type: 'eligibility', title: '주거 지원 정책 조건 비교', rows: [P.guarantee, P.rent, P.seed].filter(Boolean).map((i) => eligRow(i!, p)) },
        { type: 'graph', graph: graphFor(p, '전세 독립', [loan, P.guarantee, P.rent]) },
        { type: 'actions', items: [{ label: '체크리스트 보기', to: '/checklist' }, { label: '전세대출 정보 보기', to: '/info?cat=loan' }, { label: '보증금 마련 시뮬레이션', to: '/simulation', primary: true }] },
      ],
    }
  }

  if (has(t, '금리', '적금', '예금') && !has(t, '해지', '교체', '갈아', '기존')) {
    const list = (has(t, '예금') && !has(t, '적금') ? byCategory('deposit') : savings).slice(0, 4)
    return {
      intent: 'product', plan: 'Product → 금리 정렬', agents: ['Supervisor', 'Product'],
      text: `12개월 기준 최고금리가 높은 순서로 정리했어요 (${list[0].source.doc}). 최고금리는 우대조건을 모두 충족했을 때 기준이니 기본금리도 함께 보세요.`,
      blocks: [
        { type: 'compare', head: ['기본금리', '최고금리'], rows: list.map((i) => ({ label: `${i.provider} · ${short(i.name)}`, before: `연 ${baseRate(i)}%`, after: `연 ${maxRate(i)}%` })) },
        { type: 'sources', items: list.slice(0, 2).map(sourceOf) },
        { type: 'actions', items: [{ label: '상품 정보 더 보기', to: `/info?cat=${has(t, '예금') && !has(t, '적금') ? 'deposit' : 'saving'}` }, { label: '이 금리로 시뮬레이션', to: '/simulation', primary: true }] },
      ],
    }
  }

  if (has(t, '정책', '도약', '내일저축', '청년', '자격', '신청')) {
    const fit = policiesFor(p).slice(0, 3)
    const blocks: Block[] = []
    if (has(t, '도약') && P.doyak) {
      blocks.push({ type: 'notice', tone: 'warn', text: `청년도약계좌는 ${P.doyak.conditions.find((c) => c.label === '신청기간')?.value} 신청기간이 끝났고, 비과세 혜택 일몰로 신규 가입이 중단됐어요 (온통청년 기준). 대신 지금 신청 가능한 정책을 찾아봤어요.` })
    }
    blocks.push(
      { type: 'eligibility', title: '지금 신청 가능한 청년정책 (내 조건 비교)', rows: fit.map((i) => eligRow(i, p)) },
      { type: 'actions', items: [{ label: '신청 체크리스트', to: '/checklist', primary: true }, { label: '정책 정보 더 보기', to: '/info?cat=policy' }] },
    )
    return {
      intent: 'policy', plan: 'Policy → 자격조건 비교', agents: ['Supervisor', 'Memory', 'Policy'],
      text: `만 ${p.age}세 · ${p.region} 기준으로 모집중·상시 정책의 자격조건을 비교했어요. 신청 가능 여부를 확정하는 것이 아니라, 조건별로 충족·불충족·추가 확인이 필요한 항목을 구분했어요.`,
      blocks,
    }
  }

  if (has(t, '해지', '교체', '갈아', '기존 적금', '유지')) {
    return {
      intent: 'held_compare', plan: 'Memory(가입상품) → Product → Fund(시나리오)', agents: ['Supervisor', 'Memory', 'Product', 'Fund'],
      text: `가입 중인 ‘${heldProducts[0].name}(월 ${man(heldProducts[0].monthly)}, 연 ${heldProducts[0].rate}%, ${heldProducts[0].paidMonths}/${heldProducts[0].termMonths}회 납입)’을 ${bankSaving.provider} ${short(bankSaving.name)}(기본 연 ${baseRate(bankSaving)}%)과 24개월 기준으로 비교했어요.`,
      blocks: [
        { type: 'notice', tone: 'info', text: heldSummary() + ' (세전, 중도해지 이율은 입력값 기준)' },
        { type: 'actions', items: [{ label: '시나리오 자세히 비교', to: '/simulation?tab=held', primary: true }] },
      ],
    }
  }

  return {
    intent: 'recommend', plan: 'Product ∥ Policy ∥ Fund → 통합 (최대 3개)', agents: ['Supervisor', 'Memory', 'Product', 'Policy', 'Fund'],
    text: `확인된 프로필(월 저축 가능액 ${Math.round(p.monthlySavable / 10_000)}만원, 현재 저축액 ${Math.round(p.savings / 10_000)}만원)과 ‘2년 뒤 독립’ 목표를 기준으로 적금, 청년정책, 전세대출을 조합한 전략 3가지를 찾았어요. 목표까지 남은 금액은 ${Math.round((20_000_000 - p.savings) / 10_000).toLocaleString()}만원이에요.`,
    blocks: [{ type: 'strategies', items: strategiesFor(p) }, { type: 'notice', tone: 'info', text: '시뮬레이션은 원하실 때만 실행되고, 결과는 동의하시기 전까지 프로필에 저장되지 않아요.' }],
  }
}
