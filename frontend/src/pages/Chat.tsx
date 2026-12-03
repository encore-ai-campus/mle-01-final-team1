import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { Activity, ArrowUp, Check, ChevronDown, ChevronUp, Database, History, Loader2, Pencil, RotateCcw, Square, UserRound, X } from 'lucide-react'
import { type AgentName, type Block, type Reply, type Strategy } from '../data/chatEngine'
import { consultHistory, DATA_VERSION, type Profile } from '../data/mock'
import { man, useStore } from '../store'
import { GraphPath, MatchBadge, MatchIcon, Notice, SourceRow } from '../components/ui'
import { Finy } from '../components/Finy'
import { chatApi } from '../api/chat'

// SCR-002 챗봇 상담·추천 (FR-001,004,005,008,012~014,017~019 / NFR-001,008,011)

type StepState = 'wait' | 'running' | 'done'
type Msg =
  | { id: string; role: 'user'; text: string }
  | { id: string; role: 'bot'; text: string; shown: number; reply?: Reply; steps: { name: AgentName; state: StepState; ms?: number }[]; status: 'thinking' | 'streaming' | 'done' | 'stopped' | 'error'; forInput?: string; runId: string }

const suggestions = [
  '곧 독립을 준비 중인데 월급 280만원이고 매달 120만원 정도 저축하고 있어요. 모아둔 돈은 800만원이에요.',
  '1년 적금 중에 금리 높은 상품 알려줘',
  '내 나이랑 지역으로 받을 수 있는 청년정책 있어?',
  '전세자금대출 금리랑 보증 지원 알려줘',
]

const uid = () => Math.random().toString(36).slice(2, 9)

