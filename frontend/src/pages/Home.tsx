import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ArrowRight, ArrowUp, Calculator, ListChecks, Search, Sparkles, Target } from 'lucide-react'
import { strategiesFor } from '../data/chatEngine'
import { man, pct, useStore } from '../store'
import { Notice, Ring } from '../components/ui'
import SavedConsultations from '../components/SavedConsultations'

const goalColors = ['var(--purple)', 'var(--green)', 'var(--pink)']
const goalEmoji: Record<string, string> = { '독립 자금': '🏠', 비상금: '🛟', '주거 마련': '🔑', 저축: '💰' }

// 예시 질문: processed 데이터(예·적금 금리, 전세대출, 청년정책)로 답할 수 있는 것만
const sampleQuestions = [
  '1년 적금 중에 금리 높은 상품 알려줘',
  '내 나이랑 지역으로 받을 수 있는 청년정책 있어?',
  '전세자금대출 금리 비교해줘',
  '월급이 300만원으로 올랐어요',
]

export default function Home() {
  const { user, profile, goals, checklist, dataError } = useStore()
  const nav = useNavigate()
  const [q, setQ] = useState('')
  const ask = (text: string) => { if (text.trim()) nav('/chat?q=' + encodeURIComponent(text.trim())) }
  const strategies = strategiesFor(profile)
  const checkTotal = checklist.reduce((a, g) => a + g.items.length, 0)
  const checkDone = checklist.reduce((a, g) => a + g.items.filter((i) => i.done).length, 0)
  const today = new Date().toLocaleDateString('ko-KR', { year: 'numeric', month: 'long', day: 'numeric', weekday: 'long' })
  const remain = Math.max(0, (goals[0]?.target ?? 0) - (goals[0]?.current ?? 0))

  const menus = [
    { to: '/info', icon: Search, t: '금융 정보', d: '예금 · 적금 · 전세대출 · 청년정책 검색', c: 'var(--amber)', bg: 'var(--amber-soft)' },
    { to: '/simulation', icon: Calculator, t: '목표 시뮬레이션', d: `월 ${man(profile.monthlySavable)} 저축 시 달성 시점 계산`, c: 'var(--teal)', bg: 'var(--teal-soft)' },
    { to: '/checklist', icon: ListChecks, t: '신청 체크리스트', d: `${checkDone}/${checkTotal} 완료 · 서류 · 절차 · 마감`, c: 'var(--green)', bg: 'var(--green-soft)' },
  ]

  return (
    <div className="page">
      <section className="panel panel-a main-hero">
        <span className="eyebrow">{today}</span>
        <h1 className="page-title" style={{ margin: '12px 0 6px', fontSize: 36 }}>안녕하세요, {user?.name}님 👋</h1>
        <p className="muted" style={{ margin: 0, fontSize: 16 }}>
          {goals[0] ? <>{goals[0].name}까지 <b className="num">{man(remain)}</b> 남았어요. </> : null}무엇이든 물어보세요.
        </p>
        <form className="composer-box main-ask" style={{ maxWidth: 720 }} onSubmit={(e) => { e.preventDefault(); ask(q) }}>
          <input id="main-ask" aria-label="상담 질문 입력" value={q} onChange={(e) => setQ(e.target.value)} placeholder="예: 2년 뒤 독립하려면 매달 얼마씩 모아야 해?" />
          <button className="btn btn-blue btn-icon" aria-label="상담 시작" disabled={!q.trim()}><ArrowUp size={18} /></button>
        </form>
        <div className="chips scroll" style={{ marginTop: 12 }}>
          {sampleQuestions.map((c) => <button key={c} className="chip" onClick={() => ask(c)}>{c}</button>)}
        </div>
      </section>

      {dataError && <div style={{ marginTop: 16 }}><Notice tone="danger">{dataError}</Notice></div>}

      <div className="grid g3" style={{ marginTop: 16 }}>
        {goals.map((g, i) => {
          const p = pct(g.current, g.target)
          return (
            <Link to="/goals" key={g.id} className="card row" style={{ gap: 16 }}>
              <Ring value={p} size={64} color={goalColors[i]}><span style={{ fontSize: 22 }}>{goalEmoji[g.kind] ?? '🎯'}</span></Ring>
              <div style={{ minWidth: 0 }}>
                <div className="small faint">목표 {i + 1} · {g.kind}</div>
                <div style={{ fontWeight: 700, fontSize: 16 }}>{g.name}</div>
                <div className="small muted num">{man(g.current)} / {man(g.target)} · <b style={{ color: goalColors[i] }}>{p}%</b></div>
              </div>
            </Link>
          )
        })}
        {goals.length < 3 && (
          <Link to="/goals" className="card-flat row" style={{ gap: 14, borderStyle: 'dashed', boxShadow: 'none', background: 'transparent' }}>
            <div className="icon-tile" style={{ background: 'var(--purple-soft)', color: 'var(--purple)' }}><Target size={18} /></div>
            <div><div style={{ fontWeight: 650 }}>목표 추가하기</div><div className="small faint">최대 3개까지 관리할 수 있어요</div></div>
          </Link>
        )}
      </div>

      <SavedConsultations/>

      <div className="card" style={{ marginTop: 16 }}>
        <div className="card-head">
          <div>
            <h3 className="card-title"><Sparkles size={16} color="var(--primary)" />내 조건에 맞는 추천 전략</h3>
            <div className="xs faint" style={{ marginTop: 2 }}>프로필 기준 · 예·적금 + 청년정책 + 전세대출 조합</div>
          </div>
          <Link to="/chat?q=저장한 프로필로 맞춤 전략을 추천해줘" className="btn btn-sm">다시 추천받기</Link>
        </div>
        <div className="grid g3">
          {strategies.length === 0 && <div className="card-flat"><Notice tone="info">추천 전략을 계산하려면 DB에 저장된 소득·지출·자산·나이·지역 정보가 필요해요.</Notice></div>}
          {strategies.map((st, i) => {
            const badge = st.conditions.some((c) => c.m === 'fail') ? ['b-red', '일부 불충족'] : st.conditions.some((c) => c.m !== 'ok') ? ['b-amber', '일부 확인 필요'] : ['b-green', '조건 적합']
            return (
              <Link key={st.id} to={`/simulation?strategy=${st.id}`} className="strategy" style={{ boxShadow: 'none' }}>
                <div className="row between"><span style={{ fontSize: 22 }}>{['🏠', '💰', '🔑'][i]}</span><span className={`badge ${badge[0]}`}>{badge[1]}</span></div>
                <div><div style={{ fontWeight: 700 }}>{st.title}</div><div className="xs faint">{st.combo.join(' · ')}</div></div>
                <div className="row between small"><span className="num" style={{ fontWeight: 650, color: 'var(--primary)' }}>{st.expected}</span><ArrowRight size={14} color="var(--text-3)" /></div>
              </Link>
            )
          })}
        </div>
      </div>

      <nav className="grid g3" style={{ marginTop: 16 }} aria-label="주요 메뉴 바로가기">
        {menus.map((m) => (
          <Link key={m.to} to={m.to} className="card main-tile" style={{ flexDirection: 'row', alignItems: 'center' }}>
            <div className="icon-tile" style={{ background: m.bg, color: m.c }}><m.icon size={18} /></div>
            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={{ fontWeight: 700 }}>{m.t}</div>
              <div className="xs faint">{m.d}</div>
            </div>
            <ArrowRight size={16} color="var(--text-3)" />
          </Link>
        ))}
      </nav>
    </div>
  )
}
