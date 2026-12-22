import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ArrowLeft, Check, CalendarDays, CalendarPlus, ExternalLink, Pencil, Trash2 } from 'lucide-react'
import { pct, useStore } from '../store'
import { googleCalendarUrl } from '../data/schedule'
import { hasChatSession } from '../chatSession'

// FR-016 목표·상품·정책 신청 준비 체크리스트
const dday = (d: string) => {
  const n = Math.ceil((new Date(d + 'T23:59:59').getTime() - Date.now()) / 86_400_000)
  return n < 0 ? ' · 마감됨' : ` · D-${n}`
}

export default function Checklist() {
  const { checklist, toggleCheck, renameCheck, removeChecklist, user } = useStore()
  const [editing, setEditing] = useState<string | null>(null)
  const [draft, setDraft] = useState('')
  const saveEdit = (gid: string, iid: string) => {
    if (!draft.trim()) return
    renameCheck(gid, iid, draft)
    setEditing(null)
  }
  const all = checklist.flatMap((g) => g.items)
  const done = all.filter((i) => i.done).length
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1 className="page-title">신청 체크리스트</h1>
          <p className="page-sub">상담에서 추천받은 정책의 자격·서류·절차가 자동으로 모여요. 마감일은 캘린더로 옮길 수 있어요.</p>
        </div>
        <div className="row">
          <Link to="/calendar" className="btn"><CalendarDays size={15} />일정 캘린더</Link>
          {hasChatSession(user?.id) && <Link to="/chat" className="btn"><ArrowLeft size={15} />상담으로 돌아가기</Link>}
        </div>
      </div>
      <div className="grid" style={{ gridTemplateColumns: 'minmax(0,1fr) minmax(0,2.2fr)' }}>
        <div className="card" style={{ alignSelf: 'start', position: 'sticky', top: 78 }}>
          <div className="stat-label" style={{ textAlign: 'left' }}>전체 진행</div>
          <div className="row between" style={{ alignItems: 'baseline', marginTop: 4 }}><span className="num" style={{ fontSize: 'var(--fs-page)', fontWeight: 800 }}>{pct(done, all.length)}%</span><span className="small muted num">{done}/{all.length} 완료</span></div>
          <div className="bar" style={{ marginTop: 8 }}><span style={{ width: `${pct(done, all.length)}%` }} /></div>
          <div className="divider" />
          {checklist.map((g) => {
            const d = g.items.filter((i) => i.done).length
            return (
              <a key={g.id} href={`#cl-${g.id}`} onClick={(e) => { e.preventDefault(); document.getElementById(`cl-${g.id}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' }) }} style={{ display: 'block', textAlign: 'left', marginBottom: 12 }}>
                <div className="row between small"><span style={{ fontWeight: 600 }}>{g.title}</span><span className="num faint">{d}/{g.items.length}</span></div>
                <div className="bar" style={{ marginTop: 6 }}><span style={{ width: `${pct(d, g.items.length)}%` }} /></div>
              </a>
            )
          })}
        </div>
        <div className="stack" style={{ gap: 16 }}>
          {checklist.map((g) => (
            <div key={g.id} id={`cl-${g.id}`} className="card" style={{ scrollMarginTop: 78 }}>
              <div className="card-head">
                <div>
                  <h3 className="card-title">{g.title}</h3>
                  <div className="row small faint" style={{ gap: 6, marginTop: 4 }}><CalendarDays size={13} />{g.deadline === '상시' ? '상시 신청' : g.deadline === '미확인' ? '신청 기간 확인 필요' : `마감 ${g.deadline}`}{g.deadline !== '상시' && g.deadline !== '미확인' && dday(g.deadline)}</div>
                </div>
                <div className="row checklist-card-actions">
                  {/^\d{4}-\d{2}-\d{2}$/.test(g.deadline) && <a href={googleCalendarUrl({ id: g.id, date: g.deadline, title: `${g.title} 신청 마감`, kind: 'deadline', detail: `체크리스트 ${g.items.filter((x) => !x.done).length}개 남음`, url: g.url })} target="_blank" rel="noreferrer" className="btn btn-sm"><CalendarPlus size={13} />캘린더에 추가</a>}
                  {g.url && <a href={g.url} target="_blank" rel="noreferrer" className="btn btn-sm">공식 공고 <ExternalLink size={12} /></a>}
                  <button type="button" className="btn btn-sm" aria-label={`${g.title} 체크리스트 삭제`} onClick={() => {
                    if (window.confirm(`‘${g.title}’ 체크리스트와 체크 상태를 삭제할까요?`)) {
                      removeChecklist(g.id)
                      setEditing(null)
                    }
                  }}><Trash2 size={14} />삭제</button>
                </div>
              </div>
              {g.items.map((i) => (
                <div key={i.id} className="list-row checklist-row">
                  <button type="button" className={`check checklist-toggle ${i.done ? 'on' : ''}`} role="checkbox" aria-checked={i.done} aria-label={`${i.label} ${i.done ? '완료 취소' : '완료'}`} onClick={() => toggleCheck(g.id, i.id)}>{i.done && <Check size={13} strokeWidth={3} />}</button>
                  <div className="checklist-row-content">
                    {editing === i.id ? (
                      <div className="checklist-edit-controls">
                        <input className="input" aria-label="체크리스트 항목 수정" autoFocus maxLength={300} value={draft} onChange={e => setDraft(e.target.value)} onKeyDown={e => {
                          if (e.key === 'Enter') saveEdit(g.id, i.id)
                          if (e.key === 'Escape') setEditing(null)
                        }} />
                        <button type="button" className="btn btn-sm btn-primary" disabled={!draft.trim()} onClick={() => saveEdit(g.id, i.id)}>저장</button>
                        <button type="button" className="btn btn-sm" onClick={() => setEditing(null)}>취소</button>
                      </div>
                    ) : <button type="button" className={`checklist-row-label ${i.done ? 'is-done' : ''}`} onClick={() => toggleCheck(g.id, i.id)}>{i.label}</button>}
                    {i.edited && <span className="checklist-edited-note">직접 수정한 준비 메모</span>}
                    {(i.detail || i.originalLabel) && <details className="checklist-row-detail"><summary>원문 보기</summary>{i.originalLabel && <p>{i.originalLabel}</p>}{i.detail && <p>{i.detail}</p>}</details>}
                  </div>
                  <span className="tag-txt" style={{ width: 32, textAlign: 'right' }}>{i.kind}</span>
                  {editing !== i.id && <button type="button" className="btn btn-ghost btn-icon btn-sm checklist-edit-button" aria-label={`${i.label} 수정`} onClick={() => { setEditing(i.id); setDraft(i.label) }}><Pencil size={15} /></button>}
                </div>
              ))}
            </div>
          ))}
          <div className="xs faint">체크리스트는 신청 준비를 돕기 위한 것으로, 정책 신청을 자동으로 제출하지 않아요. 원문에 제출서류가 없는 정책은 공식 공고에서 확인해 주세요.</div>
        </div>
      </div>
    </div>
  )
}