export default function Chat() {
  const { profile, saveProfile, toast } = useStore()
  const [params, setParams] = useSearchParams()
  const nav = useNavigate()
  const [msgs, setMsgs] = useState<Msg[]>([])
  const [input, setInput] = useState('')
  const [confirmedInChat, setConfirmedInChat] = useState(false)
  const [lastRun] = useState<Extract<Msg, { role: 'bot' }> | null>(null)
  const timers = useRef<number[]>([])
  const scrollRef = useRef<HTMLDivElement>(null)
  const busy = msgs.some((m) => m.role === 'bot' && (m.status === 'thinking' || m.status === 'streaming'))

  const clearTimers = () => { timers.current.forEach((t) => clearTimeout(t)); timers.current = [] }
  useEffect(() => () => clearTimers(), [])
  useEffect(() => { scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight }) }, [msgs])

  const patchBot = (id: string, fn: (m: Extract<Msg, { role: 'bot' }>) => Extract<Msg, { role: 'bot' }>) =>
    setMsgs((p) => p.map((m) => (m.id === id && m.role === 'bot' ? fn(m) : m)))

  const run = useCallback(async (
    text: string,
    _ctxProfile: Profile,
    _confirmed: boolean,
    _turn: number
  ) => {
    const botId = uid()

    setMsgs((prev) => [
      ...prev,
      {
        id: botId,
        role: 'bot',
        text: '',
        shown: 0,
        steps: [],
        status: 'thinking',
        forInput: text,
        runId: 'run_' + uid(),
      },
    ])

    try {
      const result = await chatApi(text)

      const advice = result.final_advice
      const post = result.post_response

      // 백엔드 응답 구조가 확정되기 전까지 안전하게 문자열 추출
      const extractText = (value: unknown): string => {
        if (typeof value === 'string') return value

        if (value && typeof value === 'object') {
          const obj = value as Record<string, unknown>

          for (const key of ['answer', 'text', 'message', 'content', 'summary']) {
            if (typeof obj[key] === 'string' && obj[key]) {
              return obj[key] as string
            }
          }

          if (Array.isArray(obj.sections)) {
            return obj.sections
              .filter((section): section is Record<string, unknown> =>
                section !== null && typeof section === 'object'
              )
              .map((section) =>
                [section.title, section.body]
                  .filter((value) => typeof value === 'string')
                  .join('\n')
              )
              .filter(Boolean)
              .join('\n\n')
          }
        }

        return ''
      }

      const answer =
        extractText(result.response) ||
        extractText(post) ||
        extractText(advice) ||
        (
          result.pending_input.length > 0
            ? '추가 정보 확인이 필요합니다.'
            : '상담 답변을 생성하지 못했습니다.'
        )

      const failed = result.status === 'failed'
      const displayText = failed
        ? result.error_message || '상담 처리에 실패했습니다. 다시 시도해 주세요.'
        : answer

      patchBot(botId, (m) => ({
        ...m,
        text: displayText,
        shown: displayText.length,
        status: failed ? 'error' : 'done',
      }))

    } catch (error) {
      const message = error instanceof Error
        ? error.message
        : '알 수 없는 오류가 발생했습니다.'

      patchBot(botId, (m) => ({
        ...m,
        text: message,
        shown: message.length,
        status: 'error',
      }))
    }
  }, [])

  const send = (raw?: string) => {
    const text = (raw ?? input).trim()
    if (!text || busy) return
    setMsgs((p) => [...p, { id: uid(), role: 'user', text }])
    setInput('')
    const turn = msgs.filter((m) => m.role === 'user').length
    run(text, profile, confirmedInChat, turn)
  }

  const stop = () => {
    clearTimers()
    setMsgs((p) => p.map((m) => (m.role === 'bot' && (m.status === 'thinking' || m.status === 'streaming') ? { ...m, status: 'stopped', steps: m.steps.map((s) => (s.state === 'running' ? { ...s, state: 'wait' } : s)) } : m)))
  }

  const retry = (m: Extract<Msg, { role: 'bot' }>) => {
    if (!m.forInput) return
    setMsgs((p) => p.filter((x) => x.id !== m.id))
    run(m.forInput.replace('오류테스트', ''), profile, confirmedInChat, 1)
  }

  // ?q= 로 들어온 질문 자동 전송
  const sentQ = useRef<string | null>(null)
  useEffect(() => {
    const q = params.get('q')
    if (!q || sentQ.current === q) return
    // 개발 모드(StrictMode)에서 effect가 두 번 실행돼도 같은 질문은 한 번만 전송
    sentQ.current = q
    setParams({}, { replace: true })
    setTimeout(() => { sentQ.current = null; send(q) }, 50)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params])

  const onConfirmProfile = (fields: Partial<Profile>) => {
    const next = { ...profile, ...fields }
    saveProfile(next)
    setConfirmedInChat(true)
    toast('프로필이 저장되었어요')
    setMsgs((p) => [...p, { id: uid(), role: 'user', text: '네, 맞아요. 이 정보로 추천해 주세요.' }])
    run('추천', next, true, 9)
  }

  const onAction = (to: string) => {
    if (to.startsWith('?q=')) send(decodeURIComponent(to.slice(3)))
    else nav(to)
  }

  const userTurns = msgs.filter((m) => m.role === 'user').length

  return (
    <div className="chat-layout" style={{ maxWidth: 1240, margin: '0 auto' }}>
      <section className="chat-main" aria-label="상담 대화">
        <header className="chat-head">
          <div className="row">
            <Finy size={40} mood={busy ? 'thinking' : 'idle'} />
            <div>
              <div style={{ fontWeight: 700 }}>피니 <span className="faint small" style={{ fontWeight: 500 }}>FinY · 청년 금융상담</span></div>
              <div className="xs faint row" style={{ gap: 5 }}>
                <span className="dot" style={{ color: 'var(--green)' }} />
                연결됨 · 데이터 {DATA_VERSION}
              </div>
            </div>
          </div>
          <div className="row">
            {msgs.length > 0 && <button className="btn btn-sm" onClick={() => { stop(); setMsgs([]); setConfirmedInChat(false) }}>새 대화</button>}
          </div>
        </header>

        <div className="chat-scroll" ref={scrollRef} aria-live="polite">
          {msgs.length === 0 && (
            <div style={{ margin: 'auto 0', textAlign: 'center', padding: '20px 0' }}>
              <Finy size={96} mood="float" hello style={{ display: 'block', margin: '0 auto 12px' }} />
              <h2 style={{ margin: 0, fontSize: 24, letterSpacing: '-0.03em' }}>안녕하세요, 피니예요! 무엇을 도와드릴까요?</h2>
              <p className="muted" style={{ margin: '8px auto 22px', maxWidth: 460 }}>소득·저축·목표를 편하게 말씀해 주세요. 필요한 정보를 추출해 확인받은 뒤, 공식 근거와 함께 맞춤 전략을 알려드려요.</p>
              <div className="chips" style={{ justifyContent: 'center', maxWidth: 640, margin: '0 auto' }}>
                {suggestions.map((s) => <button key={s} className="chip" onClick={() => send(s)}>{s.length > 34 ? s.slice(0, 34) + '…' : s}</button>)}
              </div>
            </div>
          )}
          {msgs.map((m) => m.role === 'user' ? (
            <div key={m.id} className="msg user"><div className="bubble-user">{m.text}</div></div>
          ) : (
            <BotMessage key={m.id} m={m} onRetry={() => retry(m)} onConfirm={onConfirmProfile} onAction={onAction} />
          ))}
        </div>

        <div className="composer">
          {userTurns > 0 && !busy && (
            <div className="chips scroll" style={{ marginBottom: 10 }}>
              {['조건을 바꿔서 다시 추천해줘', '월급이 300만원으로 올랐어요', '청년정책 신청 가능한지 알려줘', '정기예금 금리 비교해줘'].map((s) => <button key={s} className="chip" onClick={() => send(s)}>{s}</button>)}
            </div>
          )}
          <div className="composer-box">
            <textarea
              rows={1}
              value={input}
              aria-label="질문 입력"
              placeholder="궁금한 내용을 자연어로 입력해 주세요 (예: 2년 뒤 독립하려면 얼마씩 모아야 해?)"
              onChange={(e) => { setInput(e.target.value); e.target.style.height = 'auto'; e.target.style.height = e.target.scrollHeight + 'px' }}
              onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send() } }}
            />
            {busy ? (
              <button className="btn btn-primary btn-icon" onClick={stop} aria-label="응답 중단" title="응답 중단"><Square size={14} fill="currentColor" /></button>
            ) : (
              <button className="btn btn-blue btn-icon" onClick={() => send()} disabled={!input.trim()} aria-label="전송"><ArrowUp size={18} /></button>
            )}
          </div>
          <div className="xs faint" style={{ marginTop: 8, textAlign: 'center' }}>상담 결과는 참고용이며 가입·대출 승인 여부를 확정하지 않습니다. 최종 조건은 공식기관에서 확인하세요.</div>
        </div>
      </section>

      <aside className="side-panel" aria-label="상담 정보">
        <div className="card" style={{ padding: 18 }}>
          <div className="card-head" style={{ marginBottom: 10 }}>
            <h3 className="card-title"><UserRound size={15} />내 금융 프로필</h3>
            <Link to="/profile" className="btn btn-sm btn-ghost"><Pencil size={13} />수정</Link>
          </div>
          {[
            ['월 소득', man(profile.monthlyIncome)], ['월 저축 가능액', man(profile.monthlySavable)], ['현재 저축액', man(profile.savings)],
            ['지역', profile.region], ['재직 여부', profile.employment],
          ].map(([k, v]) => (
            <div key={k} className="row between small" style={{ padding: '5px 0' }}><span className="muted">{k}</span><span className="num" style={{ fontWeight: 600 }}>{v}</span></div>
          ))}
        </div>

        <div className="card" style={{ padding: 18 }}>
          <div className="card-head" style={{ marginBottom: 10 }}>
            <h3 className="card-title"><Activity size={15} />Agent 실행 로그</h3>
          </div>
          {lastRun?.reply ? (
            <div className="stack" style={{ gap: 8 }}>
              <div className="xs faint">run_id <span className="num" style={{ color: 'var(--text-2)' }}>{lastRun.runId}</span> · intent <b style={{ color: 'var(--text-2)' }}>{lastRun.reply.intent}</b></div>
              <div className="small" style={{ padding: '8px 10px', borderRadius: 10, background: 'var(--bg-sunken)' }}>
                <span className="faint xs">Supervisor 실행계획</span><br />{lastRun.reply.plan}
              </div>
              {lastRun.steps.map((s) => (
                <div key={s.name} className="row between small">
                  <span className="row" style={{ gap: 6 }}><Check size={13} color="var(--green)" />{s.name} Agent</span>
                  <span className="num faint">{s.ms ? `${(s.ms / 1000).toFixed(2)}s` : '-'}</span>
                </div>
              ))}
              <div className="row between small" style={{ borderTop: '1px solid var(--border)', paddingTop: 8 }}>
                <span className="muted">총 처리 시간</span>
                <span className="num" style={{ fontWeight: 700 }}>{(lastRun.steps.reduce((a, s) => a + (s.ms ?? 0), 0) / 1000).toFixed(2)}s</span>
              </div>
            </div>
          ) : <div className="small faint">질문하면 Supervisor가 호출한 Agent와 처리 시간이 여기에 표시돼요.</div>}
        </div>

        <div className="card" style={{ padding: 18 }}>
          <div className="card-head" style={{ marginBottom: 6 }}>
            <h3 className="card-title"><History size={15} />상담 기억</h3>
          </div>
          {consultHistory.map((c) => (
            <div key={c.id} className="list-row small" style={{ padding: '9px 0' }}>
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ fontWeight: 600, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{c.title}</div>
                <div className="xs faint">{c.date}</div>
              </div>
            </div>
          ))}
          <div className="xs faint row" style={{ gap: 5, marginTop: 8 }}><Database size={12} />이전 목표·조건·결정사항을 후속 상담에 반영해요</div>
        </div>
      </aside>
    </div>
  )
}

