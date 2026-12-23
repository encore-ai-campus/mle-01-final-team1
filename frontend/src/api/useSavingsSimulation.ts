import { useEffect, useState } from 'react'
import { simulateSavings } from './simulation'
import { simulationRequest, type SavingsSimulationInput, type SavingsSimulationResult } from '../data/savingsSimulation'

// 입력이 바뀌면 잠깐 기다렸다가 계산 API를 부른다. 이전 결과는 새 결과가 올 때까지 흐리게 보여준다.
export function useSavingsSimulation(input: SavingsSimulationInput | null) {
  const [state, setState] = useState<{ key: string; result?: SavingsSimulationResult; error?: string }>({ key: '' })
  const [last, setLast] = useState<SavingsSimulationResult | null>(null)
  const [attempt, setAttempt] = useState(0)
  const key = input ? JSON.stringify(simulationRequest(input)) : ''
  useEffect(() => {
    if (!input) return
    const ctrl = new AbortController()
    const timer = setTimeout(() => {
      simulateSavings(input, ctrl.signal)
        .then((result) => { if (!ctrl.signal.aborted) { setState({ key, result }); setLast(result) } })
        .catch((e) => { if (!ctrl.signal.aborted) setState({ key, error: e instanceof Error ? e.message : '시뮬레이션 계산에 실패했습니다.' }) })
    }, 300)
    return () => { clearTimeout(timer); ctrl.abort() }
    // key가 입력 전체를 대표한다.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, attempt])
  const settled = state.key === key ? state : null
  return {
    result: settled?.result ?? null,
    last,
    error: settled?.error ?? '',
    loading: !!input && !settled,
    retry: () => { setState({ key: '' }); setAttempt((n) => n + 1) },
  }
}
