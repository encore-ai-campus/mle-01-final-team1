import { parseProgress, type ProgressEvent } from './chatProgress'

// The POST stream uses the existing bearer-authenticated fetch, not EventSource.
// Automatic reconnect/retry after acceptance could duplicate a consultation or profile save.
export type ProgressListener = (event: ProgressEvent) => void
const MAX_EVENT_CHARS = 16 * 1024 * 1024
const interrupted = () => new Error('상담 응답 연결이 끊겼습니다. 서버에서 상담이 완료되었을 수 있습니다. 결과를 확인한 후 다시 시도해 주세요.')

function detailMessage(value: unknown, fallback: string) {
  if (typeof value === 'string' && value.trim()) return value
  if (value && typeof value === 'object' && 'message' in value && typeof value.message === 'string') return value.message
  return fallback
}

export async function readChatStream(response: Response, onProgress: ProgressListener, signal?: AbortSignal): Promise<unknown> {
  if (!response.ok || !/^text\/event-stream(?:\s*;|$)/i.test(response.headers.get('content-type') || '') || !response.body) {
    throw new Error('실시간 상담 응답 형식이 올바르지 않습니다. 백엔드 버전을 확인해 주세요.')
  }
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let event = ''
  let dataLines: string[] = []
  let eventChars = 0
  let result: { value: unknown } | undefined
  // Parse full lines; CRLF can itself be split across arbitrary network chunks.
  const line = (raw: string) => {
    if (raw === '') {
      const type = event || 'message'
      const data = dataLines.join('\n')
      event = ''; dataLines = []; eventChars = 0
      if (!data) return
      let payload: unknown
      try { payload = JSON.parse(data) } catch {
        if (type === 'result' || type === 'error') throw new Error('상담 응답 형식이 올바르지 않습니다.')
        return
      }
      if (type === 'result') { result = { value: payload }; return }
      if (type === 'error') {
        const detail = payload && typeof payload === 'object' && 'detail' in payload ? payload.detail : null
        throw new Error(detailMessage(detail, '상담 요청을 처리하지 못했습니다.'))
      }
      const progress = parseProgress(type, payload)
      if (progress) onProgress(progress)
      return
    }
    if (raw.startsWith(':')) return
    const colon = raw.indexOf(':')
    const field = colon < 0 ? raw : raw.slice(0, colon)
    const value = colon < 0 ? '' : raw.slice(colon + 1).replace(/^ /, '')
    if (field === 'event') event = value
    if (field === 'data') { eventChars += value.length + 1; if (eventChars > MAX_EVENT_CHARS) throw new Error('상담 응답 크기가 너무 큽니다.'); dataLines.push(value) }
  }
  const consume = (chunk: string, eof = false) => {
    buffer += chunk
    let offset = 0
    while (!result) {
      const match = /[\r\n]/.exec(buffer.slice(offset))
      if (!match) break
      const end = offset + match.index
      if (!eof && buffer[end] === '\r' && end + 1 === buffer.length) break
      const advance = buffer[end] === '\r' && buffer[end + 1] === '\n' ? 2 : 1
      line(buffer.slice(offset, end))
      offset = end + advance
    }
    buffer = buffer.slice(offset)
    if (buffer.length + eventChars > MAX_EVENT_CHARS) throw new Error('상담 응답 크기가 너무 큽니다.')
  }
  const abort = () => { void reader.cancel().catch(() => undefined) }
  signal?.addEventListener('abort', abort, { once: true })
  try {
    signal?.throwIfAborted()
    while (!result) {
      let part: ReadableStreamReadResult<Uint8Array>
      try { part = await reader.read() } catch (error) {
        if (signal?.aborted) throw error
        throw interrupted()
      }
      signal?.throwIfAborted()
      if (part.done) { consume(decoder.decode(), true); break }
      consume(decoder.decode(part.value, { stream: true }))
    }
    if (!result) throw interrupted()
    return result.value
  } finally {
    signal?.removeEventListener('abort', abort)
    // Never leave the stream locked, even on error or explicit stop.
    void reader.cancel().catch(() => undefined)
    reader.releaseLock()
  }
}

// Fall back only for an explicitly missing/unsupported route, before any SSE was accepted.
export async function requestChatStream(fetcher: (url: string, init: RequestInit) => Promise<Response>, init: RequestInit, onProgress: ProgressListener, readJson: (response: Response) => Promise<unknown>): Promise<unknown> {
  const response = await fetcher('/api/chat/stream', init)
  if (response.status === 404 || response.status === 405) {
    void response.body?.cancel().catch(() => undefined)
    return readJson(await fetcher('/api/chat', init))
  }
  if (!response.ok) return readJson(response)
  return readChatStream(response, onProgress, init.signal || undefined)
}