function BotMessage({ m, onRetry, onConfirm, onAction }: {
  m: Extract<Msg, { role: 'bot' }>
  onRetry: () => void
  onConfirm: (f: Partial<Profile>) => void
  onAction: (to: string) => void
}) {
  const showBlocks = m.status === 'done' && m.reply
  return (
    <div className="msg">
      <Finy size={34} mood={m.status === 'thinking' || m.status === 'streaming' ? 'thinking' : 'still'} />
      <div className="bot-body">
        <div className="agent-trace" aria-label="Agent 처리 상태">
          {m.steps.map((s) => (
            <span key={s.name} className={`agent-step ${s.state}`}>
              {s.state === 'running' ? <Loader2 size={12} className="spin" /> : s.state === 'done' ? <Check size={12} /> : <span className="dot" style={{ opacity: 0.4 }} />}
              {s.name}
            </span>
          ))}
        </div>
        {m.status === 'thinking' && <div className="small faint">Supervisor가 질문 유형과 필요한 정보를 분석하고 있어요…</div>}
        {m.text && <div className={`bot-text ${m.status === 'streaming' ? 'caret' : ''}`}>{m.text.slice(0, m.shown)}</div>}
        {m.status === 'stopped' && (
          <div className="row small" style={{ gap: 8 }}>
            <span className="badge b-gray">응답 중단됨</span>
            <button className="btn btn-sm" onClick={onRetry}><RotateCcw size={13} />다시 생성</button>
          </div>
        )}
        {m.status === 'error' && (
          <Notice tone="danger">
            <div className="row between wrap" style={{ gap: 10 }}>
              <span>상담 요청에 실패했어요. 오류 내용을 확인하고 다시 시도해 주세요.</span>
              <button className="btn btn-sm" onClick={onRetry}><RotateCcw size={13} />재시도</button>
            </div>
          </Notice>
        )}
        {showBlocks && m.reply!.blocks.map((b, i) => <BlockView key={i} b={b} onConfirm={onConfirm} onAction={onAction} />)}
      </div>
    </div>
  )
}

