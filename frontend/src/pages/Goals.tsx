import { useEffect, useState } from 'react'
import { Link, useLocation, useSearchParams } from 'react-router-dom'
import { Area, AreaChart, CartesianGrid, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { ArrowLeft, Calculator, ChevronDown, Flag, Loader2, Pencil, Plus, Trash2 } from 'lucide-react'
import type { Goal } from '../data/mock'
import { projection } from '../data/calc'
import { MAX_GOALS, man, pct, useStore, won } from '../store'
import { Modal, Notice, Progress, Ring } from '../components/ui'
import { getSavedConsultationItems, saveConsultationItem, type SavedItem } from '../api/savedConsultations'
import { goalPlanProjection, planSummary, type GoalPlanDraft } from '../data/goalPlan'
import { hasChatSession } from '../chatSession'

// SCR-004 목표 설계 대시보드 (FR-003 최대 3개, UC-06)
const colors = ['#7c6cf2', '#2f9e6a', '#e05a9a']

function newGoal(priority: number): Goal {
  return { id: '', name: '', kind: '저축', target: 10_000_000, current: Number.NaN, months: 12, startedAt: '', priority }
}

export default function Goals() {
  const { goals, upsertGoal, removeGoal, profile, toast, dataLoading, dataError, user } = useStore()
  const [edit, setEdit] = useState<Goal | null>(null)
  const [planDraft, setPlanDraft] = useState<GoalPlanDraft | null>(null)
  const [savedPlans, setSavedPlans] = useState<SavedItem[]>([])
  const location = useLocation()
  const [params, setParams] = useSearchParams()
  const [selected, setSelected] = useState(goals[0]?.id)
  const sel = goals.find((g) => g.id === selected) ?? goals[0]

  const total = goals.reduce((a, g) => a + g.target, 0)
  const cur = goals.reduce((a, g) => a + g.current, 0)
  const monthlyNeed = goals.reduce((a, g) => a + Math.max(0, g.target - g.current) / Math.max(1, g.months), 0)
  const conflict = monthlyNeed > profile.monthlySavable

  useEffect(() => {
    if (!goals.some(goal => goal.consultationPlanRef)) return
    void getSavedConsultationItems().then(setSavedPlans).catch(() => setSavedPlans([]))
  }, [goals])

  useEffect(() => {
    if (params.get('new') !== '1' || dataLoading || dataError) return

    if (goals.length < MAX_GOALS) {
      const draft = (location.state as { goalPlanDraft?: GoalPlanDraft } | null)?.goalPlanDraft
      const summary = draft ? planSummary(draft) : null
      setPlanDraft(summary && draft ? draft : null)
      setEdit({ ...newGoal(goals.length + 1),
        target: summary ? Number.NaN : 10_000_000,
        current: summary ? 0 : Number.NaN,
        months: summary?.months ?? 12,
        kind: '저축',
      })
    } else {
      toast(`목표는 최대 ${MAX_GOALS}개까지 관리할 수 있어요.`)
    }

    const next = new URLSearchParams(params)
    next.delete('new')
    setParams(next, { replace: true })
  }, [params, setParams, dataLoading, dataError, goals.length, toast, location.state])

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1 className="page-title">목표 설계 대시보드</h1>
          <p className="page-sub">목표는 최대 {MAX_GOALS}개까지 관리할 수 있어요. ({goals.length}/{MAX_GOALS})</p>
        </div>
        <div className="row">
          {hasChatSession(user?.id) && <Link to="/chat" className="btn"><ArrowLeft size={15} />상담으로 돌아가기</Link>}
          <Link to={sel ? `/simulation?goal=${encodeURIComponent(sel.id)}` : '/simulation'} className="btn"><Calculator size={15} />시뮬레이션</Link>
          <button className="btn btn-primary" disabled={goals.length >= MAX_GOALS} onClick={() => setEdit(newGoal(goals.length + 1))}><Plus size={16} />목표 추가</button>
        </div>
      </div>

      {dataLoading && <div className="card"><div className="small muted">로그인한 계정의 목표를 불러오는 중...</div></div>}
      {dataError && <div style={{ marginTop: 16 }}><Notice tone="danger">{dataError}</Notice></div>}

      <div className="grid g4">
        <div className="card"><div className="stat-label">목표 총액</div><div className="stat-value num">{man(total)}</div></div>
        <div className="card"><div className="stat-label">현재 금액</div><div className="stat-value num">{man(cur)}</div></div>
        <div className="card"><div className="stat-label">남은 금액</div><div className="stat-value num">{man(total - cur)}</div></div>
        <div className="card">
          <div className="stat-label">필요 월 저축액</div>
          <div className="stat-value num" style={{ color: conflict ? 'var(--red)' : undefined }}>{man(monthlyNeed)}</div>
          <div className="xs faint">저축 가능액 {man(profile.monthlySavable)}</div>
        </div>
      </div>

      {conflict && (
        <div style={{ marginTop: 16 }}>
          <Notice tone="warn">목표들에 필요한 월 저축액이 저축 가능액보다 {man(monthlyNeed - profile.monthlySavable)} 많아요. 우선순위를 조정하거나 기간을 늘려 보세요.</Notice>
        </div>
      )}

      {goals.length === 0 ? (
        <div className="card empty" style={{ marginTop: 16 }}>
          <Flag size={28} />
          <div style={{ fontWeight: 650, color: 'var(--text)', marginTop: 10 }}>아직 저장된 목표가 없어요</div>
          <div className="small">상담이나 시뮬레이션 결과를 목표로 저장해 보세요.</div>
          <button className="btn btn-primary" style={{ marginTop: 14 }} onClick={() => setEdit(newGoal(goals.length + 1))}>목표 추가</button>
        </div>
      ) : (
        <div className="grid" style={{ gridTemplateColumns: 'minmax(0,1fr) minmax(0,1.3fr)', marginTop: 16 }}>
          <div className="stack" style={{ gap: 12 }}>
            {goals.map((g, i) => {
              const p = pct(g.current, g.target)
              const need = Math.max(0, g.target - g.current) / Math.max(1, g.months)
              return (
                <div key={g.id} className="card" onClick={() => setSelected(g.id)} style={{ cursor: 'pointer', outline: sel?.id === g.id ? `2px solid ${colors[i]}` : undefined, outlineOffset: -1 }}>
                  <div className="row" style={{ gap: 16, alignItems: 'flex-start' }}>
                    <Ring value={p} size={60} stroke={6} color={colors[i]}><span className="num small" style={{ fontWeight: 700 }}>{p}%</span></Ring>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div className="row between">
                        <div>
                          <div className="xs faint">우선순위 {g.priority} · {g.kind}</div>
                          <div style={{ fontWeight: 700, fontSize: 17 }}>{g.name}</div>
                        </div>
                        <div className="row" style={{ gap: 2 }}>
                          <button className="btn btn-ghost btn-icon btn-sm" aria-label="목표 수정" onClick={(e) => { e.stopPropagation(); setEdit(g) }}><Pencil size={14} /></button>
                          <button className="btn btn-ghost btn-icon btn-sm" aria-label="목표 삭제" onClick={(e) => { e.stopPropagation(); void removeGoal(g.id).then((r) => toast(r.ok ? '목표를 삭제했어요' : r.message ?? '목표 삭제에 실패했습니다.')) }}><Trash2 size={14} /></button>
                        </div>
                      </div>
                      <div className="grid g3" style={{ gap: 8, marginTop: 10 }}>
                        <div><div className="xs faint">목표</div><div className="small num" style={{ fontWeight: 650 }}>{man(g.target)}</div></div>
                        <div><div className="xs faint">현재</div><div className="small num" style={{ fontWeight: 650 }}>{man(g.current)}</div></div>
                        <div><div className="xs faint">남은 금액</div><div className="small num" style={{ fontWeight: 650 }}>{man(g.target - g.current)}</div></div>
                      </div>
                      <div style={{ marginTop: 10 }}><Progress value={p} color={colors[i]} height={6} /></div>
                      <div className="xs faint" style={{ marginTop: 6 }}>{g.months}개월 · 월 {man(need)} 필요</div>
                    </div>
                  </div>
                </div>
              )
            })}
          </div>
          {sel && sel.consultationPlanRef && savedPlans.find(item => item.id === sel.consultationPlanRef)?.plan && planSummary(savedPlans.find(item => item.id === sel.consultationPlanRef)?.plan)
            ? <ProductGoalChart g={sel} color={colors[goals.indexOf(sel)]} item={savedPlans.find(item => item.id === sel.consultationPlanRef)!} />
            : sel?.consultationPlanRef
            ? <div className="card"><Notice tone="warn">연결된 상품 계획을 불러오지 못했습니다. 저장된 상담 계획을 확인해 주세요.</Notice></div>
            : sel && Number.isFinite(sel.target) && Number.isFinite(sel.current) && Number.isFinite(sel.months)
            ? <GoalChart g={sel} color={colors[goals.indexOf(sel)]} monthly={Math.max(0, sel.target - sel.current) / Math.max(1, sel.months)} />
            : <div className="card"><Notice tone="info">이 목표의 금액·현재 저축액·기간 중 일부가 DB에 없어 달성 예상 그래프를 표시할 수 없습니다.</Notice></div>}
        </div>
      )}

      {edit && (
        <GoalModal key={edit.id} goal={edit} planDraft={planDraft} onClose={() => { setEdit(null); setPlanDraft(null) }} onSave={async (g) => {
          let linked = g
          if (planDraft) {
            try {
              const item = await saveConsultationItem(planDraft.consultationId, planDraft.saveRef, 'planned', planDraft.calculationId)
              if (!planSummary(item.plan)) return '저장된 상품 계산 결과를 확인하지 못했습니다.'
              linked = { ...g, consultationPlanRef: item.id }
            } catch (error) {
              return error instanceof Error ? error.message : '상품 계획 저장에 실패했습니다.'
            }
          }
          const r = await upsertGoal(linked)
          if (!r.ok) return r.message
          toast('목표가 저장되었어요')
          setEdit(null)
          setPlanDraft(null)
          return undefined
        }} />
      )}
    </div>
  )
}

