import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ArrowRight, Briefcase, Building2, CalendarClock, Coins, History, Landmark, MapPin, PiggyBank, Users, Wallet } from 'lucide-react'
import { heldProducts, type Profile } from '../data/mock'
import { man, useStore } from '../store'
import { Notice } from '../components/ui'

// SCR-003 프로필 정보확인·수정 (FR-002, FR-005 / NFR-006)
type NumKey = 'monthlyIncome' | 'monthlyExpense' | 'assets' | 'debt' | 'savings' | 'monthlySavable'
const numFields: { key: NumKey; label: string; icon: typeof Wallet; max: number }[] = [
  { key: 'monthlyIncome', label: '월 소득', icon: Wallet, max: 100_000_000 },
  { key: 'monthlyExpense', label: '월 지출', icon: Coins, max: 100_000_000 },
  { key: 'assets', label: '보유 자산', icon: Landmark, max: 10_000_000_000 },
  { key: 'debt', label: '부채', icon: Building2, max: 10_000_000_000 },
  { key: 'savings', label: '현재 저축액', icon: PiggyBank, max: 10_000_000_000 },
  { key: 'monthlySavable', label: '월 저축 가능액', icon: PiggyBank, max: 100_000_000 },
]
const regions = ['서울특별시 마포구', '서울특별시 강남구', '서울특별시 관악구', '경기도 성남시', '경기도 수원시', '인천광역시 연수구', '부산광역시 해운대구', '대전광역시 유성구']

