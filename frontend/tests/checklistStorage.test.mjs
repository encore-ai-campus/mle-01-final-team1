import { test } from 'node:test'
import assert from 'node:assert/strict'
import { LEGACY_CHECKLIST_KEY, checklistKey, dropLegacyChecklist, loadChecklist, saveChecklist } from '../src/data/checklistStorage.ts'

function memoryStorage(initial = {}) {
  const data = new Map(Object.entries(initial))
  return {
    getItem: (k) => (data.has(k) ? data.get(k) : null),
    setItem: (k, v) => { data.set(k, String(v)) },
    removeItem: (k) => { data.delete(k) },
    keys: () => [...data.keys()],
  }
}

const group = (id) => ({ id, title: id, infoId: id, deadline: '상시', items: [{ id: `${id}-1`, label: '서류', done: false, kind: '서류' }] })

test('new or logged-out users start with an empty checklist, not sample items', () => {
  const storage = memoryStorage()
  assert.deepEqual(loadChecklist(storage, 'user-a'), [])
  assert.deepEqual(loadChecklist(storage, null), [])
})

test('each account reads only its own checklist', () => {
  const storage = memoryStorage()
  saveChecklist(storage, 'user-a', [group('a')])
  saveChecklist(storage, 'user-b', [group('b')])
  assert.deepEqual(loadChecklist(storage, 'user-a').map((g) => g.id), ['a'])
  assert.deepEqual(loadChecklist(storage, 'user-b').map((g) => g.id), ['b'])
  assert.deepEqual(storage.keys().sort(), [checklistKey('user-a'), checklistKey('user-b')].sort())
})

test('broken or unexpected stored values fall back to an empty list', () => {
  assert.deepEqual(loadChecklist(memoryStorage({ [checklistKey('u')]: '{not json' }), 'u'), [])
  assert.deepEqual(loadChecklist(memoryStorage({ [checklistKey('u')]: '{"id":"x"}' }), 'u'), [])
  assert.deepEqual(loadChecklist(memoryStorage({ [checklistKey('u')]: '[{"id":"x"},null,' + JSON.stringify(group('ok')) + ']' }), 'u').map((g) => g.id), ['ok'])
})

test('the old shared checklist slot is removed, not copied to an account', () => {
  const storage = memoryStorage({ [LEGACY_CHECKLIST_KEY]: JSON.stringify([group('shared')]) })
  dropLegacyChecklist(storage)
  assert.equal(storage.getItem(LEGACY_CHECKLIST_KEY), null)
  assert.deepEqual(loadChecklist(storage, 'user-a'), [])
})
