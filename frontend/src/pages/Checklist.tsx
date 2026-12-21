import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ArrowLeft, Check, CalendarDays, ExternalLink, Pencil, Trash2 } from 'lucide-react'
import { pct, useStore } from '../store'
import { Progress, Ring } from '../components/ui'
import { hasChatSession } from '../chatSession'

// FR-016 목표·상품·정책 신청 준비 체크리스트
const kindCls = { 자격: 'b-blue', 서류: 'b-purple', 절차: 'b-teal' } as const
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
          <p className="page-sub">온통청년 정책 데이터의 자격조건·제출서류·신청방법·마감일로 만든 체크리스트예요.</p>
        </div>
        {hasChatSession(user?.id) && <Link to="/chat" className="btn"><ArrowLeft size={15} />상담으로 돌아가기</Link>}
      </div>
      <div className="grid" style={{ gridTemplateColumns: 'minmax(0,1fr) minmax(0,2.2fr)' }}>
        <div className="card" style={{ alignSelf: 'start', textAlign: 'center' }}>
          <Ring value={pct(done, all.length)} size={130} stroke={11} color="var(--green)">
            <div className="num" style={{ fontSize: 28, fontWeight: 750 }}>{pct(done, all.length)}%</div>
            <div className="xs faint">{done}/{all.length} 완료</div>
          </Ring>
          <div className="divider" />
          {checklist.map((g) => {
            const d = g.items.filter((i) => i.done).length
            return (
              <div key={g.id} style={{ textAlign: 'left', marginBottom: 12 }}>
                <div className="row between small"><span style={{ fontWeight: 600 }}>{g.title}</span><span className="num faint">{d}/{g.items.length}</span></div>
                <Progress value={pct(d, g.items.length)} color="var(--green)" height={6} />
              </div>
            )
          })}
        </div>
        <div className="stack" style={{ gap: 16 }}>
          {checklist.map((g) => (
            <div key={g.id} className="card">
              <div className="card-head">
                <div>
                  <h3 className="card-title">{g.title}</h3>
                  <div className="row small faint" style={{ gap: 6, marginTop: 4 }}><CalendarDays size={13} />{g.deadline === '상시' ? '상시 신청' : g.deadline === '미확인' ? '신청 기간 확인 필요' : `마감 ${g.deadline}`}{g.deadline !== '상시' && g.deadline !== '미확인' && dday(g.deadline)}</div>
                </div>
                <div className="row checklist-card-actions">
                  {g.url && <a href={g.url} target="_blank" rel="noreferrer" className="btn btn-sm">공식 URL <ExternalLink size={12} /></a>}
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
                  <span className={`badge ${kindCls[i.kind]}`}>{i.kind}</span>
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
