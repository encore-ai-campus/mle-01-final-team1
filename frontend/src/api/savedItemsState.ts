import type { SavedItem } from './savedConsultations'

export type SavedItemsStatus = 'idle' | 'loading' | 'success' | 'error'
export type SavedItemsState = {
  status: SavedItemsStatus
  items: SavedItem[]
  error?: string
  ownerId?: string | null
  pendingItems?: SavedItem[]
}

export type SavedItemsRequest = { requestId: number; expectedUserId: string | null }

export type SavedItemsConnection =
  | { kind: 'loading' }
  | { kind: 'connected'; item: SavedItem }
  | { kind: 'missing' }
  | { kind: 'error'; message: string }

export function savedItemsConnection(state: SavedItemsState, planRef: string): SavedItemsConnection {
  if (state.status === 'idle' || state.status === 'loading') return { kind: 'loading' }
  if (state.status === 'error') return { kind: 'error', message: state.error ?? '저장된 상담 계획을 조회하지 못했습니다.' }
  const item = state.items.find(candidate => candidate.id === planRef && candidate.status === 'planned' && Boolean(candidate.plan))
  return item ? { kind: 'connected', item } : { kind: 'missing' }
}

export function initialSavedItemsState(ownerId: string | null): SavedItemsState {
  return { status: 'idle', items: [], ownerId, pendingItems: [] }
}

export function startSavedItemsLoad(state: SavedItemsState, userId: string, requestId: number, preservePending = true): { state: SavedItemsState; request: SavedItemsRequest } {
  const sameOwner = state.ownerId === userId
  return {
    request: { requestId, expectedUserId: userId },
    state: {
      status: 'loading',
      items: sameOwner ? state.items : [],
      ownerId: userId,
      pendingItems: sameOwner && preservePending ? (state.pendingItems ?? []) : [],
    },
  }
}

function uniqueItems(items: SavedItem[]): SavedItem[] {
  const seen = new Set<string>()
  return items.filter(item => {
    if (seen.has(item.id)) return false
    seen.add(item.id)
    return true
  })
}

export function adoptSavedItem(state: SavedItemsState, item: SavedItem, userId: string, sourceUserId: string | null | undefined = userId): SavedItemsState {
  if (sourceUserId !== userId) return state
  const sameOwner = state.ownerId === userId
  const items = sameOwner ? state.items : []
  const pendingItems = sameOwner ? (state.pendingItems ?? []) : []
  return {
    status: 'success',
    items: uniqueItems([item, ...items]),
    ownerId: userId,
    pendingItems: uniqueItems([item, ...pendingItems]),
  }
}

export function applySavedItemsResponse(
  state: SavedItemsState,
  response: SavedItemsRequest,
  current: { requestId: number; userId: string | null; stateOwnerId: string | null | undefined },
  items: SavedItem[],
): SavedItemsState | null {
  if (!canApplySavedItemsResponse({ ...response, aborted: false }, current)) return null
  return {
    status: 'success',
    items: uniqueItems([...items, ...(state.pendingItems ?? [])]),
    ownerId: current.userId,
    pendingItems: [],
  }
}

export function applySavedItemsFailure(
  state: SavedItemsState,
  response: SavedItemsRequest,
  current: { requestId: number; userId: string | null; stateOwnerId: string | null | undefined },
  error: string,
): SavedItemsState | null {
  if (!canApplySavedItemsResponse({ ...response, aborted: false }, current)) return null
  return { ...state, status: 'error', error, ownerId: current.userId }
}

export function canApplySavedItemsEvent(eventUserId: string | null | undefined, currentUserId: string | null): boolean {
  return Boolean(currentUserId) && eventUserId === currentUserId
}

export function canApplySavedItemsResponse(
  response: { requestId: number; expectedUserId: string | null; aborted: boolean },
  current: { requestId: number; userId: string | null; stateOwnerId?: string | null },
): boolean {
  return !response.aborted
    && response.requestId === current.requestId
    && response.expectedUserId === current.userId
    && current.stateOwnerId === current.userId
}
