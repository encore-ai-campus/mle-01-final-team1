// 일정 모음: 체크리스트 마감일 · 목표 기한 · 적금 납입일을 한 목록으로 만든다.
// 캘린더 연동은 백엔드 없이 가능한 두 가지 방식만 쓴다.
//  1) Google 캘린더 "일정 추가" 링크 (calendar.google.com/calendar/render?action=TEMPLATE, 로그인 화면에서 사용자가 저장)
//  2) .ics 파일 내보내기 (RFC 5545, 애플·아웃룩·구글 캘린더 가져오기)
// 자동 동기화(OAuth로 사용자 캘린더에 직접 쓰기)는 서버가 필요해 이번 범위에서 제외.
import type { ChecklistGroup, Goal, HeldProduct } from './mock'

export type EventKind = 'deadline' | 'goal' | 'saving'
export type ScheduleEvent = { id: string; date: string; title: string; kind: EventKind; detail: string; link?: string; url?: string }

export const kindLabel: Record<EventKind, string> = { deadline: '신청 마감', goal: '목표 기한', saving: '적금 납입' }

const ymd = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
const isDate = (s: string | null | undefined): s is string => !!s && /^\d{4}-\d{2}-\d{2}$/.test(s)

export function buildSchedule(checklist: ChecklistGroup[], goals: Goal[], held: HeldProduct[], from = new Date(), months = 6): ScheduleEvent[] {
  const out: ScheduleEvent[] = []
  for (const g of checklist) {
    if (!isDate(g.deadline)) continue
    const left = g.items.filter((i) => !i.done).length
    out.push({ id: `dl-${g.id}`, date: g.deadline, title: `${g.title} 신청 마감`, kind: 'deadline', detail: left ? `체크리스트 ${left}개 남음` : '체크리스트 완료', link: '/checklist', url: g.url })
  }
  for (const g of goals) {
    if (!isDate(g.targetDate ?? null)) continue
    out.push({ id: `goal-${g.id}`, date: g.targetDate!, title: `${g.name} 목표 기한`, kind: 'goal', detail: `목표 ${Math.round(g.target / 10_000).toLocaleString('ko-KR')}만원`, link: '/goals' })
  }
  for (const h of held) {
    const day = Number(h.joinedAt.slice(8, 10)) || 25
    for (let m = 0; m < months; m++) {
      const d = new Date(from.getFullYear(), from.getMonth() + m, Math.min(day, 28))
      out.push({ id: `sv-${h.id}-${m}`, date: ymd(d), title: `${h.name} 납입`, kind: 'saving', detail: `${h.bank} · 월 ${Math.round(h.monthly / 10_000)}만원`, link: '/profile' })
    }
  }
  return out.sort((a, b) => a.date.localeCompare(b.date))
}

export function daysUntil(date: string, today = new Date()) {
  const t = new Date(`${date}T00:00:00`)
  const base = new Date(today.getFullYear(), today.getMonth(), today.getDate())
  return Math.round((t.getTime() - base.getTime()) / 86_400_000)
}
export const ddayText = (n: number) => (n === 0 ? 'D-DAY' : n > 0 ? `D-${n}` : `D+${-n}`)

const compact = (date: string) => date.replace(/-/g, '')
const nextDay = (date: string) => { const d = new Date(`${date}T00:00:00`); d.setDate(d.getDate() + 1); return compact(ymd(d)) }

export function googleCalendarUrl(e: ScheduleEvent) {
  const p = new URLSearchParams({
    action: 'TEMPLATE',
    text: `[Y:Fin] ${e.title}`,
    dates: `${compact(e.date)}/${nextDay(e.date)}`,
    details: [e.detail, e.url ? `공식 안내: ${e.url}` : ''].filter(Boolean).join('\n'),
  })
  return `https://calendar.google.com/calendar/render?${p.toString()}`
}

const esc = (s: string) => s.replace(/\\/g, '\\\\').replace(/;/g, '\\;').replace(/,/g, '\\,').replace(/\n/g, '\\n')
export function toIcs(events: ScheduleEvent[]) {
  const stamp = new Date().toISOString().replace(/[-:]/g, '').replace(/\.\d{3}/, '')
  const lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//CashCatch//Y:Fin//KO', 'CALSCALE:GREGORIAN', 'X-WR-CALNAME:Y:Fin 금융 일정']
  for (const e of events) {
    lines.push('BEGIN:VEVENT', `UID:${e.id}@yfin`, `DTSTAMP:${stamp}`, `DTSTART;VALUE=DATE:${compact(e.date)}`, `DTEND;VALUE=DATE:${nextDay(e.date)}`,
      `SUMMARY:${esc(`[Y:Fin] ${e.title}`)}`, `DESCRIPTION:${esc([e.detail, e.url ? `공식 안내: ${e.url}` : ''].filter(Boolean).join('\n'))}`)
    if (e.kind === 'deadline') lines.push('BEGIN:VALARM', 'TRIGGER:-P3D', 'ACTION:DISPLAY', `DESCRIPTION:${esc(e.title)} 3일 전`, 'END:VALARM')
    lines.push('END:VEVENT')
  }
  lines.push('END:VCALENDAR')
  return lines.join('\r\n')
}

export function downloadIcs(events: ScheduleEvent[], name = 'yfin-schedule.ics') {
  const blob = new Blob([toIcs(events)], { type: 'text/calendar;charset=utf-8' })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(a.href), 1000)
}
