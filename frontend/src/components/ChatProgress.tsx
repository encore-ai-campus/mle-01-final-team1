import { Check, CircleAlert, Loader2 } from 'lucide-react'
import { agentLabels, agentChipName, progressGroups, type ProgressState } from '../api/chatProgress'
import { Finy } from './Finy'
import './chat-progress.css'

export default function ChatProgress({ state, profileIntake = false, profileCompleted = false }: { state: ProgressState; profileIntake?: boolean; profileCompleted?: boolean }) {
  const groups = progressGroups(state)
  const terminal = state.runStatus !== null && state.runStatus !== 'running'
  const active = terminal ? [] : groups.filter(g => g.running > 0)
  // Agent 사이 대기 문구: 답변 작성이 끝났으면 마무리, 아니면 준비 중으로 보인다.
  const adviceDone = groups.some(g => g.agent === 'final_advice' && g.completed > 0)
  const headline = terminal ? '답변을 불러오고 있습니다.'
    : active.length ? `${active.map(g => agentLabels[g.agent] + (g.running > 1 ? ` (${g.running}건)` : '')).join(' · ')} 진행 중`
    : groups.length ? (adviceDone ? '답변을 마무리하고 있습니다.' : '답변을 준비하고 있습니다.')
    : profileIntake ? '입력한 프로필 정보를 확인하고 있습니다.' : '상담 요청을 처리하고 있습니다.'
  return (
    <div className="msg" aria-label="상담 진행 상황">
      <Finy size={34} mood="thinking" />
      <div className="bot-body">
        <div className="agent-trace" aria-label="에이전트별 작업 상태">
          {profileCompleted && !groups.some(g => g.agent === 'profile') && (
            <span className="agent-step done" title={agentLabels.profile}>
              <Check size={12} aria-hidden="true" />
              {agentChipName('profile')}
            </span>
          )}
          {groups.length === 0 && (
            <span className="agent-step running">
              <Loader2 size={12} className="spin" aria-hidden="true" />
              {agentChipName(profileIntake ? 'profile' : 'supervisor')}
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
                {agentChipName(g.agent)}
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
