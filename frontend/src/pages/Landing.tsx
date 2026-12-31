import { useEffect, useRef } from 'react'
import { Link } from 'react-router-dom'
import { ArrowDown, ArrowRight, BadgeCheck, CheckCircle2, FileText, HelpCircle, Lock, ShieldCheck, Sparkles } from 'lucide-react'
import { Ring } from '../components/ui'
import { useStore } from '../store'
import { LogoMark, Wordmark } from '../components/Logo'
import { DATA_INFO, DATA_VERSION } from '../data/mock'
import { byCategory, findItem } from '../data/match'

// 공개 랜딩 (첫 화면). 큰 메인 문구·로고 → 스크롤하면 서비스 설명.
// 레퍼런스 사이트들의 "분위기"만 참고했고 문구·이미지·로고는 모두 자체 제작 (이미지 대신 CSS 그라디언트 사용)
// 소개 화면 예시도 실데이터(data/processed)에서 가져옴
const sources = [
  ...DATA_INFO.datasets.map((d) => `${d.source} · ${d.label} ${d.records.toLocaleString()}건`),
  `검색 청크 ${(DATA_INFO.chunkTotal ?? 0).toLocaleString()}개`,
]
const statement = '흩어진 예·적금, 청년정책, 전세자금 정보를 내 소득과 목표에 맞춰 연결하고, 모든 답에 공식 근거를 붙여 드려요.'

const rent = findItem((i) => i.category === 'policy' && i.name.includes('청년 월세 지원'))
const saving = byCategory('saving').find((i) => i.tags.includes('은행')) ?? byCategory('saving')[0]
const loan = byCategory('loan').find((i) => i.name.includes('청년')) ?? byCategory('loan')[0]
const cond = (label: string) => rent?.conditions.find((c) => c.label === label)?.value ?? '-'

const insights = [
  { tag: '청년정책', title: rent?.name.replace(/^2026\s*/, '') ?? '청년정책', body: `${cond('거주지역')} · 신청기간 ${cond('신청기간').split('~').pop()?.trim()}까지`, tone: 'a' },
  { tag: '적금', title: saving.name, body: `${saving.provider} · ${saving.highlight}`, tone: 'b' },
  { tag: '전세대출', title: loan.name, body: `${loan.provider} · ${loan.highlight} · 심사로 확정`, tone: 'c' },
]

const steps = [
  { n: '01', title: '대화로 조건 정리', body: '“월급 300인데 나중에 집 사고 싶어” 한마디에서 소득·목표·금액·기간을 정리하고, 이미 말한 정보는 다시 묻지 않고 부족한 것만 물어봐요.' },
  { n: '02', title: '자격·조건 한 번에 비교', body: '상품·정책·주거금융을 지식 그래프로 연결해 충족 / 추가 확인 / 불충족을 항목별로 보여드려요.' },
  { n: '03', title: '계산부터 목표까지', body: '원금·이자·만기 금액을 계산하고, 고른 계획을 목표로 저장해 시뮬레이션에서 목표까지 부족한 금액을 확인해요.' },
]

// 유지·해지·교체 비교 예시 (기존 적금 월 30만 원 · 6개월 납입 · 남은 18개월 기준, 예시 수치)
const compare = [
  { k: '유지', d: '기존 적금을 만기까지 그대로', v: 24, best: true },
  { k: '교체', d: '해지 후 남은 기간 동안 새 상품', v: 19 },
  { k: '해지', d: '중도해지 이율 적용 후 보통예금', v: 9 },
]
const compareMax = Math.max(...compare.map((c) => c.v))

