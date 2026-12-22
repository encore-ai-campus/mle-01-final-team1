import { useEffect, type ReactNode } from 'react'
import { AlertTriangle, CheckCircle2, ExternalLink, FileText, HelpCircle, Info, X, XCircle } from 'lucide-react'
import type { InfoItem } from '../data/mock'

export function Modal({ open, onClose, children, title }: { open: boolean; onClose: () => void; children: ReactNode; title?: string }) {
  useEffect(() => {
    if (!open) return
    const h = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', h)
    return () => window.removeEventListener('keydown', h)
  }, [open, onClose])
  if (!open) return null
  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal" role="dialog" aria-modal="true" aria-label={title}>
        {title && (
          <div className="row between" style={{ marginBottom: 16 }}>
            <h3 style={{ margin: 0, fontSize: 'var(--fs-title)', letterSpacing: '-0.02em' }}>{title}</h3>
            <button className="btn btn-ghost btn-icon btn-sm" onClick={onClose} aria-label="닫기"><X size={18} /></button>
          </div>
        )}
        {children}
      </div>
    </div>
  )
}

export function Drawer({ open, onClose, children }: { open: boolean; onClose: () => void; children: ReactNode }) {
  useEffect(() => {
    if (!open) return
    const h = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', h)
    return () => window.removeEventListener('keydown', h)
  }, [open, onClose])
  if (!open) return null
  return (
    <div className="overlay drawer-overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="drawer" role="dialog" aria-modal="true">
        <div className="row" style={{ justifyContent: 'flex-end', marginBottom: 4 }}>
          <button className="btn btn-ghost btn-icon btn-sm" onClick={onClose} aria-label="닫기"><X size={18} /></button>
        </div>
        {children}
      </div>
    </div>
  )
}

export function Progress({ value, color = 'var(--primary)', height = 8 }: { value: number; color?: string; height?: number }) {
  return (
    <div className="progress" style={{ height }} role="progressbar" aria-valuenow={value} aria-valuemin={0} aria-valuemax={100}>
      <span style={{ width: `${Math.max(0, Math.min(100, value))}%`, background: color }} />
    </div>
  )
}

export function Ring({ value, size = 64, stroke = 7, color = 'var(--primary)', children }: { value: number; size?: number; stroke?: number; color?: string; children?: ReactNode }) {
  const r = (size - stroke) / 2
  const c = 2 * Math.PI * r
  return (
    <div className="ring" style={{ width: size, height: size }}>
      <svg width={size} height={size}>
        <circle cx={size / 2} cy={size / 2} r={r} stroke="var(--bg-sunken)" strokeWidth={stroke} fill="none" />
        <circle cx={size / 2} cy={size / 2} r={r} stroke={color} strokeWidth={stroke} fill="none" strokeLinecap="round"
          strokeDasharray={c} strokeDashoffset={c * (1 - value / 100)} style={{ transition: 'stroke-dashoffset .8s cubic-bezier(.2,.8,.2,1)' }} />
      </svg>
      <div className="ring-label">{children}</div>
    </div>
  )
}

export type Match = 'ok' | 'check' | 'fail' | 'unknown'
const matchMeta: Record<Match, { label: string; cls: string; Icon: typeof CheckCircle2 }> = {
  ok: { label: '충족', cls: 'b-green', Icon: CheckCircle2 },
  check: { label: '추가 확인', cls: 'b-amber', Icon: HelpCircle },
  fail: { label: '불충족', cls: 'b-red', Icon: XCircle },
  unknown: { label: '판단 불가', cls: 'b-gray', Icon: HelpCircle },
}
export function MatchBadge({ m }: { m: Match }) {
  const { label, cls, Icon } = matchMeta[m]
  return <span className={`badge ${cls}`}><Icon size={13} />{label}</span>
}
export function MatchIcon({ m }: { m: Match }) {
  const { Icon } = matchMeta[m]
  const color = m === 'ok' ? 'var(--green)' : m === 'check' ? 'var(--amber)' : m === 'fail' ? 'var(--red)' : 'var(--text-3)'
  return <Icon size={16} color={color} style={{ flexShrink: 0 }} />
}

export function FreshBadge({ f }: { f: InfoItem['freshness'] }) {
  if (f === 'ok') return <span className="badge b-green"><span className="dot" />최신</span>
  if (f === 'stale') return <span className="badge b-amber"><AlertTriangle size={12} />갱신 필요</span>
  return <span className="badge b-gray"><HelpCircle size={12} />확인 불가</span>
}

