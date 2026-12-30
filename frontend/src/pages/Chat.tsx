import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Activity, ArrowUp, Check, CircleAlert, ListChecks, Loader2, RotateCcw, Square, UserRound, X } from 'lucide-react'
import { Finy } from '../components/Finy'
import { Notice } from '../components/ui'
import { useStore } from '../store'
import {
  chatApi,
  approveChatChange,
  profileMeApi,
  type ChatResponse,
  type Answers,
  type Scalar,
  type Question,
  type Change,
  type IncomeBasis,
  type ProfileSaveOffer,
} from '../api/chat'
import ConsultationResult, { ContractSuggestion } from '../components/ConsultationResult'
import { clearChatSession, getChatSession, saveChatSession } from '../chatSession'
import ChatProgress from '../components/ChatProgress'
import { agentChipName, initialProgress, progressAgentIds, reduceProgress } from '../api/chatProgress'
import SavedConsultations from '../components/SavedConsultations'
import ChecklistRail from '../components/ChecklistRail'
import { policyChecklistGroup } from '../components/policyChecklist'
import {
  obj,
  rows,
  str,
  amount,
  names,
  agentNames,
  reviewBlockedAgents,
  type Obj,
} from '../components/consultationView'

type Msg = {
  id: string
  role: 'user' | 'bot'
  text: string
  result?: ChatResponse
  error?: boolean
  request?: {
    text: string
    answers?: Answers
    clarificationReply?: boolean
    displayText?: string
    confirmationAction?: 'confirm' | 'consult_only'
    incomeBasis?: 'net' | 'gross'
  }
}

const restrictedInputErrors = new Set([
  'UNSUPPORTED_LOAN_SEARCH',
  'SUPERVISOR_OUT_OF_SCOPE',
  'SUPERVISOR_NO_SUPPORTED_TEMPLATE',
  'PRIVATE_INFORMATION_REQUEST',
  'INTERNAL_INSTRUCTION_REQUEST',
  'INPUT_SENSITIVE_INFORMATION',
])

const errorsThatPreserveConsultation = new Set([
  ...restrictedInputErrors,
  'INPUT_GUARDRAIL_CHECK_FAILED',
  'OUTPUT_SENSITIVE_INFORMATION',
  'OUTPUT_OUTCOME_GUARANTEE',
  'OUTPUT_GUARDRAIL_CHECK_FAILED',
])

const statusNames: Record<string, string> = {
  completed: '완료',
  partial: '부분 완료',
  waiting_for_user: '추가 확인',
  failed: '실패',
  needs_input: '정보 필요',
  pending: '대기',
  skipped: '생략',
  running: '실행 중',
}

const stageNames: Record<string, string> = {
  supervisor: 'Supervisor',
  'context.profile': '프로필 조회',
  'context.memory': '기억 조회',
  'llm.decision': '사전 판단',
  'llm.planner': '계획 수립',
  'agent.product': '금융상품 검색',
  'agent.policy': '정책 검색',
  'agent.fund': '재무 분석',
  acceptance: '결과 수락 검증',
  // 이전 상담 기록에 남은 단계 이름만 호환 표시한다.
  evidence: '근거 검증',
  reflection: '분석 검수',
  final_advice: '답변 구성',
}

// 답변 상단에 표시할 에이전트 실행 칩 (표시 순서 = 키 순서)
const traceChipNames: Record<string, string> = {
  supervisor: agentChipName('supervisor'),
  'context.memory': 'Memory',
  'profile.confirmation': agentChipName('profile'),
  ...Object.fromEntries(progressAgentIds
    .filter(agent => !['supervisor', 'profile', 'final_advice'].includes(agent))
    .map(agent => [`agent.${agent}`, agentChipName(agent)])),
}

type ChipState = 'done' | 'review' | 'failed'

function traceChips(result?: ChatResponse, profileConfirmed = false) {
  const events = result?.execution?.events || []
  const blocked = result ? reviewBlockedAgents(result) : new Set<string>()
  return Object.keys(traceChipNames)
    .filter(name => name === 'profile.confirmation'
      ? profileConfirmed
      : events.some(e => e.name === name))
    .map(name => {
      // 같은 단계가 여러 번 실행되면(재계획 등) 마지막 실행 결과를 기준으로 표시
      const lastRun = [...events].reverse().find(e => e.name === name)
      const agent = name.startsWith('agent.') ? name.slice(6) : ''
      const state: ChipState = lastRun?.status === 'failed' ? 'failed'
        : agent && blocked.has(agent) ? 'review'
        : 'done'
      return { name, label: traceChipNames[name], state }
    })
}

function hasProfileConfirmation(result: ChatResponse | undefined, messages: Msg[]) {
  return !!result?.consultation_id && messages.some(message =>
    message.role === 'bot' &&
    message.result?.consultation_id === result.consultation_id &&
    !!message.result.response.input_confirmation,
  )
}

const chipTitles: Record<ChipState, string> = {
  done: '완료',
  review: '검수 미통과 · 답변에서 제외되었거나 확인 필요',
  failed: '실행 실패',
}

// 실행 로그 패널: 같은 단계는 한 줄로 합치고 소요 시간을 더한다 (첫 등장 순서 유지)
function stageRows(events?: { name: string; elapsed_ms: number; status?: string }[]) {
  const rows = new Map<string, { name: string; ms: number; count: number; failed: boolean }>()
  for (const e of events || []) {
    if (!stageNames[e.name]) continue
    const row = rows.get(e.name) || { name: e.name, ms: 0, count: 0, failed: false }
    row.ms += e.elapsed_ms || 0
    row.count += 1
    row.failed = row.failed || e.status === 'failed'
    rows.set(e.name, row)
  }
  return [...rows.values()]
}

const suggestions = [
  '세후 월급 300만원 받는 직장인인데 나중에 집 사려면 어떻게 모아야 할까?',
  '금리 높은 적금 3개 추천해줘',
  '내 조건으로 받을 수 있는 청년 정책을 알아보고 싶어요.',
]

const uid = () => Math.random().toString(36).slice(2)

function confirmationValue(key: string, value: Scalar) {
  if (typeof value === 'boolean') {
    return String(value)
  }
  if (key.endsWith('_krw')) {
    return `${Number(value).toLocaleString('ko-KR')}원`
  }
  if (key.endsWith('_months')) {
    return `${value}개월`
  }
  if (key === 'age') {
    return `${value}세`
  }
  if (key === 'household_size') {
    return `${value}명`
  }
  return String(value)
}

