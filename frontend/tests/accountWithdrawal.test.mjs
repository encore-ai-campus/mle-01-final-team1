import { test } from 'node:test'
import assert from 'node:assert/strict'
import { deleteAccountApi } from '../src/api/auth.ts'
import { checklistKey, clearChecklist, saveChecklist } from '../src/data/checklistStorage.ts'

function memoryStorage(initial = {}) {
  const data = new Map(Object.entries(initial))
  return {
    getItem: (key) => data.get(key) ?? null,
    setItem: (key, value) => data.set(key, String(value)),
    removeItem: (key) => data.delete(key),
    keys: () => [...data.keys()],
  }
}

test('deleteAccountApi sends only the current password and accepts 204', async () => {
  globalThis.sessionStorage = memoryStorage({ 'finpath:access_token': 'token-a' })
  const calls = []
  globalThis.fetch = async (url, options) => {
    calls.push({ url, options })
    return new Response(null, { status: 204 })
  }

  await deleteAccountApi('Test1234!')

  assert.equal(calls[0].url, '/api/users/me')
  assert.equal(calls[0].options.method, 'DELETE')
  assert.equal(calls[0].options.headers.get('Authorization'), 'Bearer token-a')
  assert.equal(calls[0].options.headers.get('Content-Type'), 'application/json')
  assert.equal(calls[0].options.body, JSON.stringify({ password: 'Test1234!' }))
})

test('deleteAccountApi preserves an error response for the dialog', async () => {
  globalThis.sessionStorage = memoryStorage({ 'finpath:access_token': 'token-a' })
  globalThis.fetch = async () => new Response(JSON.stringify({ detail: '현재 비밀번호가 올바르지 않습니다.' }), {
    status: 403,
    headers: { 'Content-Type': 'application/json' },
  })

  await assert.rejects(
    () => deleteAccountApi('Wrong1234!'),
    /현재 비밀번호가 올바르지 않습니다/,
  )
  assert.equal(globalThis.sessionStorage.getItem('finpath:access_token'), 'token-a')
})

test('clearChecklist removes only the deleted account checklist', () => {
  const storage = memoryStorage()
  saveChecklist(storage, 'user-a', [])
  saveChecklist(storage, 'user-b', [])

  clearChecklist(storage, 'user-a')

  assert.equal(storage.getItem(checklistKey('user-a')), null)
  assert.notEqual(storage.getItem(checklistKey('user-b')), null)
})
