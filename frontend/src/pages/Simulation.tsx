import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { Area, AreaChart, Bar, BarChart, CartesianGrid, Cell, Legend, ReferenceDot, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { ArrowLeft, Loader2, Save } from 'lucide-react'
import { monthsNeeded } from '../data/calc'
import { heldBlocker, heldRequest, remainingMonths } from '../data/heldComparison'
import { useSavingsSimulation } from '../api/useSavingsSimulation'
import { compareHeldSavings } from '../api/simulation'
import type { InterestType } from '../data/savingsSimulation'
import { errorText, fetchRateOptions } from '../api/catalog'
import { useApiRequest } from '../api/useApiRequest'
import type { RateOption } from '../data/real.gen'
import { man, pct, useStore, won } from '../store'
import { Modal, Notice, Progress, ScenarioTag } from '../components/ui'
import type { Goal, HeldProduct } from '../data/mock'
import { getSavedConsultationItems, type SavedItem } from '../api/savedConsultations'
import { goalPlanProjection, planSummary } from '../data/goalPlan'
import { hasChatSession } from '../chatSession'

// 저장된 상담 계획이 없을 때 시작 금리. 실제 상품 금리는 '금리 불러오기'에서 고른다.
const DEFAULT_RATE = 3

// SCR-002-03 시뮬레이션 + FR-015 유지·해지·교체 비교 / NFR-010 가정값 분리
export default function Simulation() {
  const { user } = useStore()
  const [params] = useSearchParams()
  const [tab, setTab] = useState<'goal' | 'held'>(params.get('tab') === 'held' ? 'held' : 'goal')
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1 className="page-title">시뮬레이션</h1>
          <p className="page-sub">로그인한 계정의 프로필·목표·가입상품을 기준으로 계산해요. 저장에 동의하기 전까지 DB에는 반영되지 않아요.</p>
        </div>
        <div className="row wrap">
          {hasChatSession(user?.id) && <Link to="/chat" className="btn"><ArrowLeft size={15} />상담으로 돌아가기</Link>}
          <div className="seg">
            <button className={tab === 'goal' ? 'on' : ''} onClick={() => setTab('goal')}>목표 달성</button>
            <button className={tab === 'held' ? 'on' : ''} onClick={() => setTab('held')}>유지·해지·교체 비교</button>
          </div>
        </div>
      </div>
      {tab === 'goal' ? <GoalSim goalId={params.get('goal')} /> : <HeldSim />}
    </div>
  )
}

function GoalSim({ goalId }: { goalId: string | null }) {
  const { goals, dataLoading, dataError } = useStore()
  const goal = (goalId ? goals.find(item => item.id === goalId) : null) ?? goals[0]
  const [savedPlan, setSavedPlan] = useState<SavedItem | null>(null)
  const [planLoading, setPlanLoading] = useState(false)
  const [planError, setPlanError] = useState(false)
  const linkedPlan = savedPlan?.id === goal?.consultationPlanRef ? savedPlan : null

  useEffect(() => {
    if (!goal?.consultationPlanRef) { setSavedPlan(null); setPlanError(false); return }
    let cancelled = false
    setSavedPlan(null)
    setPlanLoading(true)
    setPlanError(false)
    void getSavedConsultationItems().then(items => {
      if (!cancelled) {
        const found = items.find(item => item.id === goal.consultationPlanRef && item.status === 'planned') ?? null
        setSavedPlan(found)
        setPlanError(!found)
      }
    }).catch(() => { if (!cancelled) setPlanError(true) }).finally(() => { if (!cancelled) setPlanLoading(false) })
    return () => { cancelled = true }
  }, [goal?.consultationPlanRef])

  if (dataLoading) return <div className="card"><Notice tone="info">저장된 목표를 불러오는 중입니다.</Notice></div>
  if (dataError) return <div className="card"><Notice tone="danger">{dataError}</Notice></div>
  if (!goal) return <div className="card"><Notice tone="info">저장된 목표가 없습니다. 목표 대시보드에서 먼저 목표를 설정해 주세요.</Notice></div>
  if (goal.consultationPlanRef && !planError && (planLoading || !linkedPlan)) return <div className="card"><Notice tone="info">목표에 연결된 상품 계획을 불러오는 중입니다.</Notice></div>
  if (goal.consultationPlanRef && (planError || !planSummary(linkedPlan?.plan))) return <div className="card"><Notice tone="warn">연결된 상품 계획을 확인하지 못했습니다. 목표 대시보드에서 저장된 계획을 확인해 주세요.</Notice></div>
  return (
    <>
      {/* 목표 ↔ 시뮬레이션 연결: 어떤 목표를 계산하는지 항상 보이고, 바로 바꾸거나 목표 화면으로 돌아갈 수 있다 */}
      <div className="sim-goalbar">
        <span className="small muted">계산할 목표</span>
        <div className="tabs-line" style={{ margin: 0, borderBottom: 0 }}>
          {goals.map((g) => (
            <Link key={g.id} to={`/simulation?goal=${encodeURIComponent(g.id)}`} className={g.id === goal.id ? 'on' : ''}>{g.name}<span className="cnt">{man(g.target)}</span></Link>
          ))}
        </div>
        <Link to="/goals" className="btn btn-sm" style={{ marginLeft: 'auto' }}>목표 화면에서 보기</Link>
      </div>
      <GoalSimContent key={`${goal.id}:${linkedPlan?.id ?? ''}`} goal={goal} savedPlan={linkedPlan} />
    </>
  )
}