function GoalChart({ g, color, monthly }: { g: Goal; color: string; monthly: number }) {
  const data = projection(g.current, monthly, g.months, 3.5)
  return (
    <div className="card">
      <div className="card-head">
        <div>
          <h3 className="card-title">{g.name} 달성 예상</h3>
          <div className="small faint">월 {man(monthly)} · 연 3.5% 가정</div>
        </div>
        <span className="badge b-purple">가정값</span>
      </div>
      <div style={{ height: 280, marginLeft: -10 }}>
        <ResponsiveContainer>
          <AreaChart data={data}>
            <defs>
              <linearGradient id="gg" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={color} stopOpacity={0.25} />
                <stop offset="100%" stopColor={color} stopOpacity={0} />
              </linearGradient>
            </defs>
            <CartesianGrid vertical={false} stroke="var(--border)" />
            <XAxis dataKey="month" tickLine={false} axisLine={false} tick={{ fill: 'var(--text-3)', fontSize: 12 }} tickFormatter={(v) => `${v}M`} interval={Math.max(0, Math.floor(g.months / 6) - 1)} />
            <YAxis tickLine={false} axisLine={false} width={56} tick={{ fill: 'var(--text-3)', fontSize: 12 }} tickFormatter={(v) => `${Math.round(v / 10_000).toLocaleString()}만`} />
            <Tooltip contentStyle={{ borderRadius: 12, border: '1px solid var(--border)', background: 'var(--bg-elev)' }} formatter={(v: number) => [won(v), '예상 잔액']} labelFormatter={(l) => `${l}개월 후`} />
            <ReferenceLine y={g.target} stroke={color} strokeDasharray="4 4" label={{ value: '목표', fill: color, fontSize: 12, position: 'insideTopLeft' }} />
            <Area type="monotone" dataKey="balance" stroke={color} strokeWidth={2.4} fill="url(#gg)" />
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </div>
  )
}

