import { Link, useLocation, useNavigate, useParams } from 'react-router-dom'
import { ArrowLeft, CalendarPlus, ExternalLink, ListChecks, MessageCircle, RotateCw } from 'lucide-react'
import { realChecklist } from '../data/mock'
import { matchPolicyRule } from '../data/policyRule'
import { catalogItemId, termRates } from '../data/catalog'
import { CatalogNotFoundError, errorText, fetchCatalogItem } from '../api/catalog'
import { useApiRequest } from '../api/useApiRequest'
import { googleCalendarUrl } from '../data/schedule'
import { useStore } from '../store'
import { FreshBadge, MatchBadge, Notice } from '../components/ui'
import { catLabel, condValue } from './Info'
import { splitConditions } from '../data/conditions'
import { loadCardInfo } from '../data/cardInfo'

// 상품·정책 상세 페이지 (기존 서랍 → 별도 주소 /info/:id)
// 레퍼런스: 금융상품한눈에 상품 상세(금리 → 가입 조건 표 → 우대조건), 온통청년 정책 상세(요약 → 신청 자격 표 → 신청 방법)
// 기본금리를 크게, 공시 최고금리는 '우대조건 모두 충족 시'로 함께 보여 준다. 우대조건은 나열만 한다(충족 판정 안 함).
// 데이터는 GET /api/catalog/items/:id. 그래프에 없거나 불러오지 못하면 상담 카드에 담긴 내용(cardInfo)으로 보여 준다.