const employmentNames: Record<string, string> = {
  employed: '재직 중', self_employed: '자영업', student: '학생',
  job_seeking: '구직 중', unemployed: '미재직', other: '기타',
}

function ProfileSaveCard({ offer, busy, receipt, onAction }: {
  offer: ProfileSaveOffer
  busy: boolean
  receipt?: string
  onAction: (action: 'approve' | 'reject', basis?: IncomeBasis, gross?: number) => void
}) {
  const [basis, setBasis] = useState<IncomeBasis | ''>('')
  const [gross, setGross] = useState('')
  const reported = offer.reported_monthly_income_krw
  const annual = gross === '' ? undefined : Number(gross)
  const validAnnual = annual !== undefined && Number.isSafeInteger(annual) && annual >= 0 && annual <= 1_000_000_000_000
  const canSave = reported === undefined || basis === 'net'
    || (basis === 'gross' && validAnnual) || (basis === 'skip' && offer.fields.length > 0)
  const format = (field: string, value: string | number | boolean | null | undefined) => {
    if (value == null) return '미입력'
    if (field === 'employment_status') return employmentNames[String(value)] || String(value)
    return confirmationValue(field, typeof value === 'boolean' ? String(value) : value)
  }

  return (
    <section className="card-flat stack profile-confirmation" style={{ padding: 16, gap: 12 }}>
      <div className="card-title">상담에서 확인한 프로필 정보</div>
      {offer.fields.map(field => (
        <div className="profile-confirmation-item" key={field.field}>
          <span className="small muted">{field.label}</span>
          <b>{format(field.field, field.current_value)} → {format(field.field, field.value)}</b>
        </div>
      ))}
      {reported !== undefined && (
        <div className="stack" style={{ gap: 8 }}>
          {receipt ? (
            <span className="small">입력한 월급 {format('monthly_net_income_krw', reported)}</span>
          ) : (
            <>
              <label className="field">
                <span>월급 {format('monthly_net_income_krw', reported)}은 세전인가요, 세후인가요?</span>
                <select className="select" value={basis} disabled={busy}
                  onChange={e => setBasis(e.target.value as IncomeBasis | '')}>
                  <option value="">선택해 주세요</option>
                  <option value="net">세후 월급</option>
                  <option value="gross">세전 월급</option>
                  {offer.fields.length > 0 && <option value="skip">소득은 이번 상담에만 사용</option>}
                </select>
              </label>
              {basis === 'net' && (
                <div className="profile-confirmation-item">
                  <span className="small muted">세후 월급</span>
                  <b>{format('monthly_net_income_krw', offer.current_monthly_net_income_krw)} → {format('monthly_net_income_krw', reported)}</b>
                </div>
              )}
              {basis === 'gross' && (
                <label className="field">
                  <span>세전 연소득 · 기존 {format('annual_gross_income_krw', offer.current_annual_gross_income_krw)}</span>
                  <input className="input" inputMode="numeric" disabled={busy}
                    value={annual === undefined ? '' : annual.toLocaleString('ko-KR')}
                    placeholder="세전 연소득을 원 단위로 입력"
                    onChange={e => setGross(e.target.value.replace(/[^0-9]/g, '').slice(0, 13))} />
                </label>
              )}
            </>
          )}
        </div>
      )}
      {receipt ? (
        <div className="row" style={{ gap: 8, flexWrap: 'wrap' }}>
          <b className="small" role="status">{receipt === 'approved' ? '프로필에 저장했습니다.' : '이번 상담에만 사용했습니다.'}</b>
          {receipt === 'approved' && <Link className="btn btn-sm" to="/profile">프로필에서 확인</Link>}
        </div>
      ) : (
        <div className="row" style={{ gap: 8, flexWrap: 'wrap' }}>
          <button type="button" className="btn btn-primary" disabled={busy || !canSave}
            onClick={() => onAction('approve', basis || undefined, basis === 'gross' ? annual : undefined)}>
            프로필에 저장
          </button>
          <button type="button" className="btn" disabled={busy} onClick={() => onAction('reject')}>
            이번 상담에만 사용
          </button>
        </div>
      )}
    </section>
  )
}

const BOOL_CHOICES = [{ value: 'true', label: '예' }, { value: 'false', label: '아니요' }]

function answerText(q: Question, key: string, value: Scalar) {
  const choices = q.field_specs?.find(f => f.key === key)?.choices
  return choices?.find(choice => choice.value === value)?.label ?? String(value)
}

