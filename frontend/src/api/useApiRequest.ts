import { useEffect, useState } from 'react'

/** key가 바뀌면 (delay ms 뒤) 다시 불러온다. 이전 데이터는 새 응답이 올 때까지 유지한다. */
export function useApiRequest<T>(key: string, load: (signal: AbortSignal) => Promise<T>, delay = 0) {
  const [state, setState] = useState<{ key: string; data?: T; error?: unknown }>({ key: '' })
  const [last, setLast] = useState<T | null>(null)
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    const ctrl = new AbortController()
    const timer = setTimeout(() => {
      load(ctrl.signal)
        .then((data) => { if (!ctrl.signal.aborted) { setState({ key, data }); setLast(data) } })
        .catch((error) => { if (!ctrl.signal.aborted) setState({ key, error }) })
    }, delay)
    return () => { clearTimeout(timer); ctrl.abort() }
    // key가 요청 전체를 대표한다.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, attempt])
  const settled = state.key === key ? state : null
  return {
    data: settled?.data ?? null,
    last,
    error: settled?.error ?? null,
    loading: !settled,
    retry: () => { setState({ key: '' }); setAttempt((n) => n + 1) },
  }
}
