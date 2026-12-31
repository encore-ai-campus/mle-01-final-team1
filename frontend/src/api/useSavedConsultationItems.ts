import { useCallback, useEffect, useRef, useState } from 'react'
import { getSavedConsultationItems, type SavedItem } from './savedConsultations'
import {
  adoptSavedItem,
  applySavedItemsFailure,
  applySavedItemsResponse,
  canApplySavedItemsEvent,
  initialSavedItemsState,
  startSavedItemsLoad,
  type SavedItemsState,
} from './savedItemsState'

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : '저장된 상담 계획을 조회하지 못했습니다.'
}

export function useSavedConsultationItems({ enabled, userId }: { enabled: boolean; userId: string | null }) {
  const [state, setState] = useState<SavedItemsState>(() => initialSavedItemsState(userId))
  const stateRef = useRef(state)
  const requestId = useRef(0)
  const controller = useRef<AbortController | null>(null)
  const stateOwnerId = useRef<string | null | undefined>(state.ownerId)
  const currentUserId = useRef(userId)
  currentUserId.current = userId

  const commit = useCallback((next: SavedItemsState) => {
    stateRef.current = next
    stateOwnerId.current = next.ownerId
    setState(next)
  }, [])

  const load = useCallback((preservePending = true) => {
    if (!userId) {
      commit(initialSavedItemsState(null))
      return
    }
    controller.current?.abort()
    const nextController = new AbortController()
    controller.current = nextController
    const nextRequestId = ++requestId.current
    const started = startSavedItemsLoad(stateRef.current, userId, nextRequestId, preservePending)
    commit(started.state)

    void getSavedConsultationItems(nextController.signal)
      .then(items => {
        if (nextController.signal.aborted) return
        const next = applySavedItemsResponse(
          stateRef.current,
          started.request,
          { requestId: requestId.current, userId: currentUserId.current, stateOwnerId: stateOwnerId.current },
          items,
        )
        if (next) commit(next)
      })
      .catch(error => {
        if (nextController.signal.aborted) return
        const next = applySavedItemsFailure(
          stateRef.current,
          started.request,
          { requestId: requestId.current, userId: currentUserId.current, stateOwnerId: stateOwnerId.current },
          errorMessage(error),
        )
        if (next) commit(next)
      })
  }, [commit, userId])

  const adopt = useCallback((item: SavedItem, sourceUserId: string | null | undefined = userId) => {
    const current = currentUserId.current
    if (!current || !canApplySavedItemsEvent(sourceUserId, current)) return
    commit(adoptSavedItem(stateRef.current, item, current, sourceUserId))
  }, [commit, userId])

  useEffect(() => {
    controller.current?.abort()
    ++requestId.current
    if (!enabled || !userId) {
      controller.current = null
      commit(initialSavedItemsState(userId))
      return
    }
    load()
    return () => {
      controller.current?.abort()
      ++requestId.current
    }
  }, [commit, enabled, userId, load])

  useEffect(() => {
    const handleChanged = (event: Event) => {
      if (!enabled || !userId) return
      const detail = (event as CustomEvent<{ item?: SavedItem; userId?: string | null }>).detail
      if (detail?.item && canApplySavedItemsEvent(detail.userId, currentUserId.current)) adopt(detail.item, detail.userId)
      else load(false)
    }
    window.addEventListener('finpath:saved-items-changed', handleChanged)
    return () => window.removeEventListener('finpath:saved-items-changed', handleChanged)
  }, [adopt, enabled, load, userId])

  return { state, stateForCurrentUser: state.ownerId === currentUserId.current, retry: load, adopt }
}
