import { CheckCircle2, CircleAlert, Loader2 } from 'lucide-react'
import { agentLabels, progressGroups, type ProgressState } from '../api/chatProgress'
import './chat-progress.css'

export default function ChatProgress({ state }: { state: ProgressState }) {
  const groups = progressGroups(state)
  const terminal = state.runStatus !== null && state.runStatus !== 'running'
  const active = terminal ? [] : groups.filter(g => g.running > 0)
  const headline = terminal ? '상담 응답을 받고 있습니다.'
    : active.length ? `${active.map(g => agentLabels[g.agent] + (g.running > 1 ? ` (${g.running}건)` : '')).join(' · ')} 진행 중`
    : groups.length ? '다음 상담 단계를 준비하고 있습니다.' : '상담 요청을 처리하고 있습니다.'
  return (
    <div className="chat-progress small muted" aria-label="상담 진행 상황">
      <div className="chat-progress-heading row">
        <Loader2 size={16} className="chat-progress-spin" aria-hidden="true" />
        <span>{headline}</span>
      </div>
      {groups.length > 0 && !terminal && (
        <div className="chat-progress-agents" aria-label="에이전트별 작업 상태">
          {groups.map(g => {
            const counts = [g.running ? `진행 ${g.running}` : '', g.completed ? `완료 ${g.completed}` : '',
              g.needs_input ? `정보 필요 ${g.needs_input}` : '', g.failed ? `실패 ${g.failed}` : '',
              g.skipped ? `생략 ${g.skipped}` : '', g.cancelled ? `중단 ${g.cancelled}` : ''].filter(Boolean).join(' · ')
            const status = g.running ? 'running' : g.failed || g.needs_input ? 'attention' : g.completed ? 'completed' : 'other'
            return (
              <span key={g.agent} className={`chat-progress-agent ${status}`}>
                {status === 'running' ? <Loader2 size={13} className="chat-progress-spin" aria-hidden="true" />
                  : status === 'attention' ? <CircleAlert size={13} aria-hidden="true" />
                  : status === 'completed' ? <CheckCircle2 size={13} aria-hidden="true" /> : null}
                {agentLabels[g.agent]} <span className="chat-progress-count">{counts}</span>
              </span>
            )
          })}
        </div>
      )}
      {state.gap && <div className="xs muted">일부 진행 이벤트가 누락되었습니다. 최종 상담 결과를 기다리고 있습니다.</div>}
    </div>
  )
}
