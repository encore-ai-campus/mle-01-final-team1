import { Check, CircleAlert, Loader2 } from 'lucide-react'
import { agentLabels, progressGroups, type Agent, type ProgressState } from '../api/chatProgress'
import { Finy } from './Finy'
import './chat-progress.css'

// 데모와 같은 영문 칩 이름 (답변 완료 후 칩과 동일한 표기)
const chipNames: Record<Agent, string> = {
  supervisor: 'Supervisor',
  profile: 'Profile',
  product: 'Product',
  policy: 'Policy',
  fund: 'Fund',
  evidence: 'Evidence',
  reflection: 'Reflection',
  final_advice: 'Final Advice',
}

export default function ChatProgress({ state, profileIntake = false, profileCompleted = false }: { state: ProgressState; profileIntake?: boolean; profileCompleted?: boolean }) {
  const groups = progressGroups(state)
  const terminal = state.runStatus !== null && state.runStatus !== 'running'
  const active = terminal ? [] : groups.filter(g => g.running > 0)
  const headline = terminal ? '상담 응답을 받고 있습니다.'
    : active.length ? `${active.map(g => agentLabels[g.agent] + (g.running > 1 ? ` (${g.running}건)` : '')).join(' · ')} 진행 중`
    : groups.length ? '다음 상담 단계를 준비하고 있습니다.'
    : profileIntake ? '입력한 프로필 정보를 확인하고 있습니다.' : '상담 요청을 처리하고 있습니다.'
  return (
    <div className="msg" aria-label="상담 진행 상황">
      <Finy size={34} mood="thinking" />
      <div className="bot-body">
        <div className="agent-trace" aria-label="에이전트별 작업 상태">
          {profileCompleted && !groups.some(g => g.agent === 'profile') && (
            <span className="agent-step done" title={agentLabels.profile}>
              <Check size={12} aria-hidden="true" />
              {chipNames.profile}
            </span>
          )}
          {groups.length === 0 && (
            <span className="agent-step running">
              <Loader2 size={12} className="spin" aria-hidden="true" />
              {profileIntake ? chipNames.profile : chipNames.supervisor}
            </span>
          )}
          {groups.map(g => {
            const total = g.running + g.completed + g.failed + g.needs_input + g.skipped + g.cancelled
            const status = g.running && !terminal ? 'running' : g.failed || g.needs_input ? 'attention' : g.completed ? 'done' : 'wait'
            return (
              <span
                key={g.agent}
                className={`agent-step ${status === 'attention' ? 'done chat-progress-attention' : status}`}
                title={agentLabels[g.agent]}
              >
                {status === 'running' ? <Loader2 size={12} className="spin" aria-hidden="true" />
                  : status === 'attention' ? <CircleAlert size={12} aria-hidden="true" />
                  : status === 'done' ? <Check size={12} aria-hidden="true" />
                  : <span className="dot" style={{ opacity: 0.4 }} />}
                {chipNames[g.agent]}
                {total > 1 && <span className="chat-progress-count">×{total}</span>}
              </span>
            )
          })}
        </div>
        <div className="small faint">{headline}</div>
        {state.gap && <div className="xs faint">일부 진행 이벤트가 누락되었습니다. 최종 상담 결과를 기다리고 있습니다.</div>}
      </div>
    </div>
  )
}
