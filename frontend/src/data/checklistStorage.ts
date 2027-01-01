// 체크리스트 진행 상태는 아직 서버에 저장하지 않는다. 이 브라우저 안에서 계정별 칸에만 보관한다.
import type { ChecklistGroup } from './mock'

export const CHECKLIST_KEY_PREFIX = 'finpath:checklist.v3:'
// 계정 구분 없이 쓰던 예전 칸. 누구 것인지 알 수 없어 옮기지 않고 지운다.
export const LEGACY_CHECKLIST_KEY = 'finpath:checklist.v2'

type StorageLike = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>

export const checklistKey = (userId: string) => CHECKLIST_KEY_PREFIX + userId

export function loadChecklist(storage: StorageLike, userId: string | null | undefined): ChecklistGroup[] {
  if (!userId) return []
  try {
    const parsed: unknown = JSON.parse(storage.getItem(checklistKey(userId)) ?? '[]')
    return Array.isArray(parsed) ? parsed.filter((g) => g && typeof g === 'object' && typeof g.id === 'string' && Array.isArray(g.items)) : []
  } catch {
    return []
  }
}

export function saveChecklist(storage: StorageLike, userId: string, groups: ChecklistGroup[]) {
  try { storage.setItem(checklistKey(userId), JSON.stringify(groups)) } catch { /* 저장 공간 부족 등은 무시 */ }
}

export function clearChecklist(storage: StorageLike, userId: string | null | undefined) {
  if (!userId) return
  try { storage.removeItem(checklistKey(userId)) } catch { /* ignore */ }
}

export function dropLegacyChecklist(storage: StorageLike) {
  try { storage.removeItem(LEGACY_CHECKLIST_KEY) } catch { /* ignore */ }
}
