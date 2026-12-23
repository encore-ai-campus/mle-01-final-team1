import { useEffect, useState } from 'react'
import { authFetch, readJson } from './authFetch'
import {
  catalogSearchParams, parseCatalogDetail, parseCatalogPage, parseRateOptions,
  type CatalogDetail, type CatalogPage, type CatalogQuery,
} from '../data/catalog'
import type { RateOption } from '../data/real.gen'

const FAILED = '금융 정보를 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.'

export class CatalogNotFoundError extends Error {}

export async function fetchCatalogPage(query: CatalogQuery, signal?: AbortSignal): Promise<CatalogPage> {
  const response = await authFetch(`/api/catalog/items?${catalogSearchParams(query)}`, { signal })
  return parseCatalogPage(await readJson(response, FAILED))
}

export async function fetchCatalogItem(id: string, signal?: AbortSignal): Promise<CatalogDetail> {
  const response = await authFetch(`/api/catalog/items/${encodeURIComponent(id)}`, { signal })
  if (response.status === 404) throw new CatalogNotFoundError('찾는 정보가 없어요.')
  return parseCatalogDetail(await readJson(response, FAILED))
}

export async function fetchRateOptions(kind: 'saving' | 'deposit', term: number, limit: number, signal?: AbortSignal): Promise<RateOption[]> {
  const params = new URLSearchParams({ kind, term: String(term), limit: String(limit) })
  const response = await authFetch(`/api/catalog/rate-options?${params}`, { signal })
  return parseRateOptions(await readJson(response, FAILED))
}

/** key가 바뀌면 (delay ms 뒤) 다시 불러온다. 이전 데이터는 새 응답이 올 때까지 유지한다. */
export function useCatalogRequest<T>(key: string, load: (signal: AbortSignal) => Promise<T>, delay = 0) {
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

export const errorText = (error: unknown) => (error instanceof Error && error.message ? error.message : FAILED)