// 서비스가 잘하는 상담 유형 (질문 예시는 자체 작성)
const asks = [
  { tag: '상품 + 정책 같이', q: '매달 40만원씩 2년 모을 건데, 적금이랑 받을 수 있는 청년 지원도 같이 알려줘', a: '적금 후보와 청년정책을 한 답변에서 함께 비교해요.' },
  { tag: '자격 미리 확인', q: '내 나이랑 소득이면 받을 수 있는 청년 정책 있어?', a: '정책 조건마다 충족 / 추가 확인으로 나눠서 보여줘요.' },
  { tag: '유지 vs 갈아타기', q: '월 30만원씩 넣는 2년 적금을 10개월째 넣고 있어. 계속 둘까, 갈아탈까?', a: '같은 기간 기준으로 유지·교체·해지 시 받을 금액을 나란히 보여줘요.' },
  { tag: '이어서 고치기', q: '아까 말한 월급 300 말고 350으로 다시 계산해줘', a: '이미 말한 조건은 다시 묻지 않고, 바뀐 것만 반영해 다시 답해요.' },
]

const notes = [
  { t: '방금', k: '목표', m: '선택한 적금 계획을 목표에 연결했어요' },
  { t: '2분 전', k: '자격', m: '청년 월세 지원 연령·지역 조건을 충족해요' },
  { t: '오늘', k: '근거', m: '적금 금리가 최신 공시로 갱신되었어요' },
  { t: '어제', k: '체크', m: '신청 서류 3개 중 2개를 준비했어요' },
  { t: 'D-3', k: '일정', m: '청년 월세 지원 신청 마감을 캘린더에 넣었어요' },
]

function useReveal(root: React.RefObject<HTMLDivElement | null>) {
  useEffect(() => {
    const el = root.current
    if (!el) return
    const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    if (reduce || !('IntersectionObserver' in window)) return
    el.classList.add('og-anim')
    const io = new IntersectionObserver((es) => es.forEach((e) => {
      if (e.isIntersecting) { e.target.classList.add('in'); io.unobserve(e.target) }
    }), { threshold: 0.15, rootMargin: '0px 0px -8% 0px' })
    el.querySelectorAll('.rv').forEach((n) => io.observe(n))

    // 문장 단어가 스크롤에 맞춰 하나씩 밝아짐
    const st = el.querySelector<HTMLElement>('.og-statement')
    const words = st ? Array.from(st.querySelectorAll<HTMLElement>('.w')) : []
    let raf = 0
    const onScroll = () => {
      cancelAnimationFrame(raf)
      raf = requestAnimationFrame(() => {
        if (!st) return
        const r = st.getBoundingClientRect()
        const vh = window.innerHeight
        const p = Math.min(1, Math.max(0, (vh * 0.85 - r.top) / (r.height + vh * 0.35)))
        const lit = Math.round(p * words.length)
        words.forEach((w, i) => w.classList.toggle('on', i < lit))
      })
    }
    onScroll()
    window.addEventListener('scroll', onScroll, { passive: true })
    window.addEventListener('resize', onScroll)
    return () => { io.disconnect(); window.removeEventListener('scroll', onScroll); window.removeEventListener('resize', onScroll); cancelAnimationFrame(raf); el.classList.remove('og-anim') }
  }, [root])
}

