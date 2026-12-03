import { useEffect, useMemo, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { Building, Coins, ExternalLink, Home, Landmark, Loader2, MessageCircle, PiggyBank, Search, SlidersHorizontal } from 'lucide-react'
import { DATA_INFO, DATA_VERSION, infoItems, type InfoCategory, type InfoItem } from '../data/mock'
import { matchPolicy } from '../data/match'
import { useStore } from '../store'
import { Drawer, FreshBadge, MatchBadge, MatchIcon, Notice } from '../components/ui'

// SCR-005 금융 정보 (FR-006, FR-009, FR-010, FR-017 / NFR-005)
const cats: { key: 'all' | InfoCategory; label: string; icon: typeof PiggyBank; c: string; bg: string }[] = [
  { key: 'all', label: '전체', icon: Landmark, c: 'var(--text)', bg: 'var(--gray-soft)' },
  { key: 'deposit', label: '정기예금', icon: Coins, c: 'var(--teal)', bg: 'var(--teal-soft)' },
  { key: 'saving', label: '적금', icon: PiggyBank, c: 'var(--primary)', bg: 'var(--primary-soft)' },
  { key: 'loan', label: '전세자금대출', icon: Home, c: 'var(--pink)', bg: 'var(--pink-soft)' },
  { key: 'policy', label: '청년정책', icon: Building, c: 'var(--green)', bg: 'var(--green-soft)' },
]

export default function InfoPage() {
  const [params] = useSearchParams()
  const nav = useNavigate()
  const { profile } = useStore()
  const [cat, setCat] = useState<'all' | InfoCategory>((params.get('cat') as InfoCategory) || 'all')
  const [q, setQ] = useState('')
  const [onlyOpen, setOnlyOpen] = useState(false)
  const [showFilter, setShowFilter] = useState(false)
  const [loading, setLoading] = useState(false)
  const [detail, setDetail] = useState<InfoItem | null>(null)

  useEffect(() => { setLoading(true); const t = setTimeout(() => setLoading(false), 300); return () => clearTimeout(t) }, [cat, q, onlyOpen])

  const list = useMemo(() => infoItems.filter((i) =>
    (cat === 'all' || i.category === cat) &&
    (!onlyOpen || i.status !== '마감') &&
    (!q || (i.name + i.summary + i.provider + i.tags.join()).toLowerCase().includes(q.trim().toLowerCase())),
  ), [cat, q, onlyOpen])
  const stale = infoItems.filter((i) => i.freshness !== 'ok')
  const profileAge = Number.isFinite(profile.age) ? `만 ${profile.age}세` : '나이 정보 없음'
  const profileRegion = profile.region || '지역 정보 없음'

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1 className="page-title">금융 정보</h1>
          <p className="page-sub">금융상품한눈에·온통청년 데이터에서 고른 예금·적금·전세대출·청년정책이에요. 공식 출처와 공시 기준일을 함께 보여드려요.</p>
        </div>
        <span className="badge b-gray">{DATA_VERSION} · 원천 {DATA_INFO.datasets.reduce((a, d) => a + d.records, 0).toLocaleString()}건 중 {infoItems.length}건</span>
      </div>

      <div className="card" style={{ padding: 14 }}>
        <div className="row wrap" style={{ gap: 10 }}>
          <div className="input-wrap" style={{ flex: 1, minWidth: 220 }}>
            <Search size={16} style={{ position: 'absolute', left: 13, top: 13, color: 'var(--text-3)' }} />
            <input className="input" style={{ paddingLeft: 38 }} placeholder="상품·정책·기관 검색 (예: 적금, 월세, 우리은행)" value={q} onChange={(e) => setQ(e.target.value)} aria-label="금융 정보 검색" />
          </div>
          <button className={`btn ${showFilter ? 'btn-primary' : ''}`} onClick={() => setShowFilter((s) => !s)}><SlidersHorizontal size={15} />조건 필터</button>
        </div>
        {showFilter && (
          <div className="row wrap" style={{ gap: 14, marginTop: 12, paddingTop: 12, borderTop: '1px solid var(--border)' }}>
            <label className="row small" style={{ gap: 6, cursor: 'pointer' }}><input type="checkbox" checked={onlyOpen} onChange={(e) => setOnlyOpen(e.target.checked)} />모집중·상시만 보기</label>
            <span className="small faint">· 청년정책은 내 프로필({profileAge} · {profileRegion})과 조건 일치 여부를 상세에서 보여드려요</span>
          </div>
        )}
      </div>

      <div className="row wrap" style={{ gap: 8, margin: '16px 0' }}>
        {cats.map((c) => (
          <button key={c.key} className={`chip row`} onClick={() => setCat(c.key)} style={{ gap: 6, ...(cat === c.key ? { background: 'var(--text)', color: 'var(--bg-elev)', borderColor: 'transparent' } : {}) }}>
            <c.icon size={14} />{c.label}
            <span className="faint" style={{ color: cat === c.key ? 'inherit' : undefined, opacity: 0.7 }}>{c.key === 'all' ? infoItems.length : infoItems.filter((i) => i.category === c.key).length}</span>
          </button>
        ))}
      </div>

      {stale.length > 0 && cat === 'all' && !q && (
        <div style={{ marginBottom: 16 }}><Notice tone="warn">{stale.length}건은 공시가 끝났거나 신청이 마감된 정보예요. 상세 화면에서 원문을 꼭 확인해 주세요.</Notice></div>
      )}

      {loading ? (
        <div className="empty"><Loader2 className="spin" /></div>
      ) : list.length === 0 ? (
        <div className="card empty"><Search size={26} /><div style={{ marginTop: 8, color: 'var(--text)', fontWeight: 650 }}>검색 결과가 없어요</div><div className="small">다른 키워드나 카테고리로 찾아보세요.</div></div>
      ) : (
        <div className="grid g3">
          {list.map((i) => {
            const c = cats.find((x) => x.key === i.category)!
            return (
              <button key={i.id} className="card" style={{ textAlign: 'left', cursor: 'pointer', display: 'flex', flexDirection: 'column', gap: 12 }} onClick={() => setDetail(i)}>
                <div className="row between">
                  <div className="icon-tile" style={{ background: c.bg, color: c.c }}><c.icon size={18} /></div>
                  <div className="row" style={{ gap: 6 }}>
                    {i.status && <span className={`badge ${i.status === '마감' ? 'b-gray' : i.status === '모집중' ? 'b-blue' : 'b-teal'}`}>{i.status}</span>}
                    <FreshBadge f={i.freshness} />
                  </div>
                </div>
                <div>
                  <div className="xs faint">{i.provider}</div>
                  <div style={{ fontWeight: 700, fontSize: 16.5 }}>{i.name}</div>
                  <div className="small muted" style={{ marginTop: 4, display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical', overflow: 'hidden' }}>{i.summary}</div>
                </div>
                <div style={{ fontWeight: 700, color: c.c }} className="num">{i.highlight}</div>
                <div className="row wrap" style={{ gap: 4 }}>{i.tags.map((t) => <span key={t} className="badge b-gray" style={{ height: 22 }}>{t}</span>)}</div>
                <div className="row between xs faint" style={{ marginTop: 'auto', paddingTop: 10, borderTop: '1px solid var(--border)' }}>
                  <span>출처 {i.source.name}</span><span className="num">기준일 {i.baseDate}</span>
                </div>
              </button>
            )
          })}
        </div>
      )}

      <Drawer open={!!detail} onClose={() => setDetail(null)}>
        {detail && (
          <div className="stack" style={{ gap: 18 }}>
            <div>
              <div className="row" style={{ gap: 6, marginBottom: 8 }}>
                {detail.status && <span className="badge b-blue">{detail.status}</span>}
                <FreshBadge f={detail.freshness} />
              </div>
              <div className="small faint">{detail.provider}</div>
              <h2 style={{ margin: '2px 0 6px', fontSize: 24, letterSpacing: '-0.03em' }}>{detail.name}</h2>
              <p className="muted" style={{ margin: 0 }}>{detail.summary}</p>
            </div>
            {detail.freshness !== 'ok' && <Notice tone="warn">{detail.status === '마감' ? '신청기간이 끝난 정책이에요. 새 공고가 있는지 공식 출처에서 확인하세요.' : '공시 기간이 끝난 정보예요. 최신 공시를 확인하세요.'}</Notice>}
            {detail.category === 'policy' && (
              <div className="card-flat" style={{ padding: 14 }}>
                <div style={{ fontWeight: 650, marginBottom: 6 }}>내 조건과 비교</div>
                {matchPolicy(detail.id, profile).map((r) => (
                  <div key={r.label} className="row between small" style={{ padding: '5px 0', borderBottom: '1px dashed var(--border)' }}>
                    <span className="row" style={{ gap: 7 }}><MatchIcon m={r.m} />{r.label}{r.note && <span className="faint">· {r.note}</span>}</span>
                    <MatchBadge m={r.m} />
                  </div>
                ))}
                <div className="xs faint" style={{ marginTop: 6 }}>신청 가능 여부를 확정하지 않아요. 최종 자격은 운영기관 심사로 결정돼요.</div>
              </div>
            )}
            <div className="card-flat" style={{ padding: 4 }}>
              <table className="table">
                <tbody>{detail.conditions.map((c) => <tr key={c.label}><td className="muted" style={{ width: 130 }}>{c.label}</td><td style={{ fontWeight: 600, whiteSpace: 'pre-line' }}>{c.value}</td></tr>)}</tbody>
              </table>
            </div>
            <div>
              <div style={{ fontWeight: 650, marginBottom: 6 }}>주의사항</div>
              <ul className="muted small" style={{ margin: 0, paddingLeft: 18 }}>{detail.cautions.map((c) => <li key={c}>{c}</li>)}</ul>
            </div>
            <div className="card-flat" style={{ padding: 16, background: 'var(--bg-sunken)' }}>
              <div className="row between small"><span className="muted">공식 출처</span><b>{detail.source.name}</b></div>
              <div className="row between small" style={{ marginTop: 6 }}><span className="muted">근거</span><span>{detail.source.doc}</span></div>
              <div className="row between small" style={{ marginTop: 6 }}><span className="muted">{detail.category === 'policy' ? '정책 갱신일' : '공시 시작일'}</span><span className="num">{detail.baseDate}</span></div>
              {detail.category !== 'policy' && <div className="row between small" style={{ marginTop: 6 }}><span className="muted">기관 제출일</span><span className="num">{detail.collectedAt}</span></div>}
              <a href={detail.source.url} target="_blank" rel="noreferrer" className="btn btn-sm btn-block" style={{ marginTop: 12 }}>원문 보기 <ExternalLink size={13} /></a>
            </div>
            <button className="btn btn-primary btn-lg" onClick={() => nav('/chat?q=' + encodeURIComponent(`${detail.name} 나한테 맞는지 알려줘`))}><MessageCircle size={16} />이 정보로 상담하기</button>
          </div>
        )}
      </Drawer>
    </div>
  )
}