export default function InfoDetail() {
  const { id = '' } = useParams()
  const nav = useNavigate()
  const fromChat = (useLocation().state as { from?: string } | null)?.from === 'chat'
  const { profile, checklist, addChecklist, toast } = useStore()
  const key = decodeURIComponent(id)
  const { data, error, loading, retry } = useApiRequest(key, (signal) => fetchCatalogItem(catalogItemId(key), signal))
  const card = data ? null : loadCardInfo(key)
  const fromCard = !data && !loading ? card : null
  const item = data?.item ?? fromCard?.item
  if (!item) {
    if (loading) return <div className="page"><div className="card muted" style={{ padding: 40, textAlign: 'center' }}>불러오는 중…</div></div>
    if (error instanceof CatalogNotFoundError) return <div className="page"><Notice tone="warn">찾는 정보가 없어요. <Link to="/info">목록으로</Link></Notice></div>
    return (
      <div className="page">
        <Notice tone="warn"><span className="row between" style={{ gap: 12 }}>{errorText(error)}<button className="btn btn-sm" onClick={retry}><RotateCw size={13} />다시 시도</button></span></Notice>
      </div>
    )
  }

  const isPolicy = item.category === 'policy'
  const base = item.conditions.find((c) => c.label.startsWith('기본금리'))
  const top = item.conditions.find((c) => c.label.startsWith('최고금리'))
  const pref = condValue(item, '우대조건')
  const terms = termRates(data?.rateOptions ?? [])
  const rows = item.conditions.filter((c) => !c.label.startsWith('우대조건') && !c.label.startsWith('기본금리') && !c.label.startsWith('최고금리'))
  const period = condValue(item, '신청기간')
  const end = period.split('~')[1]?.trim()
  const checklistGroup = realChecklist.find((g) => g.infoId === item.id)
  const inChecklist = checklist.some((g) => g.infoId === item.id)
  const related = data?.related ?? []

  return (
    <div className="page">
      <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0,1fr) 300px', gap: 16, alignItems: 'start' }}>
        <article className="card" style={{ padding: 0, overflow: 'hidden' }}>
          <header className="detail-head">
            <div className="row" style={{ gap: 8 }}>
              <span className="tag-txt">{catLabel[item.category]}</span>
              {item.status && <span className="tag-txt" style={{ color: item.status === '마감' ? 'var(--text-3)' : 'var(--primary)' }}>· {item.status}</span>}
              {!fromCard && <FreshBadge f={item.freshness} />}
            </div>
            <h1>{item.name}</h1>
            <div className="small muted">{item.provider}</div>
            {!isPolicy && base && (
              <div className="rate-hero" style={{ marginTop: 18 }}>
                <div><div className="lbl">{base.label}</div><div className="big num">{base.value}</div></div>
                {top && top.value !== base.value && <div><div className="lbl">{top.label} · 우대조건 모두 충족 시</div><div className="num" style={{ fontSize: 22, fontWeight: 700, color: 'var(--text-2)' }}>{top.value}</div></div>}
                {terms.length > 1 && <div className="small muted" style={{ paddingBottom: 4 }}>기간별 기본/최고 {terms.filter((t) => t.base != null).map((t) => `${t.term}개월 ${t.base}${t.max != null && t.max !== t.base ? `/${t.max}` : ''}%`).join(' · ')}</div>}
              </div>
            )}
            {isPolicy && <p style={{ margin: '14px 0 0', fontSize: 'var(--fs-body)', lineHeight: 1.65 }}>{item.summary}</p>}
          </header>

          {fromCard && <div style={{ padding: '16px 24px 0' }}><Notice tone="info">상담 결과에서 연결된 화면이에요. 상담에 쓰인 정보로 보여 줘요.</Notice></div>}
          {!fromCard && item.freshness !== 'ok' && <div style={{ padding: '16px 24px 0' }}><Notice tone="warn">{item.status === '마감' ? '신청기간이 끝난 정책이에요. 새 공고가 있는지 공식 출처에서 확인하세요.' : '공시 기간이 끝난 정보예요. 최신 공시를 확인하세요.'}</Notice></div>}

          <section className="detail-section">
            <h2>{isPolicy ? '신청 자격과 지원 내용' : '가입 조건'}</h2>
            <dl className="detail-kv">
              {rows.map((c) => <div key={c.label} style={{ display: 'contents' }}><dt>{c.label}</dt><dd>{c.value}</dd></div>)}
            </dl>
          </section>

          {!isPolicy && pref && (
            <section className="detail-section" style={{ paddingTop: 4 }}>
              <h2>우대조건</h2>
              <p className="small muted" style={{ margin: '-4px 0 10px' }}>공시된 조건을 그대로 나열했어요. 실제 적용 여부와 금리는 가입 금융기관에서 확인하세요.</p>
              <ol className="pref-list">{splitConditions(pref).map((p, k) => <li key={k}><span className="n">{k + 1}</span><span>{p}</span></li>)}</ol>
            </section>
          )}

          {isPolicy && (
            <section className="detail-section" style={{ paddingTop: 4 }}>
              <h2>내 조건과 비교</h2>
              <dl className="detail-kv">
                {(fromCard ? fromCard.match : matchPolicyRule(data?.policyRule, profile)).map((r) => <div key={r.label} style={{ display: 'contents' }}><dt>{r.label}</dt><dd className="row between">{r.note ?? ''}<MatchBadge m={r.m} /></dd></div>)}
              </dl>
              <p className="xs faint" style={{ marginTop: 8 }}>신청 가능 여부를 확정하지 않아요. 최종 자격은 운영기관 심사로 결정돼요.</p>
            </section>
          )}

          <section className="detail-section" style={{ paddingTop: 4 }}>
            <h2>유의사항</h2>
            <ul className="small muted" style={{ margin: 0, paddingLeft: 18, lineHeight: 1.7 }}>{item.cautions.map((c) => <li key={c}>{c}</li>)}</ul>
          </section>

          <section className="detail-section" style={{ borderTop: '1px solid var(--border)', background: 'var(--bg-sunken)' }}>
            <dl className="detail-kv" style={{ borderTop: 0 }}>
              <dt>공식 출처</dt><dd>{item.source.name} · {item.source.doc}</dd>
              <dt>{isPolicy ? '정책 갱신일' : '공시 시작일'}</dt><dd className="num">{item.baseDate}</dd>
            </dl>
          </section>
        </article>

        <aside className="detail-side">
          <section className="card stack" style={{ gap: 8 }}>
            {fromChat && <button className="btn btn-block" onClick={() => nav(-1)}><ArrowLeft size={15} />상담 결과로 돌아가기</button>}
            <a href={item.source.url} target="_blank" rel="noreferrer" className="btn btn-primary btn-block">{isPolicy ? '신청 페이지' : '공식 공시 보기'} <ExternalLink size={14} /></a>
            <button className="btn btn-block" onClick={() => nav('/chat?q=' + encodeURIComponent(`${item.name} 나한테 맞는지 알려줘`))}><MessageCircle size={15} />이 정보로 상담하기</button>
            {isPolicy && !checklistGroup && inChecklist && (
              <button className="btn btn-block" onClick={() => nav('/checklist')}><ListChecks size={15} />체크리스트 보기</button>
            )}
            {isPolicy && checklistGroup && (
              <button className="btn btn-block" onClick={() => { if (!inChecklist) { addChecklist(checklistGroup); toast('체크리스트에 추가했어요') } nav('/checklist') }}><ListChecks size={15} />{inChecklist ? '체크리스트 보기' : '체크리스트 만들기'}</button>
            )}
            {isPolicy && end && /^\d{4}-\d{2}-\d{2}$/.test(end) && (
              <a className="btn btn-block" target="_blank" rel="noreferrer" href={googleCalendarUrl({ id: item.id, date: end, title: `${item.name} 신청 마감`, kind: 'deadline', detail: item.provider, url: item.source.url })}><CalendarPlus size={15} />마감일 캘린더에 추가</a>
            )}
          </section>
          {related.length > 0 && <section className="card" style={{ padding: 0 }}>
            <div className="section-title" style={{ padding: '14px 16px 6px' }}><h3>같은 분류</h3><Link to={`/info?cat=${item.category}`}>목록</Link></div>
            <div className="side-list" style={{ padding: '0 16px 6px' }}>
              {related.map((r) => <Link key={r.id} to={`/info/${encodeURIComponent(r.id)}`} style={{ flexDirection: 'column', gap: 2 }}><b style={{ fontWeight: 600 }}>{r.name}</b><span className="xs faint">{r.provider}</span></Link>)}
            </div>
          </section>}
        </aside>
      </div>
    </div>
  )
}