export default function ProfilePage() {
  const { profile, saveProfile, profileHistory, toast } = useStore()
  const nav = useNavigate()
  const [draft, setDraft] = useState<Profile>(profile)
  const [editing, setEditing] = useState(false)
  const [errs, setErrs] = useState<Record<string, string>>({})
  const [saving, setSaving] = useState(false)
  const dirty = JSON.stringify(draft) !== JSON.stringify(profile)

  const validate = () => {
    const e: Record<string, string> = {}
    numFields.forEach((f) => {
      const v = draft[f.key]
      if (!Number.isFinite(v) || v < 0) e[f.key] = '0 이상의 숫자를 입력해 주세요.'
      else if (v > f.max) e[f.key] = '입력 범위를 초과했어요.'
    })
    if (draft.monthlySavable > draft.monthlyIncome) e.monthlySavable = '월 소득보다 클 수 없어요.'
    if (draft.age < 15 || draft.age > 100) e.age = '나이를 확인해 주세요.'
    setErrs(e)
    return Object.keys(e).length === 0
  }

  const onSave = (goChat = false) => {
    if (!validate()) return
    setSaving(true)
    setTimeout(() => {
      saveProfile(draft)
      setSaving(false)
      setEditing(false)
      toast('프로필이 저장되었어요')
      if (goChat) nav('/chat?q=' + encodeURIComponent('저장한 프로필로 맞춤 전략을 추천해줘'))
    }, 500)
  }

  const surplus = draft.monthlyIncome - draft.monthlyExpense

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1 className="page-title">프로필·목표 입력</h1>
          <p className="page-sub">피니가 대화에서 추출한 금융 프로필을 확인하고 수정할 수 있어요. 확인한 정보만 상담에 사용돼요.</p>
        </div>
        <div className="row">
          {editing ? (
            <>
              <button className="btn" onClick={() => { setDraft(profile); setEditing(false); setErrs({}) }}>저장 취소</button>
              <button className="btn btn-primary" disabled={!dirty || saving} onClick={() => onSave()}>{saving ? '저장 중…' : '확인·저장'}</button>
            </>
          ) : (
            <button className="btn btn-primary" onClick={() => setEditing(true)}>수정</button>
          )}
        </div>
      </div>

      <div className="grid" style={{ gridTemplateColumns: 'minmax(0,1.6fr) minmax(0,1fr)' }}>
        <div className="stack" style={{ gap: 16 }}>
          <div className="card">
            <div className="card-head">
              <h3 className="card-title">재무 정보</h3>
              <span className="badge b-green">확인 완료</span>
            </div>
            <div className="grid g2" style={{ gap: 14 }}>
              {numFields.map((f) => (
                <div className="field" key={f.key}>
                  <label htmlFor={f.key} className="row" style={{ gap: 6 }}><f.icon size={14} />{f.label}</label>
                  <div className="input-wrap">
                    <input id={f.key} className={`input num ${errs[f.key] ? 'err' : ''}`} disabled={!editing} inputMode="numeric"
                      value={draft[f.key].toLocaleString('ko-KR')}
                      onChange={(e) => setDraft((d) => ({ ...d, [f.key]: Number(e.target.value.replace(/[^\d]/g, '')) }))} />
                    <span className="suffix">원</span>
                  </div>
                  {errs[f.key] && <span className="err-text">{errs[f.key]}</span>}
                </div>
              ))}
            </div>
          </div>

          <div className="card">
            <div className="card-head"><h3 className="card-title">기본 조건</h3></div>
            <div className="grid g2" style={{ gap: 14 }}>
              <div className="field">
                <label htmlFor="region" className="row" style={{ gap: 6 }}><MapPin size={14} />지역</label>
                <select id="region" className="select" disabled={!editing} value={draft.region} onChange={(e) => setDraft((d) => ({ ...d, region: e.target.value }))}>
                  {[...new Set([draft.region, ...regions])].map((r) => <option key={r}>{r}</option>)}
                </select>
              </div>
              <div className="field">
                <label className="row" style={{ gap: 6 }}><Briefcase size={14} />재직 여부</label>
                <div className="seg" style={{ height: 42, alignItems: 'center', opacity: editing ? 1 : 0.7 }}>
                  {(['재직 중', '미재직', '구직 중'] as const).map((v) => (
                    <button key={v} type="button" disabled={!editing} className={draft.employment === v ? 'on' : ''} style={{ flex: 1 }} onClick={() => setDraft((d) => ({ ...d, employment: v }))}>{v}</button>
                  ))}
                </div>
              </div>
              <div className="field">
                <label htmlFor="age" className="row" style={{ gap: 6 }}><CalendarClock size={14} />만 나이</label>
                <input id="age" className={`input ${errs.age ? 'err' : ''}`} type="number" disabled={!editing} value={draft.age} onChange={(e) => setDraft((d) => ({ ...d, age: Number(e.target.value) }))} />
                {errs.age && <span className="err-text">{errs.age}</span>}
              </div>
              <div className="field">
                <label htmlFor="hh" className="row" style={{ gap: 6 }}><Users size={14} />가구원 수</label>
                <input id="hh" className="input" type="number" min={1} disabled={!editing} value={draft.householdSize} onChange={(e) => setDraft((d) => ({ ...d, householdSize: Math.max(1, Number(e.target.value)) }))} />
              </div>
            </div>
            <div style={{ marginTop: 16 }}>
              <Notice tone="info">주민등록번호·계좌번호는 수집하지 않아요. 금융정보는 상담에 필요한 최소 항목만 저장하고, 본인만 조회할 수 있어요.</Notice>
            </div>
          </div>

          <div className="card">
            <div className="card-head"><h3 className="card-title">가입 중인 상품</h3><span className="faint small">유지·해지·교체 비교에 사용돼요</span></div>
            {heldProducts.map((h) => (
              <div key={h.id} className="list-row">
                <div className="icon-tile" style={{ background: 'var(--teal-soft)', color: 'var(--teal)' }}><PiggyBank size={18} /></div>
                <div style={{ flex: 1 }}>
                  <div style={{ fontWeight: 650 }}>{h.name} <span className="faint small">· {h.bank}</span></div>
                  <div className="small faint num">월 {man(h.monthly)} · 연 {h.rate}% · {h.paidMonths}/{h.termMonths}회 납입 · 가입 {h.joinedAt}</div>
                </div>
                <button className="btn btn-sm" onClick={() => nav('/simulation?tab=held')}>비교</button>
              </div>
            ))}
          </div>
        </div>

        <div className="stack" style={{ gap: 16 }}>
          <div className="card" style={{ background: 'linear-gradient(160deg, var(--primary-soft), var(--bg-elev) 60%)' }}>
            <div className="stat-label">월 여유 자금</div>
            <div className="big-value num" style={{ margin: '6px 0 4px' }}>{man(surplus)}</div>
            <div className="small muted">소득 {man(draft.monthlyIncome)} − 지출 {man(draft.monthlyExpense)}</div>
            <div className="divider" />
            <div className="row between small"><span className="muted">순자산</span><span className="num" style={{ fontWeight: 700 }}>{man(draft.assets - draft.debt)}</span></div>
            <div className="row between small" style={{ marginTop: 6 }}><span className="muted">저축 가능액 / 여유자금</span><span className="num" style={{ fontWeight: 700 }}>{surplus > 0 ? Math.round((draft.monthlySavable / surplus) * 100) : 0}%</span></div>
            <button className="btn btn-primary btn-block" style={{ marginTop: 18 }} onClick={() => (dirty ? onSave(true) : nav('/chat?q=' + encodeURIComponent('저장한 프로필로 맞춤 전략을 추천해줘')))}>
              프로필 저장 후 상담하기 <ArrowRight size={16} />
            </button>
          </div>

          <div className="card">
            <div className="card-head"><h3 className="card-title"><History size={15} />변경 이력</h3></div>
            {profileHistory.length === 0 && <div className="small faint">변경 이력이 없어요.</div>}
            {profileHistory.slice(0, 6).map((h, i) => (
              <div key={i} className="list-row small" style={{ alignItems: 'flex-start' }}>
                <div style={{ flex: 1 }}>
                  <div style={{ fontWeight: 600 }}>{h.field}</div>
                  <div className="faint num">{h.from} → <span style={{ color: 'var(--text)' }}>{h.to}</span></div>
                </div>
                <span className="xs faint num">{h.at}</span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}
