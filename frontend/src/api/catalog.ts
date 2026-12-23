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

export const errorText = (error: unknown) => (error instanceof Error && error.message ? error.message : FAILED)