function Clarifications({
  questions,
  busy,
  onSubmit,
}: {
  questions: Question[]
  busy: boolean
  onSubmit: (
    a: Answers,
    natural: string,
    display: string
  ) => Promise<boolean>
}) {
  const [a, setA] = useState<Answers>({})
  const [natural, setNatural] = useState('')
  const savingsPlanQuestions = questions.length === 2 &&
    questions.every(q => q.fields.length === 1) &&
    questions.some(q => q.fields[0] === 'monthly_contribution_krw') &&
    questions.some(q => q.fields[0] === 'term_months')

  const questionKey = JSON.stringify(
    questions.map(q => [q.id, q.fields, q.partial_values])
  )

  useEffect(() => {
    setA(prev =>
      Object.fromEntries(
        questions.map(q => [
          q.id,
          {
            ...Object.fromEntries(
              Object.entries(prev[q.id] || {}).filter(([k]) =>
                q.fields.includes(k)
              )
            ),
            ...(q.partial_values || {}),
          },
        ])
      )
    )
  }, [questionKey])

  const uniqueQuestions = questions.filter((q, index, all) =>
    all.findIndex(other =>
      other.fields.join('|') === q.fields.join('|') &&
      (other.scenario_id || '') === (q.scenario_id || '')
    ) === index
  )
  const editable = uniqueQuestions.filter(
    q => Array.isArray(q.field_specs) && q.field_specs.some(f => f.kind !== 'unsupported')
  )

  const filled: Answers = {}

  for (const q of questions) {
    const f = Object.fromEntries(
      Object.entries(a[q.id] || {}).filter(
        ([k, v]) =>
          q.fields.includes(k) && String(v).trim() !== ''
      )
    )

    if (Object.keys(f).length) {
      filled[q.id] = f
    }
  }

  async function submit() {
    const lines = questions.flatMap(q =>
      Object.entries(filled[q.id] || {}).map(([k, v]) => {
        const label =
          q.field_specs?.find(f => f.key === k)?.label || k

        const scope = q.scenario_label ? `${q.scenario_label} · ` : ''

        const value =
          typeof v === 'boolean'
            ? v ? '예' : '아니요'
            : answerText(q, k, v)

        return `${scope}${label}: ${value}`
      })
    )

    if (natural.trim()) {
      lines.push(natural.trim())
    }

    if (
      await onSubmit(
        filled,
        natural.trim(),
        lines.join('\n')
      )
    ) {
      setNatural('')
    }
  }

  return (
    <div className="clarification-card">
      <h3 className="clarification-title">추가 정보 입력</h3>

      <span className="small muted">
        {savingsPlanQuestions
          ? '월 저축액과 기간을 알려주세요. 예: 매달 50만원씩 2년. 아래 칸에 한 문장으로 답해도 됩니다.'
          : '개별 항목, 자연어 또는 두 방식을 함께 사용할 수 있어요. 아직 모르는 항목은 비워 두세요.'}
      </span>

      {editable.map(q => (
        <div key={q.id} className="clarification-fields">
          {q.field_specs
            ?.filter(f => f.kind !== 'unsupported')
            .map(f => (
              <label
                key={f.key}
                className="clarification-input-label"
              >
                {q.scenario_label ? `${q.scenario_label} · ${f.label}` : f.label}
                {f.kind === 'money'
                  ? ' (원)'
                  : f.kind === 'months'
                    ? ' (개월)'
                    : ''}

                {f.kind === 'bool' || f.choices?.length ? (
                  <select
                    className="input"
                    disabled={busy}
                    value={String(a[q.id]?.[f.key] ?? '')}
                    onChange={e =>
                      setA(p => ({
                        ...p,
                        [q.id]: {
                          ...p[q.id],
                          [f.key]: e.target.value,
                        },
                      }))
                    }
                  >
                    <option value="">선택</option>
                    {(f.choices ?? BOOL_CHOICES).map(choice => (
                      <option key={choice.value} value={choice.value}>{choice.label}</option>
                    ))}
                  </select>
                ) : (
                  <input
                    className="input"
                    disabled={busy}
                    type={
                      f.kind === 'date'
                        ? 'date'
                        : 'text'
                    }
                    inputMode={
                      ['money', 'months', 'age', 'rate'].includes(
                        f.kind
                      )
                        ? 'decimal'
                        : 'text'
                    }
                    value={String(a[q.id]?.[f.key] ?? '')}
                    onChange={e =>
                      setA(p => ({
                        ...p,
                        [q.id]: {
                          ...p[q.id],
                          [f.key]: e.target.value,
                        },
                      }))
                    }
                    placeholder={
                      f.kind === 'money'
                        ? '예: 3,000,000 또는 300만 원'
                        : f.kind === 'months'
                          ? '예: 12 또는 1년'
                          : ''
                    }
                  />
                )}
              </label>
            ))}
        </div>
      ))}

      <label
        className="clarification-input-label"
      >
        또는 편하게 말씀해 주세요

        <textarea
          className="input"
          aria-label="추가 질문 자연어 답변"
          rows={3}
          maxLength={6000}
          disabled={busy}
          value={natural}
          onChange={e => setNatural(e.target.value)}
          placeholder="예: 700만 원은 1년 동안 쓸 계획이 없고, 나머지는 남겨둘게요."
        />
      </label>

      <button
        type="button"
        className="btn btn-primary clarification-submit"
        disabled={
          busy ||
          (!Object.keys(filled).length && !natural.trim())
        }
        onClick={() => void submit()}
      >
        답변하기
      </button>

      <span className="xs muted">
        서로 다른 금액을 입력하면 해당 항목을 다시 확인합니다.
        프로필에 반영할 수 있는 정보는 저장 카드에서 확인하고 저장할 수 있습니다.
      </span>
    </div>
  )
}