function GoalSimContent({ goal, savedPlan }: { goal: Goal; savedPlan: SavedItem | null }) {
  const { profile, upsertGoal, toast } = useStore()
  const navigate = useNavigate()
  const savedSummary = planSummary(savedPlan?.plan)
  // '피니 추천' 조합 전략(data/chatEngine.ts strategiesFor, 규칙 기반 목업)은 12-22 숨김.
  // 다시 켜려면 ?strategy= 값으로 전략을 찾아 초기 금리·월 저축액과 배지에 연결한다.
  const planRate = Number(savedPlan?.plan?.inputs.annual_rate_pct)
  const initialRate = Number.isFinite(planRate) && planRate > 0 ? planRate : DEFAULT_RATE
  const initialInterest: InterestType = savedPlan?.plan?.inputs.interest_type === 'compound' ? 'compound' : 'simple'
  const [target, setTarget] = useState(goal.target)
  const [current, setCurrent] = useState(goal.current)
  const [monthly, setMonthly] = useState(savedSummary?.monthly ?? Math.max(0, goal.target - goal.current) / goal.months)
  const [months, setMonths] = useState(savedSummary?.months ?? goal.months)
  const [rate, setRate] = useState(initialRate)
  const [interestType, setInterestType] = useState<InterestType>(initialInterest)
  const [picked, setPicked] = useState<string>('')
  const [confirm, setConfirm] = useState(false)
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState('')
  const planModified = !!savedSummary && (monthly !== savedSummary.monthly || months !== savedSummary.months || rate !== initialRate || interestType !== initialInterest || !!picked)

  const missingInputs = !Number.isFinite(target) || !Number.isFinite(current) || !Number.isFinite(monthly) || !Number.isFinite(months)
  const err = target <= 0 ? '목표 금액을 입력해 주세요.' : months < 1 || months > 120 ? '기간은 1~120개월이에요.' : monthly < 0 ? '월 저축액을 확인해 주세요.' : rate < 0 || rate > 20 ? '금리는 0~20% 범위로 입력해 주세요.' : ''
  const useSavedPlan = !!savedSummary && !planModified
  // 저장된 상품 계획이 아니면 상담과 같은 계산식(백엔드 Fund Agent)으로 계산한다. 로컬 계산으로 대체하지 않는다.
  const sim = useSavingsSimulation(missingInputs || err || useSavedPlan ? null : { monthly, months, annualRate: rate, interestType, current })

  if (missingInputs) {
    return <div className="card"><Notice tone="info">이 목표의 금액·현재 금액·기간 또는 월 저축 계획이 확인되지 않았습니다. 목표 대시보드에서 값을 확인해 주세요.</Notice></div>
  }

  const shown = sim.result ?? sim.last
  const data = useSavedPlan && savedSummary ? goalPlanProjection(savedSummary, current) : err ? null : shown?.points ?? null
  const finalBal = data ? data[data.length - 1].balance : 0
  const mat = { interest: data ? finalBal - data[data.length - 1].principal : 0 }
  const gap = target - finalBal
  const achieve = pct(finalBal, target)
  const needMonthly = Math.max(0, Math.ceil((target - current) / months / 10_000) * 10_000)
  const needMonths = monthsNeeded(target - current, monthly)

  const recalc = (fn: () => void) => fn()

  const save = async () => {
    if (saving || (savedSummary && planModified)) return
    setSaving(true)
    setSaveError('')
    try {
      const result = await upsertGoal({ ...goal, target, current, months })
      if (!result.ok) {
        setSaveError(result.message ?? '목표 저장에 실패했습니다.')
        return
      }
      setConfirm(false)
      toast(`‘${goal.name}’ 목표에 반영했어요`)
      navigate('/goals')
    } catch (error) {
      setSaveError(error instanceof Error ? error.message : '목표 저장에 실패했습니다.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="grid" style={{ gridTemplateColumns: 'minmax(0,1fr) minmax(0,1.7fr)' }}>
      <div className="card stack" style={{ gap: 16 }}>
        <div className="row between"><h3 className="card-title">입력 조건</h3><ScenarioTag /></div>
        {savedSummary && <div className="badge b-blue" style={{ alignSelf: 'flex-start' }}>목표 연결 상품 · {savedPlan?.candidate.name}</div>}
        <Slider label="목표 금액" unit="만원" scale={10_000} hardMax={2_000_000_000} value={target} min={1_000_000} max={100_000_000} step={1_000_000} fmt={man} onChange={(v) => recalc(() => setTarget(v))} />
        <Slider label="현재 모은 금액" unit="만원" scale={10_000} hardMax={2_000_000_000} value={current} min={0} max={50_000_000} step={500_000} fmt={man} onChange={(v) => recalc(() => setCurrent(v))} />
        <Slider label="월 저축액" unit="만원" scale={10_000} hardMax={50_000_000} value={monthly} min={0} max={3_000_000} step={50_000} fmt={man} onChange={(v) => recalc(() => setMonthly(v))} />
        <Slider label="목표 기간" unit="개월" hardMax={120} value={months} min={1} max={60} step={1} fmt={(v) => `${v}개월`} onChange={(v) => recalc(() => setMonths(v))} />
        <RatePicker value={picked} onPick={(label, r, compound) => { setPicked(label); setInterestType(compound ? 'compound' : 'simple'); setRate(r) }} />
        <div className="field">
          <span className="small muted">이자 방식</span>
          <div className="seg" role="group" aria-label="이자 방식">
            {(['simple', 'compound'] as const).map((k) => <button key={k} type="button" className={interestType === k ? 'on' : ''} aria-pressed={interestType === k} onClick={() => { setPicked(''); setInterestType(k) }}>{k === 'simple' ? '단리' : '월복리'}</button>)}
          </div>
        </div>
        <Slider label="적용 금리 (연)" unit="%" decimals={2} hardMax={20} value={rate} min={0} max={15} step={0.05} fmt={(v) => `${v.toFixed(2)}%`} onChange={(v) => { setPicked(''); recalc(() => setRate(v)) }} />
        {err && <div className="err-text">{err}</div>}
        <div className="xs faint">{savedSummary && !planModified
          ? `현재 목표 자금 ${won(current)}을 별도로 합산했습니다. 상품 ${savedSummary.basis} 예상 만기금 ${won(savedSummary.maturity)}을 사용한 계획입니다.`
          : `${shown?.assumptions.join(' · ') ?? '상담과 같은 계산식으로 계산합니다.'} 실제 상품의 우대조건·납입 한도는 상담에서 확인해 주세요.`}</div>
      </div>

      <div className="stack" style={{ gap: 16 }}>
        {!data ? (
          <div className="card stack" style={{ gap: 12 }}>
            {err ? <Notice tone="info">입력 조건을 확인하면 예상 금액을 계산해요.</Notice>
              : sim.error ? <><Notice tone="danger">{sim.error}</Notice><button type="button" className="btn btn-sm" style={{ alignSelf: 'flex-start' }} onClick={sim.retry}>다시 계산</button></>
              : <Notice tone="info"><Loader2 size={14} className="spin" /> 예상 금액을 계산하는 중입니다.</Notice>}
          </div>
        ) : (
        <div className="card" style={{ opacity: !useSavedPlan && sim.loading ? 0.6 : 1, transition: 'opacity .2s' }}>
          {!useSavedPlan && sim.error && <div style={{ marginBottom: 12 }}><Notice tone="danger">{sim.error} 아래 값은 이전 조건의 계산 결과예요. <button type="button" className="btn btn-sm" onClick={sim.retry}>다시 계산</button></Notice></div>}
          <div className="row between wrap" style={{ alignItems: 'flex-start' }}>
            <div>
              <div className="stat-label">{months}개월 후 예상 금액</div>
              <div className="big-value num">{won(finalBal)}</div>
              <div className="small faint" style={{ marginTop: 8 }}>예상 이자 {won(mat.interest)}</div>
            </div>
            <div style={{ minWidth: 180 }}>
              <div className="row between small"><span className="muted">달성률</span><b className="num">{achieve}%</b></div>
              <Progress value={achieve} color={gap <= 0 ? 'var(--green)' : 'var(--amber)'} />
            </div>
          </div>
          <div className="simulation-summary-grid">
            <div className="simulation-summary-item"><span>목표 금액</span><strong className="num">{won(target)}</strong></div>
            <div className="simulation-summary-item"><span>{months}개월 후 예상</span><strong className="num">{won(finalBal)}</strong></div>
            <div className={`simulation-summary-item ${gap > 0 ? 'is-short' : 'is-met'}`}><span>{gap > 0 ? '부족 금액' : '초과 금액'}</span><strong className="num">{won(Math.abs(gap))}</strong></div>
          </div>
          <div style={{ height: 260, marginTop: 16, marginLeft: -10 }}>
            <ResponsiveContainer>
              <AreaChart data={data} margin={{ right: 18, left: 4, top: 12, bottom: 4 }}>
                <defs>
                  <linearGradient id="sg" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#437cef" stopOpacity={0.25} /><stop offset="100%" stopColor="#437cef" stopOpacity={0} /></linearGradient>
                </defs>
                <CartesianGrid vertical={false} stroke="var(--border)" />
                <XAxis dataKey="month" tickLine={false} axisLine={false} tick={{ fill: 'var(--text-3)', fontSize: 12 }} tickFormatter={(v) => `${v}M`} />
                <YAxis tickLine={false} axisLine={false} width={56} domain={[0, Math.ceil(Math.max(target, finalBal) * 1.08 / 1_000_000) * 1_000_000]} tick={{ fill: 'var(--text-3)', fontSize: 12 }} tickFormatter={(v) => `${Math.round(v / 10_000).toLocaleString()}만`} />
                <Tooltip contentStyle={{ borderRadius: 12, border: '1px solid var(--border)', background: 'var(--bg-elev)' }} formatter={(v: number, n) => [won(v), n === 'balance' ? '원리금' : '원금']} labelFormatter={(l) => `${l}개월`} />
                <Legend formatter={(v) => (v === 'balance' ? '원리금' : '원금')} iconType="circle" wrapperStyle={{ fontSize: 12 }} />
                <ReferenceLine y={target} stroke="var(--amber)" strokeWidth={2} strokeDasharray="6 5" />
                <ReferenceDot x={months} y={finalBal} r={4} fill="#437cef" stroke="#fff" />
                {gap > 0 && <ReferenceDot x={months} y={target} r={4} fill="var(--amber)" stroke="#fff" />}
                <Area type="monotone" dataKey="principal" stroke="var(--text-3)" strokeDasharray="4 4" strokeWidth={1.5} fill="none" />
                <Area type="monotone" dataKey="balance" stroke="#437cef" strokeWidth={2.4} fill="url(#sg)" />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>
        )}
        <div className="kpi-row kpi-3">
          <div><div className="stat-label">목표 기간 내 달성에 필요한 월 저축</div><div className="v num">{man(needMonthly)}</div></div>
          <div><div className="stat-label">현재 저축액으로 걸리는 기간</div><div className="v num">{Number.isFinite(needMonths) ? `${needMonths}개월` : '-'}</div></div>
          <div><div className="stat-label">저축 가능액 대비</div><div className="v num" style={{ color: Number.isFinite(profile.monthlySavable) && monthly > profile.monthlySavable ? 'var(--red)' : undefined }}>{Number.isFinite(profile.monthlySavable) ? `${pct(monthly, profile.monthlySavable)}%` : '정보 없음'}</div></div>
        </div>
        <div className="card row between wrap">
          <div>
            <div style={{ fontWeight: 650 }}>이 조건을 ‘{goal.name}’ 목표에 저장할까요?</div>
            <div className="small faint">저장하면 목표 화면의 금액·기간이 이 값으로 바뀌어요. 동의하기 전에는 바뀌지 않아요.</div>
          </div>
          <button className="btn btn-primary" disabled={!!err || (!!savedSummary && planModified)} onClick={() => { setSaveError(''); setConfirm(true) }}><Save size={15} />목표에 저장</button>
        </div>
        {savedSummary && planModified && <Notice tone="info">월 납입액·기간·금리를 바꾸면 기존 상품의 검증된 계산과 달라집니다. 변경값은 화면에서 비교할 수 있고, 원래 조건으로 돌아가면 목표 금액·현재 금액을 저장할 수 있습니다.</Notice>}
      </div>

      <Modal open={confirm} onClose={saving ? () => {} : () => setConfirm(false)} title="목표 저장 전 확인">
        <p className="muted" style={{ marginTop: 0 }}>시뮬레이션 결과를 대시보드에 반영하시겠어요?</p>
        <div className="card-flat stack" style={{ gap: 8, padding: 16 }}>
          {[['목표 총액', man(target)], ['현재 금액', man(current)], ['남은 금액', man(target - current)], ['목표 기간', `${months}개월`]].map(([k, v]) => (
            <div key={k} className="row between small"><span className="muted">{k}</span><b className="num">{v}</b></div>
          ))}
        </div>
        <div style={{ marginTop: 12 }}><Notice tone="info">기존 목표 ‘{goal.name}’이(가) 이 값으로 갱신돼요.</Notice></div>
        {saveError && <div className="err-text" role="alert" style={{ marginTop: 12 }}>{saveError}</div>}
        <div className="row" style={{ justifyContent: 'flex-end', marginTop: 18 }}>
          <button className="btn" disabled={saving} onClick={() => setConfirm(false)}>저장하지 않음</button>
          <button className="btn btn-primary" disabled={saving} aria-busy={saving} onClick={() => void save()}>{saving && <Loader2 size={16} className="spin" />}{saving ? '저장 중…' : '동의하고 저장'}</button>
        </div>
      </Modal>
    </div>
  )
}

// 슬라이더 + 직접 입력 칸. 레퍼런스: NerdWallet 저축 계산기(숫자 칸과 슬라이더가 같은 값을 공유)
// unit 기준으로 칸에 입력한다(금액은 만원 단위). 칸에는 슬라이더 범위를 넘는 값도 넣을 수 있다(hardMax까지).
function Slider({ label, value, min, max, step, fmt, onChange, unit, scale = 1, decimals = 0, hardMax }: { label: string; value: number; min: number; max: number; step: number; fmt: (v: number) => string; onChange: (v: number) => void; unit?: string; scale?: number; decimals?: number; hardMax?: number }) {
  const shown = (v: number) => (v / scale).toLocaleString('ko-KR', { maximumFractionDigits: decimals })
  const [text, setText] = useState(shown(value))
  const [focus, setFocus] = useState(false)
  useEffect(() => { if (!focus) setText(shown(value)) }, [value, focus]) // eslint-disable-line react-hooks/exhaustive-deps
  const commit = (raw: string) => {
    const n = Number(raw.replace(/[^\d.]/g, ''))
    if (!raw.trim() || !Number.isFinite(n)) { setText(shown(value)); return }
    const v = Math.min(hardMax ?? max * 10, Math.max(min, Math.round(n * scale * 10 ** decimals) / 10 ** decimals))
    onChange(v)
    setText(shown(v))
  }
  const id = 'sim-' + label.replace(/\s+/g, '-')
  return (
    <div className="num-field">
      <div className="top">
        <label htmlFor={id}>{label}</label>
        {unit ? (
          <div className="num-input">
            <input id={id} inputMode="decimal" value={text} onFocus={() => setFocus(true)}
              onChange={(e) => { setText(e.target.value); const n = Number(e.target.value.replace(/[^\d.]/g, '')); if (e.target.value.trim() && Number.isFinite(n) && n * scale >= min && n * scale <= (hardMax ?? max * 10)) onChange(Math.round(n * scale * 10 ** decimals) / 10 ** decimals) }}
              onBlur={(e) => { setFocus(false); commit(e.target.value) }}
              onKeyDown={(e) => { if (e.key === 'Enter') (e.target as HTMLInputElement).blur() }} />
            <span>{unit}</span>
          </div>
        ) : <span className="num" style={{ fontWeight: 700 }}>{fmt(value)}</span>}
      </div>
      <input type="range" min={min} max={Math.max(max, value)} step={step} value={value} onChange={(e) => onChange(Number(e.target.value))} aria-label={`${label} 슬라이더`} />
      <div className="hint-row"><span>{fmt(min)}</span><span>{fmt(Math.max(max, value))}</span></div>
    </div>
  )
}

/** 적금 12개월 금리 불러오기 (기본/최고, GET /api/catalog/rate-options) */
function RatePicker({ value, onPick }: { value: string; onPick: (label: string, rate: number, compound: boolean) => void }) {
  const { data, error, loading, retry } = useApiRequest('saving-12', (signal) => fetchRateOptions('saving', 12, 12, signal))
  const opts = data ?? []
  const fmt = (o: RateOption, k: 'base' | 'max') => `${o.provider} · ${o.name} · ${k === 'base' ? '기본' : '최고'} ${o[k]}%${o.compound ? ' (복리)' : ''}`
  return (
    <div className="field">
      <label htmlFor="rate-pick">실제 상품 금리 불러오기 (12개월)</label>
      <select id="rate-pick" className="select" value={value} onChange={(e) => {
        const [id, k] = e.target.value.split('|') as [string, 'base' | 'max']
        const o = opts.find((x) => x.productId === id)
        if (o && o[k] != null) onPick(e.target.value, o[k]!, o.compound)
      }}>
        <option value="">{loading ? '금리 불러오는 중…' : '직접 입력'}</option>
        {opts.map((o) => (['base', 'max'] as const).filter((k) => o[k] != null).map((k) => <option key={o.productId + k} value={`${o.productId}|${k}`}>{fmt(o, k)}</option>))}
      </select>
      {error
        ? <span className="xs" style={{ color: 'var(--amber)' }}>{errorText(error)} <button type="button" className="btn btn-sm" onClick={retry}>다시 시도</button></span>
        : <span className="xs faint">최고금리는 우대조건을 모두 충족했을 때 기준이에요.</span>}
    </div>
  )
}

function HeldSim() {
  const { heldProducts } = useStore()
  const h = heldProducts[0]
  if (!h) return <div className="card"><Notice tone="info">로그인한 계정에 저장된 가입 상품 정보가 없습니다. 상품을 먼저 프로필에 저장해 주세요.</Notice></div>
  const blocker = heldBlocker(h)
  if (blocker) return <div className="card"><Notice tone="info">{blocker}</Notice></div>
  return <HeldSimContent key={h.id} h={h} />
}

/** 유지·교체·해지 비교 (POST /api/simulation/held-comparison, Fund Agent 계산식) */
function HeldSimContent({ h }: { h: HeldProduct }) {
  const remain = remainingMonths(h)
  const [newRate, setNewRate] = useState(DEFAULT_RATE)
  const [picked, setPicked] = useState('')
  const [horizon, setHorizon] = useState(Math.max(24, remain))
  const body = heldRequest(h, newRate, horizon)
  const { data, last, error, loading, retry } = useApiRequest(JSON.stringify(body), (signal) => compareHeldSavings(body, signal), 300)
  const view = data ?? last
  const rows = view?.scenarios ?? []
  const best = rows.length ? rows.reduce((a, b) => (b.total > a.total ? b : a)) : null
  const colorsMap: Record<string, string> = { keep: '#2f9e6a', swap: '#437cef', cancel: '#e2476b' }
  return (
    <div className="stack" style={{ gap: 16 }}>
      <div className="grid" style={{ gridTemplateColumns: 'minmax(0,1fr) minmax(0,1.7fr)' }}>
        <div className="card stack" style={{ gap: 14 }}>
          <div className="row between"><h3 className="card-title">비교 기준</h3><ScenarioTag /></div>
          <div className="card-flat" style={{ padding: 14, background: 'var(--bg-sunken)' }}>
            <div className="xs faint">가입 중인 상품</div>
            <div style={{ fontWeight: 700 }}>{h.name} · {h.bank}</div>
            <div className="small muted num">월 {man(h.monthly)} · 연 {h.rate}% · {h.paidMonths}/{h.termMonths}회 · 중도해지 연 {h.earlyRate}%</div>
          </div>
          <div className="row between small"><span className="muted">기준일</span><b className="num">{new Date().toISOString().slice(0, 10)}</b></div>
          <Slider label="평가 기간" unit="개월" hardMax={120} value={horizon} min={remain} max={Math.max(36, remain + 12)} step={1} fmt={(v) => `${v}개월`} onChange={setHorizon} />
          <RatePicker value={picked} onPick={(label, r) => { setPicked(label); setNewRate(r) }} />
          <Slider label="갈아탈 상품 금리" unit="%" decimals={2} hardMax={20} value={newRate} min={0} max={15} step={0.05} fmt={(v) => `${v.toFixed(2)}%`} onChange={(v) => { setPicked(''); setNewRate(v) }} />
          <div className="xs faint">평가 기간은 남은 기간({remain}개월) 이상 · 월 납입액 동일 · 중도해지 이율은 가입 상품 정보(입력값) 기준</div>
        </div>
        <div className="card">
          <div className="card-head">
            <h3 className="card-title">평가기간 말 예상 금액</h3>
            {best && <span className="badge b-green">권장: {best.name}</span>}
          </div>
          {error && <Notice tone="warn"><span className="row between" style={{ gap: 12 }}>{errorText(error)}<button className="btn btn-sm" onClick={retry}>다시 시도</button></span></Notice>}
          {!view && loading && <div className="muted small" style={{ padding: 40, textAlign: 'center' }}>계산 중…</div>}
          {view && <div style={{ height: 240, marginLeft: -10, opacity: loading ? 0.6 : 1, transition: 'opacity .15s' }}>
            <ResponsiveContainer>
              <BarChart data={rows} layout="vertical" margin={{ left: 10, right: 30 }}>
                <CartesianGrid horizontal={false} stroke="var(--border)" />
                <XAxis type="number" tickLine={false} axisLine={false} tick={{ fill: 'var(--text-3)', fontSize: 12 }} tickFormatter={(v) => `${Math.round(v / 10_000)}만`} />
                <YAxis type="category" dataKey="name" tickLine={false} axisLine={false} width={44} tick={{ fill: 'var(--text)', fontSize: 14, fontWeight: 600 }} />
                <Tooltip cursor={{ fill: 'var(--bg-hover)' }} contentStyle={{ borderRadius: 12, border: '1px solid var(--border)', background: 'var(--bg-elev)' }} formatter={(v: number) => [won(v), '예상 금액']} />
                <Bar dataKey="total" radius={[8, 8, 8, 8]} barSize={26}>
                  {rows.map((r) => <Cell key={r.key} fill={colorsMap[r.key]} />)}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>}
          {view?.breakEvenRate != null && <p className="small" style={{ margin: '8px 0 0' }}>새 상품 금리가 <b className="num">연 {view.breakEvenRate}%</b> 이상이면 만기 시점 기준으로 교체가 유지보다 유리해요.</p>}
        </div>
      </div>
      {view && <div className="card" style={{ overflowX: 'auto' }}>
        <table className="table">
          <thead><tr><th>시나리오</th><th>설명</th><th className="r">납입 원금</th><th className="r">이자(세전)</th><th className="r">예상 금액</th><th className="r">유지 대비</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.key}>
                <td><span className="row" style={{ gap: 8 }}><span className="dot" style={{ color: colorsMap[r.key], width: 9, height: 9 }} /><b>{r.name}</b>{r.key === best?.key && <span className="badge b-green">유리</span>}</span></td>
                <td className="muted small">{r.desc}</td>
                <td className="r num">{won(r.principal)}</td>
                <td className="r num">{won(r.interest)}</td>
                <td className="r num" style={{ fontWeight: 700 }}>{won(r.total)}</td>
                <td className="r num" style={{ color: r.total - rows[0].total >= 0 ? 'var(--green)' : 'var(--red)' }}>{r.key === 'keep' ? '-' : `${r.total - rows[0].total >= 0 ? '+' : ''}${man(r.total - rows[0].total)}`}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {view.assumptions.length > 0 && <div className="xs faint" style={{ marginTop: 10 }}>{view.assumptions.join(' · ')}</div>}
      </div>}
      <Notice tone="warn">해지 시나리오는 납입을 멈추는 경우라 원금 자체가 적어요. 실제 해지·가입은 이 서비스에서 실행되지 않으며, 금융회사에서 직접 확인해 주세요.</Notice>
    </div>
  )
}