export function SourceRow({ name, doc, url, baseDate }: { name: string; doc: string; url: string; baseDate: string }) {
  return (
    <div className="source">
      <FileText size={15} style={{ marginTop: 1, color: 'var(--text-3)', flexShrink: 0 }} />
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ fontWeight: 600 }}>{name} · {doc}</div>
        <div className="faint">기준일 {baseDate}</div>
      </div>
      <a href={url} target="_blank" rel="noreferrer" className="row" style={{ gap: 4, color: 'var(--primary)', fontWeight: 600 }}>
        원문 <ExternalLink size={12} />
      </a>
    </div>
  )
}

export function Notice({ tone = 'info', children }: { tone?: 'info' | 'warn' | 'ok' | 'danger'; children: ReactNode }) {
  const map = {
    info: { bg: 'var(--primary-soft)', c: 'var(--primary)', I: Info },
    warn: { bg: 'var(--amber-soft)', c: 'var(--amber)', I: AlertTriangle },
    ok: { bg: 'var(--green-soft)', c: 'var(--green)', I: CheckCircle2 },
    danger: { bg: 'var(--red-soft)', c: 'var(--red)', I: XCircle },
  }[tone]
  return (
    <div className="notice" style={{ background: map.bg }}>
      <map.I size={16} color={map.c} />
      <div style={{ color: 'var(--text)' }}>{children}</div>
    </div>
  )
}

export function ScenarioTag() {
  return <span className="badge b-purple" title="시뮬레이션 가정값은 프로필·가입상품에 자동 저장되지 않습니다 (NFR-010)">가정값 · 자동 저장 안 됨</span>
}

/* Multi-hop 그래프 경로 시각화 (FR-012, FR-018) */
export type GNode = { id: string; label: string; type: 'user' | 'goal' | 'product' | 'policy' | 'housing' | 'cond' | 'doc' }
export type GEdge = { from: string; to: string; label: string }
const nodeColor: Record<GNode['type'], string> = {
  user: '#0e1424', goal: '#7c6cf2', product: '#437cef', policy: '#2f9e6a', housing: '#e05a9a', cond: '#c27803', doc: '#8a8f9c',
}
const nodeKind: Record<GNode['type'], string> = { user: 'User', goal: 'Goal', product: 'Product', policy: 'Policy', housing: 'Housing', cond: 'Condition', doc: 'Document' }

export function GraphPath({ columns, edges, height = 230 }: { columns: GNode[][]; edges: GEdge[]; height?: number }) {
  const colW = 140
  const w = columns.length * colW
  const pos: Record<string, { x: number; y: number }> = {}
  columns.forEach((col, ci) => {
    const gap = height / (col.length + 1)
    col.forEach((n, ni) => { pos[n.id] = { x: ci * colW + colW / 2, y: gap * (ni + 1) } })
  })
  const all = columns.flat()
  return (
    <div className="graph-wrap">
      <svg width={w} height={height} viewBox={`0 0 ${w} ${height}`} role="img" aria-label="지식 그래프 추론 경로" style={{ display: 'block', margin: '0 auto', minWidth: w }}>
        <defs>
          <marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M0,0 L10,5 L0,10 z" fill="var(--text-3)" />
          </marker>
        </defs>
        {edges.map((e, i) => {
          const a = pos[e.from], b = pos[e.to]
          if (!a || !b) return null
          const x1 = a.x + 50, x2 = b.x - 52
          const mx = (x1 + x2) / 2
          return (
            <g key={i}>
              <path d={`M${x1},${a.y} C${mx},${a.y} ${mx},${b.y} ${x2},${b.y}`} fill="none" stroke="var(--border-strong)" strokeWidth={1.5} markerEnd="url(#arr)" />
            </g>
          )
        })}
        {all.map((n) => {
          const p = pos[n.id]
          return (
            <g key={n.id} transform={`translate(${p.x - 50}, ${p.y - 19})`}>
              <rect width={100} height={38} rx={11} fill="var(--bg-elev)" stroke={nodeColor[n.type]} strokeOpacity={0.55} strokeWidth={1.3} />
              <circle cx={12} cy={19} r={4} fill={nodeColor[n.type]} />
              <text x={22} y={15} fontSize={8.5} fill="var(--text-3)" fontWeight={600}>{nodeKind[n.type]}</text>
              <text x={22} y={28} fontSize={11} fill="var(--text)" fontWeight={650}>{n.label.length > 7 ? n.label.slice(0, 7) + '…' : n.label}</text>
              <title>{n.label}</title>
            </g>
          )
        })}
        {edges.map((e, i) => {
          const a = pos[e.from], b = pos[e.to]
          if (!a || !b) return null
          const mx = (a.x + 50 + b.x - 52) / 2
          return <text key={'l' + i} x={mx} y={(a.y + b.y) / 2 - 5} textAnchor="middle" fontSize={7.5} fill="var(--text-3)" fontWeight={700} style={{ paintOrder: 'stroke', stroke: 'var(--bg-sunken)', strokeWidth: 3 }}>{e.label}</text>
        })}
      </svg>
    </div>
  )
}