function ProductGoalChart({ g, color, item }: { g: Goal; color: string; item: SavedItem }) {
  const summary = planSummary(item.plan)
  if (!summary) return null
  const data = goalPlanProjection(summary, g.current)
  return <div className="card">
    <div className="card-head">
      <div>
        <h3 className="card-title">{g.name} · {item.candidate.name}</h3>
        <div className="small faint">현재 목표 자금 {won(g.current)} + 월 {won(summary.monthly)} · {summary.months}개월 · 상품 {summary.basis} 예상 만기금 {won(summary.maturity)}</div>
      </div>
      <span className="badge b-purple">예상 계획</span>
    </div>
    <div style={{ height: 280, marginLeft: -10 }}>
      <ResponsiveContainer>
        <AreaChart data={data}>
          <CartesianGrid vertical={false} stroke="var(--border)" />
          <XAxis dataKey="month" tickLine={false} axisLine={false} tick={{ fill: 'var(--text-3)', fontSize: 12 }} tickFormatter={v => `${v}M`} interval={Math.max(0, Math.floor(summary.months / 6) - 1)} />
          <YAxis tickLine={false} axisLine={false} width={56} tick={{ fill: 'var(--text-3)', fontSize: 12 }} tickFormatter={v => `${Math.round(v / 10_000).toLocaleString()}만`} />
          <Tooltip contentStyle={{ borderRadius: 12, border: '1px solid var(--border)', background: 'var(--bg-elev)' }} formatter={(v: number) => [won(v), '상품 예상 잔액']} labelFormatter={l => `${l}개월 후`} />
          {Number.isFinite(g.target) && <ReferenceLine y={g.target} stroke={color} strokeDasharray="4 4" label={{ value: '목표', fill: color, fontSize: 12, position: 'insideTopLeft' }} />}
          <Area type="monotone" dataKey="balance" stroke={color} strokeWidth={2.4} fill={color} fillOpacity={0.18} />
        </AreaChart>
      </ResponsiveContainer>
    </div>
    <div className="xs faint">현재 목표 자금을 상품 계획과 별도로 합산한 예상 추이입니다. 상품 가입·실제 납입 내역은 아닙니다.</div>
  </div>
}

