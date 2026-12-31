import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  adoptSavedItem,
  applySavedItemsFailure,
  applySavedItemsResponse,
  canApplySavedItemsEvent,
  canApplySavedItemsResponse,
  initialSavedItemsState,
  savedItemsConnection,
  startSavedItemsLoad,
} from '../src/api/savedItemsState.ts'

const plan = { id: 'plan-1', status: 'planned', plan: { calculation_id: 'calc-1' } }
const planA = { id: 'plan-a', status: 'planned', plan: { calculation_id: 'calc-a' } }
const planB = { id: 'plan-b', status: 'planned', plan: { calculation_id: 'calc-b' } }

test('does not report a missing plan before saved-items lookup completes', () => {
  assert.deepEqual(savedItemsConnection({ status: 'idle', items: [] }, 'plan-1'), { kind: 'loading' })
  assert.deepEqual(savedItemsConnection({ status: 'loading', items: [] }, 'plan-1'), { kind: 'loading' })
})

test('distinguishes connected, missing, and failed saved-items states', () => {
  assert.deepEqual(savedItemsConnection({ status: 'success', items: [plan] }, 'plan-1'), { kind: 'connected', item: plan })
  assert.deepEqual(savedItemsConnection({ status: 'success', items: [] }, 'plan-1'), { kind: 'missing' })
  assert.deepEqual(savedItemsConnection({ status: 'error', items: [], error: '조회 실패' }, 'plan-1'), { kind: 'error', message: '조회 실패' })
})

test('rejects responses from stale requests and previous users', () => {
  assert.equal(canApplySavedItemsResponse({ requestId: 1, expectedUserId: 'user-a', aborted: false }, { requestId: 2, userId: 'user-a', stateOwnerId: 'user-a' }), false)
  assert.equal(canApplySavedItemsResponse({ requestId: 2, expectedUserId: 'user-a', aborted: false }, { requestId: 2, userId: 'user-b', stateOwnerId: 'user-a' }), false)
  assert.equal(canApplySavedItemsResponse({ requestId: 2, expectedUserId: 'user-a', aborted: false }, { requestId: 2, userId: 'user-a', stateOwnerId: 'user-b' }), false)
  assert.equal(canApplySavedItemsResponse({ requestId: 2, expectedUserId: 'user-a', aborted: true }, { requestId: 2, userId: 'user-a', stateOwnerId: 'user-a' }), false)
  assert.equal(canApplySavedItemsResponse({ requestId: 2, expectedUserId: 'user-a', aborted: false }, { requestId: 2, userId: 'user-a', stateOwnerId: 'user-a' }), true)
})

test('clears user A items when user B starts loading and ignores A late GET/POST results', () => {
  const a = startSavedItemsLoad({ ...initialSavedItemsState('user-a'), items: [planA] }, 'user-a', 1)
  const b = startSavedItemsLoad(a.state, 'user-b', 2)
  assert.deepEqual(b.state.items, [])
  assert.equal(b.state.ownerId, 'user-b')
  assert.equal(applySavedItemsResponse(b.state, a.request, { requestId: 2, userId: 'user-b', stateOwnerId: 'user-b' }, [planA]), null)
  const afterBEvent = adoptSavedItem(b.state, planB, 'user-b')
  const bResolved = applySavedItemsResponse(afterBEvent, b.request, { requestId: 2, userId: 'user-b', stateOwnerId: 'user-b' }, [planB])
  assert.deepEqual(bResolved.items.map(item => item.id), ['plan-b'])
  assert.equal(canApplySavedItemsEvent('user-a', 'user-b'), false)
  const lateA = adoptSavedItem(afterBEvent, planA, 'user-b', 'user-a')
  assert.deepEqual(lateA.items.map(item => item.id), ['plan-b'])
  assert.equal(lateA.ownerId, 'user-b')
})

test('preserves existing plans when a new plan is adopted during a full-list GET', () => {
  const start = startSavedItemsLoad({ ...initialSavedItemsState('user-a'), items: [planA] }, 'user-a', 3)
  const optimistic = adoptSavedItem(start.state, planB, 'user-a')
  const duplicated = adoptSavedItem(optimistic, planB, 'user-a')
  assert.deepEqual(duplicated.items.map(item => item.id).sort(), ['plan-a', 'plan-b'])
  const resolved = applySavedItemsResponse(optimistic, start.request, { requestId: 3, userId: 'user-a', stateOwnerId: 'user-a' }, [planA])
  assert.deepEqual(resolved.items.map(item => item.id).sort(), ['plan-a', 'plan-b'])
  assert.deepEqual(adoptSavedItem(resolved, planB, 'user-a').items.map(item => item.id).sort(), ['plan-a', 'plan-b'])
})

test('retries a failed GET and accepts the successful response', () => {
  const first = startSavedItemsLoad(initialSavedItemsState('user-a'), 'user-a', 4)
  const failed = applySavedItemsFailure(first.state, first.request, { requestId: 4, userId: 'user-a', stateOwnerId: 'user-a' }, 'GET failed')
  assert.equal(failed.status, 'error')
  const retry = startSavedItemsLoad(failed, 'user-a', 5)
  assert.equal(retry.state.status, 'loading')
  const recovered = applySavedItemsResponse(retry.state, retry.request, { requestId: 5, userId: 'user-a', stateOwnerId: 'user-a' }, [plan])
  assert.equal(savedItemsConnection(recovered, 'plan-1').kind, 'connected')
})

test('shows a newly saved plan for the first goal before the follow-up GET completes', () => {
  const state = adoptSavedItem(initialSavedItemsState('user-a'), plan, 'user-a')
  assert.equal(savedItemsConnection(state, 'plan-1').kind, 'connected')
})