export default function Landing() {
  const { user } = useStore()
  const start = user ? '/' : '/login'
  const root = useRef<HTMLDivElement>(null)
  useReveal(root)

  return (
    <div className="og" ref={root}>
      <header className="og-nav">
        <Link to="/welcome" className="og-brand" aria-label="Y:Fin 홈">
          <LogoMark size={30} /><Wordmark height={22} />
        </Link>
        <nav className="og-links" aria-label="주요 메뉴">
          <a href="#how">작동 방식</a>
          <a href="#features">기능</a>
          <a href="#sources">데이터</a>
          <a href="#team">팀</a>
        </nav>
        <div className="og-nav-cta">
          {!user && <Link to="/login" className="og-link-btn">로그인</Link>}
          <Link to={start} className="og-btn og-btn-sm">{user ? '메인으로' : '시작하기'}</Link>
        </div>
      </header>

      {/* 1. 히어로: 큰 로고 + 메인 문구 */}
      <section className="og-hero">
        <div className="og-sky" aria-hidden="true">
          <i className="c1" /><i className="c2" /><i className="c3" /><i className="c4" />
        </div>
        <div className="og-hero-inner">
          <div className="og-kicker">YOUTH × FINANCE · 청년 금융 설계</div>
          <h1 className="og-logo">Y<span>:</span><em>Fin</em></h1>
          <p className="og-headline">첫 월급부터 독립까지,<br /><b>내 돈의 다음 걸음</b>을 함께 설계해요.</p>
          <p className="og-sub">사회초년생을 위한 개인화 GraphRAG 금융상담 에이전트</p>
          <div className="og-hero-cta">
            <Link to={start} className="og-btn">{user ? '메인으로 가기' : '무료로 시작하기'} <ArrowRight size={15} /></Link>
            <a href="#intro" className="og-ghost">서비스 알아보기</a>
          </div>
        </div>
        <a href="#intro" className="og-scroll" aria-label="아래로 스크롤"><span>SCROLL</span><ArrowDown size={14} /></a>
      </section>

      {/* 2. 폰 목업이 올라오며 서비스 소개 */}
      <section className="og-intro" id="intro">
        <div className="og-wrap og-intro-grid">
          <div className="og-phone rv" aria-label="Y:Fin 상담 화면 예시">
            <div className="og-phone-notch" />
            <div className="og-phone-head"><LogoMark size={22} />Y:Fin 상담<span className="og-live">● 분석 완료</span></div>
            <div className="og-bubble me">매달 40만원씩 2년 모을 건데, 적금이랑 받을 수 있는 청년 지원도 같이 알려줘</div>
            <div className="og-answer">
              <div className="og-mono">피니 · 적금 + 청년정책 상담</div>
              <p>조건에 맞는 <b>적금 후보와 청년정책</b>을 함께 찾았어요. 만기 예상액을 계산하고, 정책 자격은 <b>충족 / 추가 확인</b>으로 나눠 보여드려요.</p>
            </div>
            <div className="og-stack">
              {insights.map((c, i) => (
                <div key={c.title} className={`og-insight t-${c.tone}`} style={{ ['--d' as string]: `${0.25 + i * 0.15}s` }}>
                  <div className="og-mono">{c.tag}</div>
                  <div className="og-insight-title">{c.title}</div>
                  <div className="og-insight-body">{c.body}</div>
                </div>
              ))}
            </div>
          </div>
          <div className="og-intro-copy">
            <div className="og-mono og-eyebrow rv">Y:Fin이란</div>
            <h2 className="og-h2 rv">물어보면,<br /><em>내 조건</em>으로 답해요.</h2>
            <p className="og-p rv">검색으로 찾은 일반론 대신, 내 소득·지출·지역·목표를 기준으로 받을 수 있는 상품과 정책을 골라 드려요. 판단이 어려운 조건은 숨기지 않고 “추가 확인”으로 알려드려요.</p>
            <ul className="og-checks rv">
              <li><BadgeCheck size={16} />공식 출처 기반 답변</li>
              <li><Sparkles size={16} />이미 말한 정보는 다시 묻지 않아요</li>
              <li><ShieldCheck size={16} />가입 권유가 아닌 정보 제공</li>
            </ul>
          </div>
        </div>
      </section>

      {/* 2-1. 이렇게 물어볼 수 있어요: 서비스가 잘하는 상담 유형 */}
      <section className="og-dark" id="ask">
        <div className="og-wrap">
          <div className="og-section-head rv">
            <div className="og-mono og-eyebrow">이렇게 물어보세요</div>
            <h2 className="og-h2 light">검색 대신,<br /><em>상담</em>으로 물어봐요.</h2>
          </div>
          <div className="og-asks">
            {asks.map((a) => (
              <article key={a.tag} className="og-step og-ask rv">
                <div className="og-mono">{a.tag}</div>
                <h3>“{a.q}”</h3>
                <p>{a.a}</p>
              </article>
            ))}
          </div>
        </div>
      </section>

      {/* 3. 스크롤에 따라 밝아지는 큰 문장 */}
      <section className="og-dark og-statement-wrap">
        <div className="og-wrap">
          <div className="og-mono og-eyebrow">왜 필요한가요</div>
          <p className="og-statement">
            {statement.split(' ').map((w, i) => <span key={i} className="w">{w} </span>)}
          </p>
        </div>
      </section>

      {/* 4. 작동 방식 */}
      <section className="og-dark" id="how">
        <div className="og-wrap">
          <div className="og-panel rv">
            <div className="og-mono og-eyebrow">작동 방식</div>
            <h2 className="og-h2 light">세 단계면 <em>충분해요</em>.</h2>
            <div className="og-steps">
              {steps.map((s) => (
                <article key={s.n} className="og-step rv">
                  <div className="og-step-n">{s.n}</div>
                  <h3>{s.title}</h3>
                  <p>{s.body}</p>
                </article>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* 5. 기능: 그라디언트 카드 + UI 카드 교차 */}
      <section className="og-dark" id="features">
        <div className="og-wrap">
          <div className="og-section-head rv">
            <div className="og-mono og-eyebrow">주요 기능</div>
            <h2 className="og-h2 light">목표부터 서류까지,<br /><em>한 화면</em>에서.</h2>
          </div>
          <div className="og-grid">
            <div className="og-photo g1 rv"><h3>내 목표를<br /><em>숫자</em>로 봐요.</h3><p>상담에서 고른 적금 계획을 목표에 연결하고, 목표까지 부족한 금액을 바로 보여드려요.</p></div>
            <div className="og-ui rv">
              <div className="og-mono">목표 · 전세 보증금 · 예시</div>
              <div className="og-ui-ring">
                <Ring value={72} size={132} stroke={11} color="#8fd3ff"><div className="og-ring-v">72<small>%</small></div></Ring>
                <div>
                  <div className="og-ui-big">3,600만 원</div>
                  <div className="og-ui-dim">목표 5,000만 원 · 예상 달성 2027년 9월</div>
                  <div className="og-chip">연결된 적금 계획 · 월 120만 원 기준</div>
                </div>
              </div>
            </div>

            <div className="og-ui rv">
              <div className="og-mono">자격 확인 · {rent?.name ?? '청년정책'}</div>
              <ul className="og-ui-list">
                <li><CheckCircle2 size={17} color="#6fe0a8" />{cond('연령')}<span>충족</span></li>
                <li><CheckCircle2 size={17} color="#6fe0a8" />거주지역 {cond('거주지역')}<span>충족</span></li>
                <li><HelpCircle size={17} color="#ffc56b" />소득 {cond('소득')}<span className="amb">추가 확인</span></li>
                <li><HelpCircle size={17} color="#ffc56b" />보증금·월세·재산 기준<span className="amb">추가 확인</span></li>
              </ul>
            </div>
            <div className="og-photo g2 rv"><h3>자격은<br /><em>미리</em> 확인해요.</h3><p>조건마다 충족 여부를 보여주고, 모르는 건 모른다고 말해요.</p></div>

            <div className="og-photo g3 rv"><h3>모든 답에<br /><em>근거</em>를 붙여요.</h3><p>공식 문서명, 기준일, 원문 링크를 함께 보여드려요.</p></div>
            <div className="og-ui rv">
              <div className="og-mono">근거 문서</div>
              {[rent, saving, loan].filter(Boolean).map((i) => (
                <div key={i!.id} className="og-src"><FileText size={16} /><div><b>{i!.source.name}</b> · {i!.name}<small>{i!.category === 'policy' ? '정책 갱신일' : '공시 시작일'} {i!.baseDate.replace(/-/g, '.')}</small></div></div>
              ))}
            </div>

            <div className="og-ui rv">
              <div className="og-mono">비교 · 기존 적금 월 30만 원 · 6개월째</div>
              <div className="og-cmp">
                {compare.map((c) => (
                  <div key={c.k} className={`og-cmp-row${c.best ? ' best' : ''}`}>
                    <div className="og-cmp-head">
                      <b>{c.k}</b>
                      <span>{c.d}</span>
                      <strong>+{c.v}만 원</strong>
                    </div>
                    <div className="og-cmp-bar"><i style={{ width: `${(c.v / compareMax) * 100}%` }} /></div>
                  </div>
                ))}
              </div>
              <div className="og-chip">같은 기간 · 세후 예상 이자 기준 · 예시 수치</div>
            </div>
            <div className="og-photo g4 rv"><h3>유지할지, 바꿀지<br /><em>비교</em>해요.</h3><p>이미 가입한 상품을 계속 둘지, 해지하고 갈아탈지 같은 기간 기준으로 예상 수령액을 나란히 보여드려요.</p></div>
          </div>
        </div>
      </section>

      {/* 6. 알림 리스트 */}
      <section className="og-dark">
        <div className="og-wrap og-notes-grid">
          <div className="rv">
            <div className="og-mono og-eyebrow">상담 이후</div>
            <h2 className="og-h2 light">다음에 할 일을<br /><em>먼저</em> 알려드려요.</h2>
            <p className="og-p light">상담에서 나온 신청 단계는 체크리스트로, 마감일은 캘린더로 이어져요. 오래된 정보는 “갱신 필요”로 표시해요.</p>
          </div>
          <div className="og-notes">
            {notes.map((n, i) => (
              <div key={i} className="og-note rv" style={{ ['--d' as string]: `${i * 0.08}s` }}>
                <LogoMark size={22} />
                <div><div className="og-note-k">{n.k}</div>{n.m}</div>
                <span className="og-note-t">{n.t}</span>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* 7. 데이터 출처 */}
      <section className="og-dark og-sources" id="sources">
        <div className="og-wrap"><div className="og-mono og-eyebrow center">공식 데이터 출처</div></div>
        <div className="og-marquee" aria-label="데이터 출처 목록">
          <div className="og-marquee-track">
            {[...sources, ...sources].map((s, i) => <span key={i} aria-hidden={i >= sources.length}>{s}</span>)}
          </div>
        </div>
      </section>

      {/* 8. 개인정보 */}
      <section className="og-dark">
        <div className="og-wrap">
          <div className="og-privacy rv">
            <Lock size={22} />
            <h2 className="og-h2 light">민감한 정보는<br /><em>받지 않아요</em>.</h2>
            <p className="og-p light">주민등록번호·계좌번호는 수집하지 않고, 상담에 필요한 최소 항목만 본인만 볼 수 있게 저장해요. 시뮬레이션 가정값은 프로필에 자동 저장되지 않아요.</p>
          </div>
        </div>
      </section>

      {/* 9. 마지막 CTA */}
      <section className="og-final">
        <div className="og-sky" aria-hidden="true"><i className="c1" /><i className="c2" /><i className="c3" /></div>
        <div className="og-final-inner rv">
          <h2 className="og-final-h">오늘, 첫 <em>설계</em>를<br />시작해요.</h2>
          <Link to={start} className="og-btn">{user ? '메인으로 가기' : '로그인·회원가입'} <ArrowRight size={15} /></Link>
          <div className="og-final-note">로그인한 계정의 프로필과 목표를 안전하게 불러와요.</div>
        </div>
      </section>

      <footer className="og-footer" id="team">
        <div className="og-wrap og-footer-inner">
          <div>
            <div className="og-brand"><LogoMark size={30} /><Wordmark height={22} /></div>
            <div className="og-footer-sub">YOUTH × FINANCE 청년 금융 설계</div>
          </div>
          <div className="og-footer-team">
            <div className="og-mono">TEAM 캐시캐치 CASHCATCH</div>
            <div>MLE 1기 1팀</div>
          </div>
        </div>
        <div className="og-wrap og-disclaimer">본 서비스는 금융상품 정보 제공 목적이며 가입 권유가 아닙니다. 실제 조건은 각 기관의 공식 안내를 확인하세요. 금리·정책 정보는 {DATA_VERSION} 데이터 기준이며, 목표 금액 등 개인 수치는 예시입니다.</div>
      </footer>
    </div>
  )
}