function GoalModal({ goal, planDraft, onClose, onSave }: { goal: Goal; planDraft: GoalPlanDraft | null; onClose: () => void; onSave: (g: Goal) => Promise<string | undefined> }) {
  const [g, setG] = useState(goal)
  const [err, setErr] = useState('')
  const [saving, setSaving] = useState(false)
  const submit = async () => {
    if (saving) return
    if (!g.name.trim()) return setErr('목표 이름을 입력해 주세요.')
    if (!Number.isFinite(g.target) || g.target <= 0) return setErr('DB에 목표 금액이 없어 저장할 수 없어요.')
    if (Number.isFinite(g.current) && (g.current < 0 || g.current > g.target)) return setErr('현재 금액은 0 이상, 목표 금액 이하로 입력해 주세요.')
    if (!Number.isFinite(g.months) || g.months < 1 || g.months > 120) return setErr('DB에 목표 기간이 없어 저장할 수 없어요.')
    setErr('')
    setSaving(true)
    try {
      const m = await onSave(g)
      if (m) setErr(m)
    } catch (error) {
      setErr(error instanceof Error ? error.message : '목표 저장에 실패했습니다.')
    } finally {
      setSaving(false)
    }
  }
  const num = (k: 'target' | 'current' | 'months', v: string) => setG({ ...g, [k]: Number(v.replace(/[^\d]/g, '')) })
  return (
    <Modal open onClose={saving ? () => {} : onClose} title={goal.name ? '목표 수정' : '새 목표'}>
      <div className="stack" style={{ gap: 14 }}>
        <fieldset disabled={saving} className="goal-modal-fields">
        {planDraft && planSummary(planDraft) && <Notice tone="info">선택한 상품: {planDraft.productName} · 월 {won(planSummary(planDraft)!.monthly)} · {planSummary(planDraft)!.months}개월 · {planSummary(planDraft)!.basis} 예상 만기금 {won(planSummary(planDraft)!.maturity)}. 실제 가입·납입 내역이 아닌 상담 계획입니다.</Notice>}
        <div className="field"><label>목표 이름</label><input className="input" autoFocus value={g.name} onChange={(e) => setG({ ...g, name: e.target.value })} placeholder="예: 2년 뒤 독립" /></div>
        <div className="field">
          <label>유형</label>
          <div className="seg">{(['독립 자금', '비상금', '주거 마련', '저축'] as const).map((k) => <button key={k} className={g.kind === k ? 'on' : ''} onClick={() => setG({ ...g, kind: k })}>{k}</button>)}</div>
        </div>
        <div className="grid g2" style={{ gap: 12 }}>
          <div className="field"><label>목표 금액</label><div className="input-wrap"><input className="input num" value={Number.isFinite(g.target) ? g.target.toLocaleString() : ''} onChange={(e) => num('target', e.target.value)} /><span className="suffix">원</span></div></div>
          <div className="field"><label>현재 금액</label><div className="input-wrap"><input className="input num" value={Number.isFinite(g.current) ? g.current.toLocaleString() : ''} onChange={(e) => num('current', e.target.value)} placeholder="정보 없음" /><span className="suffix">원</span></div></div>
          <div className="field"><label>목표 기간</label><div className="input-wrap"><input className="input num" value={g.months} onChange={(e) => num('months', e.target.value)} /><span className="suffix">개월</span></div></div>
          <div className="field"><label>우선순위</label><div className="goal-priority-select"><select className="select" value={Number.isFinite(g.priority) ? g.priority : 1} onChange={(e) => setG({ ...g, priority: Number(e.target.value) })}>{[1, 2, 3].map((p) => <option key={p} value={p}>{p}순위</option>)}</select><ChevronDown size={18} aria-hidden="true" /></div></div>
        </div>
        {err && <div className="err-text">{err}</div>}
        <div className="row" style={{ justifyContent: 'flex-end' }}>
          <button className="btn" disabled={saving} onClick={onClose}>취소</button>
          <button className="btn btn-primary" disabled={saving} onClick={submit} aria-busy={saving}>{saving && <Loader2 size={16} className="spin" />}{saving ? '저장 중…' : '저장'}</button>
        </div>
        </fieldset>
      </div>
    </Modal>
  )
}
