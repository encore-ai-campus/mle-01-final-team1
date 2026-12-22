import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { CalendarPlus, ChevronLeft, ChevronRight, Download, ExternalLink } from 'lucide-react'
import { useStore } from '../store'
import { buildSchedule, daysUntil, ddayText, downloadIcs, googleCalendarUrl, kindLabel, type EventKind, type ScheduleEvent } from '../data/schedule'

// 레퍼런스: Google 캘린더 월간 보기(7열 격자, 칸 안 이벤트 막대). 연동은 "구글 캘린더에 추가" 링크 + .ics 내보내기.
const DOW = ['일', '월', '화', '수', '목', '금', '토']
const ymd = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`

export default function CalendarPage() {
  const { checklist, goals, heldProducts, toast } = useStore()
  const [cursor, setCursor] = useState(() => { const d = new Date(); return new Date(d.getFullYear(), d.getMonth(), 1) })
  const [filter, setFilter] = useState<Record<EventKind, boolean>>({ deadline: true, goal: true, saving: true })
  const [sel, setSel] = useState<ScheduleEvent | null>(null)
  const all = useMemo(() => buildSchedule(checklist, goals, heldProducts, new Date(), 12), [checklist, goals, heldProducts])
  const events = all.filter((e) => filter[e.kind])
  const todayKey = ymd(new Date())

  const start = new Date(cursor); start.setDate(1 - cursor.getDay())
  const cells = Array.from({ length: 42 }, (_, i) => { const d = new Date(start); d.setDate(start.getDate() + i); return d })
  const byDay = new Map<string, ScheduleEvent[]>()
  for (const e of events) byDay.set(e.date, [...(byDay.get(e.date) || []), e])
  const upcoming = events.filter((e) => daysUntil(e.date) >= 0).slice(0, 8)

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1 className="page-title">일정 캘린더</h1>
          <p className="page-sub">신청 마감, 목표 기한, 적금 납입일을 한곳에서 보고 내 캘린더로 옮길 수 있어요.</p>
        </div>
        <div className="row">
          <button className="btn" onClick={() => { downloadIcs(events); toast(`${events.length}개 일정을 .ics 파일로 내보냈어요`) }}><Download size={15} />.ics 내보내기</button>
        </div>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0,1fr) 320px', gap: 16, alignItems: 'start' }}>
        <section className="card" style={{ padding: 0, overflow: 'hidden' }}>
          <div className="board-toolbar">
            <button className="btn btn-sm btn-icon" aria-label="이전 달" onClick={() => setCursor(new Date(cursor.getFullYear(), cursor.getMonth() - 1, 1))}><ChevronLeft size={16} /></button>
            <b style={{ fontSize: 'var(--fs-title)', fontWeight: 700, minWidth: 120, textAlign: 'center' }}>{cursor.getFullYear()}년 {cursor.getMonth() + 1}월</b>
            <button className="btn btn-sm btn-icon" aria-label="다음 달" onClick={() => setCursor(new Date(cursor.getFullYear(), cursor.getMonth() + 1, 1))}><ChevronRight size={16} /></button>
            <button className="btn btn-sm" onClick={() => { const d = new Date(); setCursor(new Date(d.getFullYear(), d.getMonth(), 1)) }}>오늘</button>
            <div className="row" style={{ marginLeft: 'auto', gap: 12 }}>
              {(Object.keys(kindLabel) as EventKind[]).map((k) => (
                <label key={k} className="row small" style={{ gap: 6, cursor: 'pointer' }}>
                  <input type="checkbox" checked={filter[k]} onChange={() => setFilter((f) => ({ ...f, [k]: !f[k] }))} style={{ accentColor: 'var(--primary)' }} />
                  <span className={`ev ${k}`} style={{ display: 'inline', margin: 0 }}>{kindLabel[k]}</span>
                </label>
              ))}
            </div>
          </div>
          <div className="cal">
            {DOW.map((d) => <div key={d} className="dow">{d}</div>)}
            {cells.map((d) => {
              const key = ymd(d)
              const list = byDay.get(key) || []
              return (
                <div key={key} className={`${d.getMonth() !== cursor.getMonth() ? 'out' : ''} ${key === todayKey ? 'today' : ''}`}>
                  <span className="d" style={{ color: d.getDay() === 0 ? '#c93a3a' : undefined }}>{d.getDate()}</span>
                  {list.slice(0, 3).map((e) => <button key={e.id} className={`ev ${e.kind}`} title={e.title} onClick={() => setSel(e)}>{e.title}</button>)}
                  {list.length > 3 && <span className="xs faint">+{list.length - 3}개</span>}
                </div>
              )
            })}
          </div>
        </section>

        <aside style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          {sel && (
            <section className="card">
              <span className={`ev ${sel.kind}`} style={{ display: 'inline-block', width: 'auto' }}>{kindLabel[sel.kind]}</span>
              <h3 style={{ margin: '10px 0 4px', fontSize: 'var(--fs-lead)' }}>{sel.title}</h3>
              <div className="small muted">{sel.date} · {ddayText(daysUntil(sel.date))}</div>
              <div className="small" style={{ marginTop: 8 }}>{sel.detail}</div>
              <div className="stack" style={{ gap: 8, marginTop: 14 }}>
                <a className="btn btn-sm btn-block" href={googleCalendarUrl(sel)} target="_blank" rel="noreferrer"><CalendarPlus size={14} />Google 캘린더에 추가</a>
                <button className="btn btn-sm btn-block" onClick={() => downloadIcs([sel], `yfin-${sel.date}.ics`)}><Download size={14} />이 일정만 .ics로 받기</button>
                {sel.link && <Link className="btn btn-sm btn-block" to={sel.link}>관련 화면으로 이동</Link>}
                {sel.url && <a className="btn btn-sm btn-block" href={sel.url} target="_blank" rel="noreferrer">공식 안내 <ExternalLink size={13} /></a>}
              </div>
            </section>
          )}
          <section className="card">
            <div className="section-title"><h3>다가오는 일정</h3></div>
            <div className="side-list">
              {upcoming.length === 0 && <div className="small muted">예정된 일정이 없어요.</div>}
              {upcoming.map((e) => {
                const d = daysUntil(e.date)
                return (
                  <div key={e.id} style={{ cursor: 'pointer' }} onClick={() => { setSel(e); setCursor(new Date(Number(e.date.slice(0, 4)), Number(e.date.slice(5, 7)) - 1, 1)) }}>
                    <span className={`dday ${d <= 7 && e.kind === 'deadline' ? 'soon' : ''}`}>{ddayText(d)}</span>
                    <div style={{ minWidth: 0, flex: 1 }}><div style={{ fontWeight: 600 }}>{e.title}</div><div className="xs faint">{kindLabel[e.kind]} · {e.date}</div></div>
                    <a href={googleCalendarUrl(e)} target="_blank" rel="noreferrer" onClick={(ev) => ev.stopPropagation()} title="Google 캘린더에 추가" aria-label="Google 캘린더에 추가" style={{ color: 'var(--text-3)' }}><CalendarPlus size={16} /></a>
                  </div>
                )
              })}
            </div>
          </section>
          <section className="card small muted" style={{ lineHeight: 1.6 }}>
            <b style={{ color: 'var(--text)' }}>캘린더 연동 방식</b>
            <div style={{ marginTop: 6 }}>Google 캘린더에 추가: 일정 저장 화면이 새 창으로 열려요. 저장은 내 구글 계정에서 직접 눌러요.</div>
            <div style={{ marginTop: 4 }}>.ics 내보내기: 애플 캘린더, 아웃룩, 구글 캘린더 모두 가져올 수 있어요. 신청 마감은 3일 전 알림이 같이 들어가요.</div>
          </section>
        </aside>
      </div>
    </div>
  )
}
