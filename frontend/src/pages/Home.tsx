import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ArrowUp, ChevronRight } from 'lucide-react'
import { buildSchedule, daysUntil, ddayText, kindLabel } from '../data/schedule'
import { man, pct, pctLabel, useStore } from '../store'
import { Notice } from '../components/ui'
import SavedConsultations from '../components/SavedConsultations'

// 홈 구성 레퍼런스: Copilot Money 대시보드(상단 숫자 한 줄 → 왼쪽 진행 목록 → 오른쪽 다가오는 일정)
// 예시 질문: 저장된 프로필을 쓰는 상담 유형별로 하나씩 (자체 작성 문구)
const sampleQuestions = [
  { label: '같이 추천', q: '매달 40만원씩 2년 모을 건데, 적금이랑 내가 받을 수 있는 청년 지원 같이 알려줘' },
  { label: '자격 확인', q: '내 나이랑 소득이면 받을 수 있는 청년 정책 자격 확인해줘' },
  { label: '갈아타기', q: '월 30만원씩 넣는 2년 만기 적금(연 3.5%)을 10개월째 넣고 있어. 계속 유지할까, 해지하고 갈아탈까?' },
]

export default function Home() {
  const { user, profile, goals, checklist, heldProducts, dataError } = useStore()
  const nav = useNavigate()
  const [q, setQ] = useState('')
  const ask = (text: string) => { if (text.trim()) nav('/chat?q=' + encodeURIComponent(text.trim())) }
  const checkTotal = checklist.reduce((a, g) => a + g.items.length, 0)
  const checkDone = checklist.reduce((a, g) => a + g.items.filter((i) => i.done).length, 0)
  const today = new Date().toLocaleDateString('ko-KR', { month: 'long', day: 'numeric', weekday: 'long' })
  const upcoming = buildSchedule(checklist, goals, heldProducts).filter((e) => daysUntil(e.date) >= 0).slice(0, 5)

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <div className="xs faint" style={{ fontWeight: 600 }}>{today}</div>
          <h1 className="page-title" style={{ marginTop: 4 }}>{user?.name}님, 오늘 확인할 내용이에요</h1>
        </div>
      </div>

      <form className="ask-bar" onSubmit={(e) => { e.preventDefault(); ask(q) }}>
        <input aria-label="상담 질문 입력" value={q} onChange={(e) => setQ(e.target.value)} placeholder="피니에게 물어보세요. 예: 2년 뒤 독립하려면 매달 얼마씩 모아야 해?" />
        <button className="btn btn-blue btn-icon" aria-label="상담 시작" disabled={!q.trim()}><ArrowUp size={18} /></button>
      </form>
      <div className="q-links q-links-labeled">{sampleQuestions.map((c) => <button key={c.label} type="button" onClick={() => ask(c.q)}><span className="q-label">{c.label}</span>{c.q}</button>)}</div>

      {dataError && <div style={{ marginTop: 16 }}><Notice tone="danger">{dataError}</Notice></div>}

      <div className="kpi-row" style={{ marginTop: 20 }}>
        <div><div className="stat-label">월 실수령액</div><div className="v num">{man(profile.monthlyIncome)}</div><div className="s">생활비 {man(profile.monthlyExpense)}</div></div>
        <div><div className="stat-label">월 저축 가능액</div><div className="v num">{man(profile.monthlySavable)}</div><div className="s">프로필 기준</div></div>
        <div><div className="stat-label">가용 자산</div><div className="v num">{man(profile.savings)}</div><div className="s">총자산 {man(profile.assets)}</div></div>
        <div><div className="stat-label">신청 준비</div><div className="v num">{checkDone}/{checkTotal}</div><div className="s">체크리스트 완료 항목</div></div>
      </div>

      <div className="home-grid" style={{ marginTop: 16 }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16, minWidth: 0 }}>
          <section className="card">
            <div className="section-title"><h3>목표 진행</h3><Link to="/goals">목표 관리 <ChevronRight size={12} style={{ verticalAlign: -1 }} /></Link></div>
            {goals.length === 0 && <p className="small muted">아직 목표가 없어요. <Link to="/goals" style={{ color: 'var(--primary)', fontWeight: 600 }}>목표 추가하기</Link></p>}
            {goals.map((g) => {
              const p = pct(g.current, g.target)
              return (
                <Link to="/goals" key={g.id} className="goal-line">
                  <div><div style={{ fontWeight: 650 }}>{g.name}</div><div className="xs faint">{g.kind}{g.targetDate ? ` · ${g.targetDate.slice(0, 7)}까지` : ''}</div></div>
                  <div><div className="bar"><span style={{ width: `${p}%` }} /></div><div className="xs muted num" style={{ marginTop: 6 }}>{man(g.current)} / {man(g.target)}</div></div>
                  <div className="num" style={{ textAlign: 'right', fontWeight: 750, fontSize: 'var(--fs-title)' }}>{pctLabel(g.current, g.target)}</div>
                </Link>
              )
            })}
          </section>

          {/* 상품·정책 조합 전략 표는 백엔드 조합 결과가 생기면 다시 넣기(12-21 유진 결정, 기존 목업 strategiesFor 제거) */}
          <SavedConsultations compact />
        </div>

        <aside style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <section className="card">
            <div className="section-title"><h3>다가오는 일정</h3><Link to="/calendar">캘린더 <ChevronRight size={12} style={{ verticalAlign: -1 }} /></Link></div>
            {upcoming.length === 0 && <p className="small muted">예정된 일정이 없어요.</p>}
            <div className="side-list">
              {upcoming.map((e) => {
                const d = daysUntil(e.date)
                return (
                  <Link key={e.id} to="/calendar">
                    <span className={`dday ${d <= 7 && e.kind === 'deadline' ? 'soon' : ''}`}>{ddayText(d)}</span>
                    <div style={{ minWidth: 0 }}><div style={{ fontWeight: 600 }}>{e.title}</div><div className="xs faint">{kindLabel[e.kind]} · {e.date}</div></div>
                  </Link>
                )
              })}
            </div>
          </section>

          <section className="card">
            <div className="section-title"><h3>신청 체크리스트</h3><Link to="/checklist">전체 <ChevronRight size={12} style={{ verticalAlign: -1 }} /></Link></div>
            {checklist.length === 0 && <p className="small muted">상담에서 정책을 추천받으면 자동으로 만들어져요.</p>}
            <div className="side-list">
              {checklist.slice(0, 4).map((g) => {
                const done = g.items.filter((i) => i.done).length
                return (
                  <Link key={g.id} to="/checklist" style={{ flexDirection: 'column', gap: 6 }}>
                    <div className="row between" style={{ width: '100%' }}><b style={{ fontWeight: 600 }}>{g.title}</b><span className="xs faint num">{done}/{g.items.length}</span></div>
                    <div className="bar" style={{ width: '100%' }}><span style={{ width: `${pct(done, g.items.length)}%` }} /></div>
                  </Link>
                )
              })}
            </div>
          </section>
        </aside>
      </div>
    </div>
  )
}