function BlockView({ b, onConfirm, onAction }: { b: Block; onConfirm: (f: Partial<Profile>) => void; onAction: (to: string) => void }) {
  switch (b.type) {
    case 'profileExtract': return <ProfileExtract b={b} onConfirm={onConfirm} />
    case 'strategies': return <Strategies items={b.items} onAction={onAction} />
    case 'eligibility': return (
      <div className="card-flat" style={{ padding: 16 }}>
        <div className="card-title" style={{ marginBottom: 12 }}>{b.title}</div>
        <div className="stack" style={{ gap: 14 }}>
          {b.rows.map((r) => (
            <div key={r.name}>
              <div style={{ fontWeight: 650, marginBottom: 6 }}>{r.name}</div>
              {r.items.map((it) => (
                <div key={it.label} className="row between small" style={{ padding: '5px 0', borderBottom: '1px dashed var(--border)' }}>
                  <span className="row" style={{ gap: 7 }}><MatchIcon m={it.m} />{it.label}{it.note && <span className="faint">· {it.note}</span>}</span>
                  <MatchBadge m={it.m} />
                </div>
              ))}
              <div style={{ marginTop: 8 }}><SourceRow {...r.source} /></div>
            </div>
          ))}
        </div>
      </div>
    )
    case 'notice': return <Notice tone={b.tone}>{b.text}</Notice>
    case 'sources': return <div className="stack" style={{ gap: 6 }}>{b.items.map((s) => <SourceRow key={s.doc} {...s} />)}</div>
    case 'graph': return (
      <div>
        <div className="small faint" style={{ marginBottom: 6 }}>Multi-hop 추론 경로</div>
        <GraphPath {...b.graph} />
      </div>
    )
    case 'actions': return (
      <div className="row wrap">
        {b.items.map((a) => <button key={a.label} className={`btn btn-sm ${a.primary ? 'btn-primary' : ''}`} onClick={() => onAction(a.to)}>{a.label}</button>)}
      </div>
    )
    case 'compare': return (
      <div className="card-flat" style={{ padding: 14 }}>
        <table className="table small">
          <thead><tr><th>항목</th><th className="r">{b.head?.[0] ?? '이전'}</th><th className="r">{b.head?.[1] ?? '변경'}</th></tr></thead>
          <tbody>{b.rows.map((r) => <tr key={r.label}><td>{r.label}</td><td className="r faint num">{r.before}</td><td className="r num" style={{ fontWeight: 700, color: r.before !== r.after ? 'var(--primary)' : undefined }}>{r.after}</td></tr>)}</tbody>
        </table>
      </div>
    )
  }
}

