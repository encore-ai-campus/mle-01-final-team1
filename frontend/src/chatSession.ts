// Keeps the active consultation while route changes unmount the chat screen.
// This is memory only; refreshing the page starts a fresh chat.
export type ChatSessionSnapshot<T> = {
  userId: string
  messages: T[]
  input: string
  consultationId: string | null
  handled: Record<string, string>
  incomeBasis: 'net' | 'gross' | ''
}

let snapshot: ChatSessionSnapshot<unknown> | null = null

export function getChatSession<T>(userId: string | null | undefined): ChatSessionSnapshot<T> | null {
  return userId && snapshot?.userId === userId ? snapshot as ChatSessionSnapshot<T> : null
}

export function saveChatSession<T>(next: ChatSessionSnapshot<T>) {
  snapshot = next
}

export function clearChatSession() {
  snapshot = null
}

export function hasChatSession(userId: string | null | undefined) {
  return Boolean(getChatSession(userId)?.messages.length)
}
