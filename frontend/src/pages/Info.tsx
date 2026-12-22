import { useMemo, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { Search } from 'lucide-react'
import { DATA_INFO, DATA_VERSION, infoItems, type InfoCategory, type InfoItem } from '../data/mock'

// SCR-005 금융 정보 (FR-006, FR-009, FR-010, FR-017 / NFR-005)
// 목록은 게시판형 표. 레퍼런스: 금융상품한눈에 상품 비교 목록, 온통청년 정책 목록
export const catLabel: Record<InfoCategory, string> = { deposit: '정기예금', saving: '적금', loan: '전세자금대출', policy: '청년정책' }
const tabs: ('all' | InfoCategory)[] = ['all', 'saving', 'deposit', 'loan', 'policy']
const PAGE = 12

export const condValue = (i: InfoItem, prefix: string) => i.conditions.find((c) => c.label.startsWith(prefix))?.value ?? ''

export function keyFigure(i: InfoItem) {
  if (i.category === 'policy') return condValue(i, '신청기간') || i.status || ''
  if (i.category === 'loan') return i.conditions.find((c) => /금리/.test(c.label))?.value || i.highlight
  const base = i.conditions.find((c) => c.label.startsWith('기본금리'))
  return base ? `${base.value} (${base.label.replace(/^기본금리\s*/, '').replace(/[()]/g, '')})` : i.highlight
}

export default function InfoPage() {
  const [params, setParams] = useSearchParams()
  const nav = useNavigate()
  const cat = (params.get('cat') as InfoCategory | null) || 'all'
  const [q, setQ] = useState(params.get('q') || '')
  const [onlyOpen, setOnlyOpen] = useState(false)
  const [page, setPage] = useState(1)

  const list = useMemo(() => infoItems.filter((i) =>
    (cat === 'all' || i.category === cat) &&
    (!onlyOpen || i.status !== '마감') &&
    (!q || (i.name + i.summary + i.provider + i.tags.join()).toLowerCase().includes(q.trim().toLowerCase())),
  ), [cat, q, onlyOpen])
  const pages = Math.max(1, Math.ceil(list.length / PAGE))
  const shown = list.slice((page - 1) * PAGE, page * PAGE)
  const figHead = cat === 'policy' ? '신청 기간' : cat === 'all' ? '기본금리 · 신청 기간' : cat === 'loan' ? '금리' : '기본금리'

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1 className="page-title">금융상품·청년정책</h1>
          <p className="page-sub">금융상품한눈에·온통청년 공시 자료예요. 제목을 누르면 상세 페이지로 이동해요.</p>
        </div>
        <span className="xs faint">{DATA_VERSION} · 원천 {DATA_INFO.datasets.reduce((a, d) => a + d.records, 0).toLocaleString()}건 중 {infoItems.length}건 표시</span>
      </div>

      <div className="tabs-line" role="tablist">
        {tabs.map((t) => (
          <button key={t} role="tab" aria-selected={cat === t} className={cat === t ? 'on' : ''} onClick={() => { setParams(t === 'all' ? {} : { cat: t }); setPage(1) }}>
            {t === 'all' ? '전체' : catLabel[t]}<span className="cnt">{t === 'all' ? infoItems.length : infoItems.filter((i) => i.category === t).length}</span>
          </button>
        ))}
      </div>

      <div className="board-wrap">
        <div className="board-toolbar">
          <span className="small muted">총 <b style={{ color: 'var(--text)' }}>{list.length}</b>건</span>
          <label className="row small" style={{ gap: 6, cursor: 'pointer', marginLeft: 8 }}><input type="checkbox" checked={onlyOpen} onChange={(e) => { setOnlyOpen(e.target.checked); setPage(1) }} style={{ accentColor: 'var(--primary)' }} />마감 제외</label>
          <div className="input-wrap" style={{ marginLeft: 'auto', width: 300, maxWidth: '100%' }}>
            <Search size={15} style={{ position: 'absolute', left: 11, top: 11, color: 'var(--text-3)' }} />
            <input className="input" style={{ paddingLeft: 34, height: 36 }} placeholder="상품·정책·기관 검색" value={q} onChange={(e) => { setQ(e.target.value); setPage(1) }} aria-label="금융 정보 검색" />
          </div>
        </div>
        <table className="board">
          <thead>
            <tr>
              <th className="c hide-sm" style={{ width: 56 }}>번호</th>
              <th style={{ width: 110 }}>구분</th>
              <th>상품·정책명</th>
              <th style={{ width: 200 }}>{figHead}</th>
              <th className="c" style={{ width: 80 }}>상태</th>
              <th className="hide-sm" style={{ width: 110 }}>기준일</th>
            </tr>
          </thead>
          <tbody>
            {shown.length === 0 && <tr><td colSpan={6} className="c muted" style={{ padding: 40 }}>검색 결과가 없어요. 다른 키워드로 찾아보세요.</td></tr>}
            {shown.map((i, n) => (
              <tr key={i.id} onClick={() => nav(`/info/${encodeURIComponent(i.id)}`)}>
                <td className="c num hide-sm">{list.length - ((page - 1) * PAGE + n)}</td>
                <td><span className="tag-txt">{catLabel[i.category]}</span></td>
                <td className="t-title">{i.name}<small>{i.provider}</small></td>
                <td className="num" style={{ fontWeight: i.category === 'policy' ? 400 : 650, color: i.category === 'policy' ? 'var(--text-2)' : 'var(--text)', whiteSpace: 'normal' }}>{keyFigure(i)}</td>
                <td className="c"><span className="tag-txt" style={{ color: i.status === '마감' ? 'var(--text-3)' : i.status === '모집중' ? 'var(--primary)' : undefined }}>{i.status ?? '-'}</span></td>
                <td className="num hide-sm">{i.baseDate}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {pages > 1 && (
          <div className="pager">
            {Array.from({ length: pages }, (_, k) => k + 1).map((p) => <button key={p} className={p === page ? 'on' : ''} onClick={() => setPage(p)}>{p}</button>)}
          </div>
        )}
      </div>
    </div>
  )
}