function ProfileExtract({ b, onConfirm }: { b: Extract<Block, { type: 'profileExtract' }>; onConfirm: (f: Partial<Profile>) => void }) {
  const [state, setState] = useState<'pending' | 'editing' | 'confirmed' | 'rejected'>('pending')
  const [vals, setVals] = useState(() => Object.fromEntries(b.fields.map((f) => [f.key, f.value])) as Record<string, string | number>)
  const [err, setErr] = useState('')
  const confirm = () => {
    for (const f of b.fields) {
      const v = vals[f.key]
      if (f.unit === '원' && (typeof v !== 'number' || isNaN(v) || v < 0 || v > 1_000_000_000)) { setErr(`${f.label} 값을 확인해 주세요.`); return }
    }
    setErr('')
    setState('confirmed')
    onConfirm(vals as Partial<Profile>)
  }
  return (
    <div className="card-flat" style={{ padding: 16, borderColor: state === 'confirmed' ? 'var(--green)' : undefined }}>
      <div className="row between" style={{ marginBottom: 10 }}>
        <div className="card-title">추출된 프로필 정보</div>
        {state === 'confirmed' ? <span className="badge b-green"><Check size={12} />확인 완료</span> : state === 'editing' ? <span className="badge b-blue">수정 중</span> : <span className="badge b-amber">확인 대기</span>}
      </div>
      <div className="grid g2" style={{ gap: 8 }}>
        {b.fields.map((f) => (
          <div key={f.key} style={{ padding: '8px 12px', borderRadius: 12, background: 'var(--bg-sunken)' }}>
            <div className="xs faint">{f.label}</div>
            {state === 'editing' ? (
              <input className="input" style={{ height: 34, marginTop: 4 }} value={String(vals[f.key])} inputMode={f.unit ? 'numeric' : 'text'}
                onChange={(e) => setVals((p) => ({ ...p, [f.key]: f.unit ? Number(e.target.value.replace(/[^\d]/g, '')) : e.target.value }))} />
            ) : (
              <div className="num" style={{ fontWeight: 650 }}>{typeof vals[f.key] === 'number' ? (vals[f.key] as number).toLocaleString() + (f.unit ?? '') : vals[f.key]}</div>
            )}
          </div>
        ))}
      </div>
      {err && <div className="err-text" style={{ marginTop: 8 }}>{err}</div>}
      {state === 'rejected' && <div className="small muted" style={{ marginTop: 10 }}>어떤 부분이 다른가요? 수정할 내용을 채팅으로 알려주시거나 직접 수정해 주세요.</div>}
      {state !== 'confirmed' && (
        <div className="row wrap" style={{ marginTop: 12 }}>
          <button className="btn btn-sm btn-primary" onClick={confirm}><Check size={14} />{state === 'editing' ? '수정 내용 저장' : '맞아요'}</button>
          {state !== 'editing' && <button className="btn btn-sm" onClick={() => setState('editing')}><Pencil size={13} />직접 수정</button>}
          {state === 'pending' && <button className="btn btn-sm btn-ghost" onClick={() => setState('rejected')}><X size={13} />틀려요</button>}
        </div>
      )}
    </div>
  )
}

