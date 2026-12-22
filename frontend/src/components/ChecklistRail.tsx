import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { CalendarPlus, ListChecks, X } from 'lucide-react'
import { useStore } from '../store'
import { googleCalendarUrl } from '../data/schedule'

// 상담 화면 오른쪽 체크리스트. 상담 결과에 정책이 나오면 자동으로 만들어지고(Chat.tsx), 여기서 바로 체크한다.
// 레퍼런스: Notion 사이드 피크, Linear 이슈 상세 패널 — 본문을 떠나지 않고 옆에서 확인·체크
export default function ChecklistRail({ groupIds, fresh }: { groupIds: string[]; fresh: string[] }) {
  const { checklist, toggleCheck } = useStore()
  const groups = groupIds.map((id) => checklist.find((g) => g.id === id)).filter((g): g is NonNullable<typeof g> => !!g)
  const [open, setOpen] = useState(false)

  useEffect(() => { if (fresh.length) setOpen(true) }, [fresh.join('|')])
  useEffect(() => {
    const show = () => setOpen(true)
    window.addEventListener('finpath:open-checklist', show)
    return () => window.removeEventListener('finpath:open-checklist', show)
  }, [])

  const left = groups.reduce((a, g) => a + g.items.filter((i) => !i.done).length, 0)
  const body = (
    <>
      {groups.length === 0 && <p className="small muted" style={{ margin: '10px 0' }}>상담에서 청년정책을 추천받으면 자격·서류·절차가 여기에 자동으로 정리돼요.</p>}
      {groups.map((g) => {
        const done = g.items.filter((i) => i.done).length
        return (
          <div key={g.id} className={`cl-group ${fresh.includes(g.id) ? 'cl-new' : ''}`}>
            <div className="row between" style={{ alignItems: 'flex-start' }}>
              <h4>{g.title}</h4>
              <span className="xs faint num" style={{ whiteSpace: 'nowrap' }}>{done}/{g.items.length}</span>
            </div>
            <div className="row xs faint" style={{ gap: 8, marginBottom: 4 }}>
              <span>마감 {g.deadline}</span>
              {/^\d{4}-\d{2}-\d{2}$/.test(g.deadline) && (
                <a href={googleCalendarUrl({ id: g.id, date: g.deadline, title: `${g.title} 신청 마감`, kind: 'deadline', detail: `체크리스트 ${g.items.length - done}개 남음`, url: g.url })} target="_blank" rel="noreferrer" className="row" style={{ gap: 3, color: 'var(--primary)', fontWeight: 600 }}><CalendarPlus size={12} />캘린더</a>
              )}
            </div>
            {g.items.map((i) => (
              <label key={i.id} className={`cl-item ${i.done ? 'done' : ''}`}>
                <input type="checkbox" checked={i.done} onChange={() => toggleCheck(g.id, i.id)} />
                <span className="cl-kind">{i.kind}</span>
                <span>{i.label}</span>
              </label>
            ))}
          </div>
        )
      })}
    </>
  )

  return (
    <>
      <section className="card chat-checklist" style={{ padding: '16px 18px' }}>
        <div className="row between">
          <h3 className="card-title"><ListChecks size={15} />이번 상담 체크리스트</h3>
          <Link to="/checklist" className="xs faint">전체 보기</Link>
        </div>
        {groups.length > 0 && <div className="xs muted" style={{ marginTop: 4 }}>상담 결과에서 자동으로 만들었어요 · 남은 항목 {left}개</div>}
        {body}
      </section>

      {/* 좁은 화면: 오른쪽에서 열리는 패널 */}
      <div className="cl-dock chat-checklist-mobile">
        <button className="cl-fab" onClick={() => setOpen(true)}><ListChecks size={16} />체크리스트{left > 0 && <span className="cnt">{left}</span>}</button>
      </div>
      {open && (
        <div className="cl-panel chat-checklist-mobile" role="dialog" aria-label="이번 상담 체크리스트">
          <header><ListChecks size={16} /><b>이번 상담 체크리스트</b><button className="btn btn-ghost btn-icon btn-sm" style={{ marginLeft: 'auto' }} onClick={() => setOpen(false)} aria-label="닫기"><X size={16} /></button></header>
          <div className="body">{body}</div>
        </div>
      )}
    </>
  )
}