export default function Chat() {
  const { refreshData, user, addChecklist, checklist } = useStore()
  const cachedSession = getChatSession<Msg>(user?.id)
  const [msgs, setMsgs] = useState<Msg[]>(() => cachedSession?.messages ?? [])
  const [input, setInput] = useState(() => cachedSession?.input ?? '')
  const [busy, setBusy] = useState(false)
  const [profileIntakeLoading, setProfileIntakeLoading] = useState(false)
  const [progress, setProgress] = useState(initialProgress)
  const [profile, setProfile] = useState<Obj | null>(null)
  const [profileError, setProfileError] = useState(false)
  const [handled, setHandled] = useState<Record<string, string>>(() => cachedSession?.handled ?? {})
  const [approvalError, setApprovalError] = useState('')
  const [intakeIncomeBasis, setIntakeIncomeBasis] = useState<'net' | 'gross' | ''>(() => cachedSession?.incomeBasis ?? '')

  const [params, setParams] = useSearchParams()
  const sentQ = useRef<string | null>(null)

  const active = useRef<AbortController | null>(null)
  const session = useRef<string | null>(cachedSession?.consultationId ?? null)
  const scroll = useRef<HTMLDivElement>(null)
  const answerStart = useRef<HTMLDivElement>(null)
  const endOfChat = useRef<HTMLDivElement>(null)
  const composer = useRef<HTMLTextAreaElement>(null)

  useEffect(() => {
    if (!user) return
    saveChatSession({ userId: user.id, messages: msgs, input, consultationId: session.current, handled, incomeBasis: intakeIncomeBasis })
  }, [user, msgs, input, handled, intakeIncomeBasis])

  // 상담 결과 → 신청 체크리스트 자동 연결: 정책 후보가 나오면 자격·서류·절차를 잘라 체크리스트로 만들고 옆 패널에 띄운다.
  const consultGroups = useMemo(() => {
    const ids: string[] = []
    for (const m of msgs) {
      if (m.role !== 'bot' || !m.result || !['completed', 'partial'].includes(m.result.status)) continue
      for (const card of rows(obj(m.result.response).candidate_cards)) {
        const g = policyChecklistGroup(card)
        if (g && !ids.includes(g.id)) ids.push(g.id)
      }
    }
    return ids
  }, [msgs])
  const checklistLeft = checklist
    .filter((g) => consultGroups.includes(g.id))
    .reduce((n, g) => n + g.items.filter((i) => !i.done).length, 0)
  const [freshGroups, setFreshGroups] = useState<string[]>([])
  useEffect(() => {
    const added: string[] = []
    for (const m of msgs) {
      if (m.role !== 'bot' || !m.result || !['completed', 'partial'].includes(m.result.status)) continue
      for (const card of rows(obj(m.result.response).candidate_cards)) {
        const g = policyChecklistGroup(card)
        if (g && !checklist.some((x) => x.id === g.id) && !added.includes(g.id)) { addChecklist(g); added.push(g.id) }
      }
    }
    if (added.length) setFreshGroups(added)
  }, [msgs]) // eslint-disable-line react-hooks/exhaustive-deps

  const last = [...msgs]
    .reverse()
    .find(m => {
      if (m.role !== 'bot' || !m.result) return false
      const preservedConsultation =
        m.result.consultation_id === session.current &&
        errorsThatPreserveConsultation.has(m.result.error_code ?? '')
      return !preservedConsultation
    })
    ?.result

  const pending =
    session.current &&
    last?.consultation_id === session.current &&
    ['waiting_for_user', 'partial'].includes(last.status)
      ? last.pending_input || []
      : []

  const changes =
    session.current &&
    last?.consultation_id === session.current &&
    last.status === 'waiting_for_user'
      ? [
          ...(last.basic_profile_changes || []),
          ...(last.financial_profile_changes || []),
        ].filter(c => !handled[c.change_id])
      : []

  // 상담 입력 확인 전용 상태
  const confirmation =
    session.current &&
    last?.consultation_id === session.current &&
    last.status === 'waiting_for_user'
      ? last.response.input_confirmation
      : undefined

  async function refresh(signal?: AbortSignal) {
    try {
      const p = await profileMeApi(signal)

      if (!signal?.aborted) {
        setProfile(p)
        setProfileError(false)
      }
    } catch {
      if (!signal?.aborted) {
        setProfile(null)
        setProfileError(true)
      }
    }
  }

  useEffect(() => {
    const c = new AbortController()

    void refresh(c.signal)

    return () => {
      c.abort()
      active.current?.abort()
      active.current = null
    }
  }, [])

  useEffect(() => {
    const frame = requestAnimationFrame(() => {
      const pane = scroll.current
      if (!pane) return
      const latest = msgs[msgs.length - 1]
      if (!busy && latest?.role === 'bot' && latest.result && ['completed', 'partial'].includes(latest.result.status) && answerStart.current) {
        const top = answerStart.current.getBoundingClientRect().top - pane.getBoundingClientRect().top + pane.scrollTop - 12
        pane.scrollTo({ top, behavior: 'smooth' })
      } else {
        pane.scrollTo({ top: pane.scrollHeight, behavior: 'smooth' })
      }
    })

    return () => cancelAnimationFrame(frame)
  }, [msgs, busy, progress, pending.length])

  async function run(
    text: string,
    answers?: Answers,
    retry = false,
    clarificationReply = false,
    displayText?: string,
    confirmationAction?: 'confirm' | 'consult_only',
    incomeBasis?: 'net' | 'gross',
  ): Promise<boolean> {
    if (
      active.current ||
      busy ||
      !text.trim() ||
      changes.length ||
      (confirmation && !confirmationAction)
    ) {
      return false
    }

    const c = new AbortController()
    const checkingProfile = !session.current && !clarificationReply && !confirmationAction
    if (checkingProfile) setIntakeIncomeBasis('')

    active.current = c
    setProgress(initialProgress())
    setProfileIntakeLoading(checkingProfile)
    setBusy(true)
    setApprovalError('')

    const id = uid()

    if (!retry) {
      setMsgs(p => [
        ...p,
        {
          id: uid(),
          role: 'user',
          text: displayText || text,
        },
      ])
    }

    setInput('')

    try {
      const r = await chatApi(
        text,
        session.current,
        c.signal,
        answers,
        clarificationReply,
        confirmationAction,
        event => {
          if (active.current === c && !c.signal.aborted) {
            setProgress(prev => reduceProgress(prev, event))
          }
        },
        incomeBasis,
      )

      if (active.current !== c) {
        return false
      }

      if (r.consultation_id) {
        session.current = r.consultation_id
      }

      setMsgs(p => [
        ...p,
        {
          id,
          role: 'bot',
          text: r.response.answer,
          result: r,
          error: r.status === 'failed',
          request: {
            text,
            answers,
            clarificationReply,
            displayText,
            confirmationAction,
            incomeBasis,
          },
        },
      ])

      if (
        r.response.profile_saved === true ||
        (
          confirmationAction === 'confirm' &&
          (confirmation?.save_consent_required || incomeBasis === 'net')
        )
      ) {
        void refresh()
        void refreshData()
      }

      return r.status !== 'failed'
    } catch (e) {
      if (
        active.current !== c ||
        c.signal.aborted
      ) {
        return false
      }

      setMsgs(p => [
        ...p,
        {
          id,
          role: 'bot',
          text:
            e instanceof Error
              ? e.message
              : '상담 요청 오류',
          error: true,
          request: {
            text,
            answers,
            clarificationReply,
            displayText,
            confirmationAction,
            incomeBasis,
          },
        },
      ])

      return false
    } finally {
      if (active.current === c) {
        active.current = null
        setProgress(initialProgress())
        setProfileIntakeLoading(false)
        setBusy(false)
      }
    }
  }

  useEffect(() => {
    const q = params.get('q')

    if (!q) {
      sentQ.current = null
      return
    }

    // React StrictMode runs mount effects once more in development. Start the
    // request after that cleanup so it cannot abort the first chat request.
    const timer = window.setTimeout(() => {
      if (sentQ.current === q) {
        return
      }

      sentQ.current = q
      setParams({}, { replace: true })
      void run(q)
    }, 0)

    return () => window.clearTimeout(timer)
  }, [params])

  function stop() {
    if (!active.current) {
      return
    }

    active.current.abort()
    active.current = null
    session.current = null

    setProgress(initialProgress())
    setProfileIntakeLoading(false)
    setBusy(false)

    setMsgs(p => [
      ...p,
      {
        id: uid(),
        role: 'bot',
        text:
          '응답 표시를 중단했습니다. 숨은 서버 결과와 섞이지 않도록 다음 질문은 새 상담에서 시작합니다.',
      },
    ])
  }

  function reset() {
    clearChatSession()
    active.current?.abort()
    active.current = null
    session.current = null

    setMsgs([])
    setInput('')
    setProgress(initialProgress())
    setProfileIntakeLoading(false)
    setBusy(false)
    setHandled({})
    setApprovalError('')
    setIntakeIncomeBasis('')
  }

  // 기존 대화는 남기고, 수정한 질문으로 새 상담을 시작한다.
  function editConfirmation() {
    if (busy || !confirmation) {
      return
    }

    const original =
      [...msgs]
        .reverse()
        .find(m => m.role === 'user')
        ?.text || ''

    session.current = null

    setMsgs(p => [
      ...p,
      { id: uid(), role: 'user', text: '수정할게요' },
    ])
    setHandled({})
    setApprovalError('')
    setInput(original)

    requestAnimationFrame(() => {
      composer.current?.focus()
    })
  }

  async function approve(
    c: Pick<Change, 'change_id'>,
    action: 'approve' | 'reject',
    incomeBasis?: IncomeBasis,
    annualGrossIncome?: number,
  ) {
    if (!session.current || busy) {
      return
    }

    const sid = session.current

    setBusy(true)
    setApprovalError('')

    try {
      const r = await approveChatChange(
        sid,
        c.change_id,
        action,
        incomeBasis,
        annualGrossIncome,
      )

      if (session.current !== sid) {
        return
      }

      setHandled(prev => ({
        ...prev,
        [c.change_id]: r.status,
      }))

      const text =
        r.status === 'approved'
          ? '프로필 변경이 승인되어 저장되었습니다.'
          : '프로필 변경 요청을 취소했습니다.'

      if (!c.change_id.startsWith('profile_save_')) {
        setMsgs(prev => [...prev, { id: uid(), role: 'bot', text }])
      }

      if (r.status === 'approved') {
        void refresh()
        void refreshData()
      }
    } catch (e) {
      if (session.current === sid) {
        setApprovalError(
          e instanceof Error ? e.message : '승인 실패',
        )
      }
    } finally {
      if (session.current === sid) {
        setBusy(false)
      }
    }
  }

  function prepareRegistration(card: Obj) {
    if (
      busy ||
      changes.length ||
      confirmation ||
      (pending.length > 0 &&
        last?.status === 'waiting_for_user')
    ) {
      return
    }

    const name = [
      str(card.institution_name),
      str(card.name),
    ]
      .filter(Boolean)
      .join(' ')

    const question =
      card.agent === 'policy'
        ? `${name} 실제 수혜 정보를 프로필에 등록하고 싶어요. 실제 상태, 지원금과 시작일: `
        : `${name} 실제 가입 정보를 프로필에 등록하고 싶어요. 실제 계약 상태, 가입금액과 적용금리: `

    if (
      input.trim() &&
      !window.confirm(
        '작성 중인 질문을 실제 계약 등록 상담 초안으로 바꿀까요?',
      )
    ) {
      return
    }

    setInput(question)
    composer.current?.focus()
  }

  function renderProfileSaveCard(m: Msg) {
    const offer = m.result?.response.profile_save
    if (!offer || m.result?.consultation_id !== session.current) return null
    return <ProfileSaveCard key={offer.change_id}
      offer={offer}
      busy={busy}
      receipt={handled[offer.change_id]}
      onAction={(action, basis, gross) => { void approve(offer, action, basis, gross) }}
    />
  }

  const b = obj(profile?.basic_profile)
  const f = obj(profile?.financial_profile)
  const reportedIncome = confirmation?.fields.reported_monthly_income_krw
  const needsIncomeBasis = typeof reportedIncome === 'number'
  const hasProfileSave = Boolean(confirmation?.profile_candidates?.length) ||
    (needsIncomeBasis && intakeIncomeBasis === 'net')

  return (
    <div
      className="chat-layout"
      style={{ maxWidth: 1240, margin: '0 auto' }}
    >
      <section
        className="chat-main"
        aria-label="상담 대화"
      >
        <header className="chat-head">
          <div className="row">
            <Finy
              size={40}
              mood={busy ? 'thinking' : 'idle'}
            />

            <div>
              <div style={{ fontWeight: 700 }}>피니 · 청년 금융상담</div>
              <div className="xs faint row" style={{ gap: 5 }}>
                <span className="dot" style={{ color: 'var(--green)' }} />
                검증된 상담 결과 기반
              </div>
            </div>
          </div>

          <div className="row">
            {/* 좁은 화면에서는 오른쪽 레일이 아래로 내려가므로, 체크리스트 패널을 여는 버튼을 헤더에 둔다(입력창을 가리지 않도록). */}
            <button
              type="button"
              className="btn btn-sm chat-checklist-mobile"
              onClick={() => window.dispatchEvent(new Event('finpath:open-checklist'))}
            >
              <ListChecks size={14} />
              체크리스트
              {checklistLeft > 0 && <span className="cl-count">{checklistLeft}</span>}
            </button>
            {msgs.length > 0 && (
              <button
                className="btn btn-sm"
                disabled={busy && !active.current}
                onClick={reset}
              >
                새 대화
              </button>
            )}
          </div>
        </header>

        <div
          className="chat-scroll"
          ref={scroll}
          aria-live="polite"
        >
          {msgs.length === 0 && (
            <div
              style={{
                margin: 'auto 0',
                textAlign: 'center',
                padding: '20px 0',
              }}
            >
              <Finy
                size={96}
                mood="float"
                hello
                style={{ display: 'block', margin: '0 auto 12px' }}
              />

              <h2 style={{ margin: 0, fontSize: 24, letterSpacing: '-0.03em' }}>
                무엇을 도와드릴까요?
              </h2>

              <p className="muted" style={{ margin: '8px auto 22px', maxWidth: 460 }}>
                저축·목표·금융상품과 청년 정책을 상담해 보세요.
              </p>

              <div
                className="chips"
                style={{ justifyContent: 'center', maxWidth: 640, margin: '0 auto' }}
              >
                {suggestions.map(s => (
                  <button
                    key={s}
                    className="chip"
                    onClick={() => void run(s)}
                  >
                    {s}
                  </button>
                ))}
              </div>
            </div>
          )}

          {msgs.map(m =>
            m.role === 'user' ? (
              <div
                className="msg user"
                key={m.id}
              >
                <div className="bubble-user">
                  {m.text}
                </div>
              </div>
            ) : (
              <div
                className="msg"
                key={m.id}
              >
                <Finy
                  size={34}
                  mood="still"
                />

                <div className="bot-body">
                  {traceChips(m.result, hasProfileConfirmation(m.result, msgs)).length > 0 && (
                    <div className="agent-trace" aria-label="Agent 처리 상태">
                      {traceChips(m.result, hasProfileConfirmation(m.result, msgs)).map(c => (
                        <span
                          key={c.name}
                          className={`agent-step done trace-${c.state}`}
                          title={chipTitles[c.state]}
                        >
                          {c.state === 'failed' ? <X size={12} />
                            : c.state === 'review' ? <CircleAlert size={12} />
                            : <Check size={12} />}
                          {c.label}
                        </span>
                      ))}
                    </div>
                  )}

                  {m.result &&
                  ['completed', 'partial'].includes(
                    m.result.status,
                  ) ? (
                    <div>
                      {m === msgs[msgs.length - 1] && <div ref={answerStart} />}
                      {!!m.result.response.consultation_summary?.length && (
                        <div
                          className="card-flat stack profile-confirmation"
                          style={{ marginBottom: 16 }}
                        >
                          <div className="card-title">
                            입력하신 상담 정보
                          </div>

                          <div className="profile-confirmation-grid">
                            {m.result.response.consultation_summary.map(item => (
                              <div
                                key={item.field}
                                className="profile-confirmation-item"
                              >
                                <span className="small muted">
                                  {item.label}
                                </span>
                                <b>
                                  {confirmationValue(item.field, item.value)}
                                </b>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}

                      <ConsultationResult
                        result={m.result}
                        busy={busy || !!changes.length}
                        activeSession={
                          !!m.result.consultation_id &&
                          m.result.consultation_id ===
                            session.current
                        }
                        registerBlocked={
                          pending.length > 0 &&
                          last?.status === 'waiting_for_user'
                        }
                        onRegister={prepareRegistration}
                        profileSaveCard={renderProfileSaveCard(m)}
                        handled={handled}
                        onApprove={(change_id, action) =>
                          void approve(
                            { change_id },
                            action,
                          )
                        }
                      />
                    </div>
                  ) : m.error ? (
                    <Notice tone="danger">
                      {m.result && (
                        <div className="xs">
                          {restrictedInputErrors.has(m.result.error_code ?? '')
                            ? '요청 제한'
                            : statusNames[m.result.status]}
                        </div>
                      )}
                      <div style={{ whiteSpace: 'pre-wrap' }}>{m.text}</div>
                    </Notice>
                  ) : (
                    <>
                      {m.result && (
                        <div className="xs faint">
                          {statusNames[m.result.status]}
                        </div>
                      )}
                      <div className="bot-text">{m.text}</div>
                      {/* 보유 계약 등록 제안은 추가 확인 상태로 오므로 결과 화면 밖에서 그린다. */}
                      {!!m.result?.consultation_id &&
                        m.result.consultation_id === session.current &&
                        (m.result.response.profile_registration_suggestions ?? []).map((s, i) => (
                          <ContractSuggestion
                            key={s.change_id || i}
                            suggestion={s}
                            busy={busy}
                            receipt={handled[s.change_id]}
                            onApprove={(change_id, action) => void approve({ change_id }, action)}
                          />
                        ))}
                    </>
                  )}

          {!['completed', 'partial'].includes(m.result?.status || '') && renderProfileSaveCard(m)}

          {m.result?.response.profile_saved && (
            <div className="row" style={{ gap: 8, flexWrap: 'wrap' }}>
              <b className="small" role="status">프로필에 저장했습니다.</b>
              <Link className="btn btn-sm" to="/profile">프로필에서 확인</Link>
            </div>
          )}

          {m.result?.response.profile_save_unavailable && (
            <div className="small muted" role="status">프로필 저장에 필요한 정보를 확인하지 못했습니다.</div>
          )}

          {/* 입력 정보 확인 카드 */}
          {confirmation && m.result === last && (
            <div
              className="card-flat stack profile-confirmation"
            >
              <div className="card-title">추출된 프로필 정보</div>

              <span className="small muted">
                입력하신 내용이 맞는지 확인해 주세요.
                {' 저장 대상으로 표시된 정보만 프로필에 반영됩니다.'}
              </span>

              {needsIncomeBasis && (
                <fieldset className="income-basis-fieldset" disabled={busy}>
                  <legend>입력한 월급 {confirmationValue('reported_monthly_income_krw', reportedIncome)}은 어떤 금액인가요?</legend>
                  <div className="income-basis-options">
                    <label className={`income-basis-option ${intakeIncomeBasis === 'net' ? 'selected' : ''}`}>
                      <input type="radio" name="intake-income-basis" value="net" checked={intakeIncomeBasis === 'net'} onChange={() => setIntakeIncomeBasis('net')} />
                      <span className="income-basis-mark" aria-hidden="true"><Check size={15} /></span>
                      <span className="income-basis-copy"><strong>세후 월급</strong><small>월 수령액으로 프로필에 저장</small></span>
                    </label>
                    <label className={`income-basis-option ${intakeIncomeBasis === 'gross' ? 'selected' : ''}`}>
                      <input type="radio" name="intake-income-basis" value="gross" checked={intakeIncomeBasis === 'gross'} onChange={() => setIntakeIncomeBasis('gross')} />
                      <span className="income-basis-mark" aria-hidden="true"><Check size={15} /></span>
                      <span className="income-basis-copy"><strong>세전 월급</strong><small>이번 상담에만 사용하고 소득은 저장하지 않음</small></span>
                    </label>
                  </div>
                </fieldset>
              )}

              {(confirmation.profile_candidates?.length || (needsIncomeBasis && intakeIncomeBasis === 'net')) ? (
                <div className="stack profile-confirmation-section">
                  <b className="small">확인 후 저장할 수 있는 정보</b>
                  <div className="profile-confirmation-grid">
                  {confirmation.profile_candidates?.map(item => (
                    <div key={item.field} className="profile-confirmation-item">
                      <span className="small muted">{item.label}</span>
                      <b>
                        {item.expected_value !== undefined &&
                          `${item.expected_value === null ? '미입력' : confirmationValue(item.field, item.expected_value)} → `}
                        {confirmationValue(item.field, item.value)}
                      </b>
                    </div>
                  ))}
                  {needsIncomeBasis && intakeIncomeBasis === 'net' && (
                    <div className="profile-confirmation-item">
                      <span className="small muted">세후 월급 · 월 수령액</span>
                      <b>{confirmationValue('monthly_net_income_krw', reportedIncome)}</b>
                    </div>
                  )}
                  </div>
                </div>
              ) : null}

              {needsIncomeBasis && intakeIncomeBasis === 'gross' && (
                <span className="small muted">세전 월급은 이번 상담에만 사용합니다. 세전 연소득으로 자동 환산하거나 저장하지 않습니다.</span>
              )}

              {confirmation.consultation_only?.length ? (
                <div className="stack profile-confirmation-section">
                  <b className="small">이번 상담에만 사용할 정보</b>
                  <div className="profile-confirmation-grid">
                  {confirmation.consultation_only.filter(item => !(needsIncomeBasis && intakeIncomeBasis === 'net' && item.field === 'reported_monthly_income_krw')).map(item => (
                    <div key={item.field} className="profile-confirmation-item">
                      <span className="small muted">{item.label}</span>
                      <b>{confirmationValue(item.field, item.value)}</b>
                    </div>
                  ))}
                  </div>
                  <span className="xs muted">
                    월 저축 예정액·현재 저축액·나이 등은 프로필 자산이나 생년월일로 저장하지 않습니다.
                  </span>
                </div>
              ) : null}

              {!confirmation.profile_candidates?.length && !confirmation.consultation_only?.length ? (
                Object.keys(confirmation.fields).length ? (
                  <div className="profile-confirmation-grid">
                    {Object.entries(confirmation.fields).map(([key, value]) => (
                      <div key={key} className="profile-confirmation-item">
                        <span className="small muted">{confirmation.labels[key] || key}</span>
                        <b>{confirmationValue(key, value)}</b>
                      </div>
                    ))}
                  </div>
                ) : (
                  <span className="small muted">이번 질문에서 추출한 프로필 항목은 없습니다. 상담을 진행하면 저장된 프로필을 조회해 사용합니다.</span>
                )
              ) : null}

              <div
                className="row profile-confirmation-actions"
              >
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={busy || (needsIncomeBasis && !intakeIncomeBasis)}
                  onClick={() =>
                    void run(
                      '상담 정보가 맞습니다. 상담을 진행해 주세요.',
                      undefined,
                      false,
                      false,
                      undefined,
                      'confirm',
                      intakeIncomeBasis || undefined,
                    )
                  }
                >
                  {hasProfileSave
                    ? '확인 및 저장 동의 후 상담 진행'
                    : '맞아요, 상담 진행'}
                </button>

                {(confirmation.save_consent_required || needsIncomeBasis) && (
                  <button
                    type="button"
                    className="btn"
                    disabled={busy}
                    onClick={() => void run(
                      '프로필에는 저장하지 않고 상담만 진행해 주세요.',
                      undefined, false, false, undefined, 'consult_only', intakeIncomeBasis || undefined,
                    )}
                  >
                    저장 없이 상담
                  </button>
                )}
                <button
                  type="button"
                  className="btn"
                  disabled={busy}
                  onClick={editConfirmation}
                >
                  수정할게요
                </button>
              </div>

              <span className="xs muted">
                저장 동의를 선택한 경우에만 기존 승인 서비스의 검증을 거쳐 지원되는 필드를 저장합니다.
                저장 없이 상담을 선택하면 이번 상담에만 사용합니다.
                수정 시 원래 질문을 편집해 새 상담으로 시작합니다.
              </span>
            </div>
          )}

                  {m.error &&
                    m.request &&
                    !restrictedInputErrors.has(m.result?.error_code ?? '') &&
                    m === msgs[msgs.length - 1] && (
                      <button
                        className="btn btn-sm"
                        style={{ alignSelf: 'flex-start' }}
                        disabled={busy}
                        onClick={() =>
                          void run(
                            m.request!.text,
                            m.request!.answers,
                            true,
                            m.request!
                              .clarificationReply,
                            m.request!.displayText,
                            m.request!
                              .confirmationAction,
                            m.request!.incomeBasis,
                          )
                        }
                      >
                        <RotateCcw size={13} />
                        다시 시도
                      </button>
                    )}
                </div>
              </div>
            ),
          )}

          {busy && (active.current ? (
            <ChatProgress
              state={progress}
              profileIntake={profileIntakeLoading}
              profileCompleted={!!session.current && msgs.some(message =>
                message.role === 'bot' &&
                message.result?.consultation_id === session.current &&
                !!message.result.response.input_confirmation,
              )}
            />
          ) : (
            <div className="row small muted">
              <Loader2 size={16} />
              프로필 변경 요청을 처리하고 있습니다.
            </div>
          ))}

          {/* 기존 추가 질문 */}
          {!busy && pending.length > 0 &&
            !changes.length && (
              <Clarifications
                questions={pending}
                busy={busy}
                onSubmit={(
                  a,
                  natural,
                  display,
                ) =>
                  run(
                    natural ||
                      '추가 질문에 대한 답변입니다.',
                    a,
                    false,
                    true,
                    display,
                  )
                }
              />
            )}

          {/* 기존 프로필 저장 승인 */}
          {changes.length > 0 && (
            <div
              className="card-flat stack"
              style={{ padding: 16, marginLeft: 46 }}
            >
              <div className="card-title">프로필 변경 확인</div>

              {changes.map(c => (
                <div key={c.change_id}>
                  <div className="small">
                    {names[c.field] || c.field}
                    {': '}
                    {typeof c.value === 'number'
                      ? amount(c.value)
                      : '프로필 화면에서 확인'}
                  </div>

                  <div className="row">
                    <button
                      className="btn btn-primary btn-sm"
                      disabled={
                        busy || !c.supported
                      }
                      onClick={() =>
                        void approve(c, 'approve')
                      }
                    >
                      승인 및 저장
                    </button>

                    <button
                      className="btn btn-sm"
                      disabled={busy}
                      onClick={() =>
                        void approve(c, 'reject')
                      }
                    >
                      취소
                    </button>

                    {!c.supported && (
                      <Link
                        to="/profile"
                        className="small"
                      >
                        프로필 관리
                      </Link>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}

          {approvalError && (
            <p
              className="clarification-field"
              role="alert"
            >
              {approvalError}
            </p>
          )}

          {!busy && pending.length > 0 &&
            last?.status === 'partial' && (
              <p className="xs muted">
                위 항목에 답하면 미완료 계산을 다시 검토합니다.
                다른 질문은 아래 채팅창에서 입력하세요.
              </p>
            )}
          <div ref={endOfChat} aria-hidden="true" />
        </div>

        <div className="composer">
          <div className="composer-box">
            <textarea
              ref={composer}
              value={input}
              rows={1}
              maxLength={6000}
              disabled={
                !!changes.length ||
                !!confirmation
              }
              aria-label="질문 입력"
              placeholder="질문 또는 추가 답변을 입력해 주세요"
              onChange={e =>
                setInput(e.target.value)
              }
              onKeyDown={e => {
                if (
                  e.key === 'Enter' &&
                  !e.shiftKey &&
                  !e.nativeEvent.isComposing
                ) {
                  e.preventDefault()
                  void run(input)
                }
              }}
            />

            {busy ? (
              <button
                className="btn btn-primary btn-icon"
                aria-label="응답 표시 중단"
                onClick={stop}
                disabled={!active.current}
              >
                <Square size={14} fill="currentColor" />
              </button>
            ) : (
              <button
                className="btn btn-blue btn-icon"
                aria-label="전송"
                disabled={
                  !input.trim() ||
                  !!changes.length ||
                  !!confirmation
                }
                onClick={() => void run(input)}
              >
                <ArrowUp size={18} />
              </button>
            )}
          </div>

          <div
            className="xs faint"
            style={{
              textAlign: 'center',
              marginTop: 8,
            }}
          >
            상담 결과는 참고용입니다.
            최종 가입 및 승인 조건은 공식 기관에서 확인하세요.
          </div>
        </div>
      </section>

      <aside className="side-panel" aria-label="상담 정보">
        <ChecklistRail groupIds={consultGroups} fresh={freshGroups} />
        <div
          className="card"
          style={{ padding: 18 }}
        >
          <div className="side-head">
            <h3 className="card-title">
              <UserRound size={15} />
              내 금융 프로필
            </h3>

            <Link to="/profile" className="side-link">
              관리
            </Link>
          </div>

          {profileError ? (
            <p className="small muted">
              프로필 조회 실패 · 상담은 별도 확인 후 진행됩니다.
            </p>
          ) : !profile ? (
            <p className="small muted">
              조회 중
            </p>
          ) : (
            <>
              {[
                [
                  '월 실수령액',
                  amount(
                    f.monthly_net_income_krw,
                  ),
                ],
                [
                  '세전 연소득',
                  amount(
                    f.annual_gross_income_krw,
                  ),
                ],
                [
                  '가용 자산',
                  amount(
                    f.available_assets_krw,
                  ),
                ],
                [
                  '지역',
                  [
                    str(b.region_sido),
                    str(b.region_sigungu),
                  ]
                    .filter(Boolean)
                    .join(' ') || '미확인',
                ],
              ].map(([k, v]) => (
                <div
                  key={k}
                  className="row between small"
                  style={{ padding: '5px 0' }}
                >
                  <span className="muted">{k}</span>
                  <span className="num" style={{ fontWeight: 600 }}>{v}</span>
                </div>
              ))}
            </>
          )}
        </div>

        <SavedConsultations
          compact
          disabled={
            busy ||
            !!changes.length ||
            !!confirmation ||
            (pending.length > 0 &&
              last?.status === 'waiting_for_user')
          }
        />

        <details
          className="card agent-log"
          style={{ padding: 18 }}
        >
          <summary className="side-head" style={{ marginBottom: 0, cursor: 'pointer', listStyle: 'none' }}>
            <h3 className="card-title">
              <Activity size={15} />
              Agent 실행 로그
            </h3>
            <span className="side-link">펼치기</span>
          </summary>
          <div style={{ marginTop: 10 }}>

          {last?.execution ? (
            <div className="stack" style={{ gap: 8 }}>
              <div className="xs faint">
                route{' '}
                <b style={{ color: 'var(--text-2)' }}>
                  {last.execution.route || '입력 확인'}
                </b>
                {' · LLM '}
                <span className="num" style={{ color: 'var(--text-2)' }}>
                  {last.execution.llm_calls ?? 0}회
                </span>
              </div>

              {stageRows(last.execution.events).map(e => (
                <div key={e.name} className="row between small">
                  <span className="row" style={{ gap: 6 }}>
                    {e.failed
                      ? <X size={13} color="var(--red)" />
                      : <Check size={13} color="var(--green)" />}
                    {stageNames[e.name]}
                    {e.count > 1 && <span className="xs faint">×{e.count}</span>}
                  </span>
                  <span className="num faint">
                    {(e.ms / 1000).toFixed(2)}s
                  </span>
                </div>
              ))}

              <div
                className="row between small"
                style={{ borderTop: '1px solid var(--border)', paddingTop: 8 }}
              >
                <span className="muted">총 처리 시간</span>
                <span className="num" style={{ fontWeight: 700 }}>
                  {typeof last.execution.elapsed_ms === 'number'
                    ? (last.execution.elapsed_ms / 1000).toFixed(2) + 's'
                    : '실행 전'}
                </span>
              </div>

              {(last.execution.tasks || []).length > 0 && (
                <details>
                  <summary className="xs faint" style={{ cursor: 'pointer' }}>
                    작업 상세
                  </summary>
                  {(last.execution.tasks || []).map(t => (
                    <div
                      key={t.task_id}
                      className="xs muted"
                      style={{ borderTop: '1px solid var(--border)', paddingTop: 5, marginTop: 5 }}
                    >
                      {agentNames[t.agent] || t.agent}
                      {' · '}
                      {t.scenario_id || '공통/단일'}
                      {t.candidate_scope
                        ? ' · 후보 ' + t.candidate_scope.candidate_id
                        : ''}
                      {' · '}
                      {statusNames[t.status] || t.status}
                    </div>
                  ))}
                </details>
              )}
            </div>
          ) : (
            <div className="small faint">
              실제 실행 결과가 여기에 표시됩니다.
            </div>
          )}
          </div>
        </details>
      </aside>
    </div>
  )
}