function Strategies({ items, onAction }: { items: Strategy[]; onAction: (to: string) => void }) {
  const [sel, setSel] = useState(items[0].id)
  const [open, setOpen] = useState(false)
  const cur = items.find((s) => s.id === sel)!
  const icons = ['🏠', '💰', '🔑']
  return (
    <div className="stack" style={{ gap: 12 }}>
      <div className="grid g3" style={{ gap: 10 }}>
        {items.map((s, i) => (
          <div key={s.id} className={`strategy ${s.id === sel ? 'selected' : ''}`} onClick={() => setSel(s.id)} role="button" tabIndex={0} onKeyDown={(e) => e.key === 'Enter' && setSel(s.id)}>
            <div className="row between">
              <span style={{ fontSize: 22 }}>{icons[i]}</span>
              <span className="badge b-gray">전략 {i + 1}</span>
            </div>
            <div>
              <div style={{ fontWeight: 700 }}>{s.title}</div>
              <div className="xs faint">{s.tagline}</div>
            </div>
            <div className="small num" style={{ fontWeight: 600, color: 'var(--primary)' }}>{s.expected}</div>
            <div className="row wrap" style={{ gap: 4 }}>
              {s.conditions.some((c) => c.m === 'fail') ? <span className="badge b-red">일부 조건 불충족</span>
                : s.conditions.some((c) => c.m === 'check' || c.m === 'unknown') ? <span className="badge b-amber">일부 조건 확인 필요</span>
                : <span className="badge b-green">조건 적합</span>}
            </div>
          </div>
        ))}
      </div>

      <div className="card-flat" style={{ padding: 18 }}>
        <div className="row between wrap" style={{ marginBottom: 12 }}>
          <div>
            <div className="xs faint">선택한 전략</div>
            <div style={{ fontWeight: 700, fontSize: 17 }}>{cur.title}</div>
          </div>
          <div className="row">
            <button className="btn btn-sm" onClick={() => setOpen((o) => !o)}>{open ? <ChevronUp size={14} /> : <ChevronDown size={14} />}근거 경로</button>
            <button className="btn btn-sm btn-primary" onClick={() => onAction(`/simulation?strategy=${cur.id}`)}>시뮬레이션 보기</button>
          </div>
        </div>
        <div className="grid g2" style={{ gap: 16 }}>
          <div>
            <div className="small" style={{ fontWeight: 650, marginBottom: 6 }}>추천 이유 · 월 배분</div>
            {cur.monthly.map((x) => (
              <div key={x.label} className="row between small" style={{ padding: '4px 0' }}><span className="muted">{x.label}</span><span className="num" style={{ fontWeight: 650 }}>월 {man(x.amount)}</span></div>
            ))}
            <div className="small" style={{ fontWeight: 650, margin: '12px 0 6px' }}>주의사항</div>
            <ul style={{ margin: 0, paddingLeft: 18 }} className="small muted">{cur.cautions.map((c) => <li key={c}>{c}</li>)}</ul>
          </div>
          <div>
            <div className="small" style={{ fontWeight: 650, marginBottom: 6 }}>조건 일치 여부</div>
            {cur.conditions.map((c) => (
              <div key={c.label} className="row between small" style={{ padding: '4px 0' }}>
                <span className="row" style={{ gap: 6 }}><MatchIcon m={c.m} />{c.label}</span>
                <MatchBadge m={c.m} />
              </div>
            ))}
          </div>
        </div>
        {open && (
          <div style={{ marginTop: 14 }}>
            <div className="small faint" style={{ marginBottom: 6 }}>사용자 → 금융목표 → 상품·정책·주거금융 → 조건 → 공식문서</div>
            <GraphPath {...cur.graph} />
          </div>
        )}
        <div className="small" style={{ fontWeight: 650, margin: '14px 0 6px' }}>공식 출처</div>
        <div className="stack" style={{ gap: 6 }}>{cur.sources.map((s) => <SourceRow key={s.doc} {...s} />)}</div>
      </div>
    </div>
  )
}
