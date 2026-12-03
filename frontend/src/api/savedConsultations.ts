import { authFetch } from './authFetch'

export type SavedKind = 'interested' | 'planned'
export type SavedAction = { save_ref: string; candidate_key: string; plan_options: { calculation_id: string; label: string | null }[] }
export type SavedItem = {
  id: string; status: SavedKind; created_at: string; advice_ref: string
  candidate: { name: string; institution_name?: string | null; agent: string; category?: string | null; as_of?: string | null }
  plan?: { calculation_id: string; tool: string; label?: string | null; as_of?: string | null; inputs: Record<string, unknown>; metrics: Record<string, unknown>[]; assumptions: string[]; warnings: string[] }
}
async function read(r: Response) {
  const data = await r.json().catch(() => null)
  if (!r.ok) throw new Error(typeof data?.detail === 'string' ? data.detail : '저장 요청을 처리하지 못했습니다.')
  if (!data || typeof data !== 'object') throw new Error('기억 저장소 응답 형식을 확인해 주세요.')
  return data
}
export async function saveConsultationItem(consultationId: string, saveRef: string, kind: SavedKind, calculationId?: string): Promise<SavedItem> {
  const data = await read(await authFetch('/api/chat/saved-items', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({consultation_id:consultationId,save_ref:saveRef,kind,...(calculationId?{calculation_id:calculationId}:{})})}))
  if (!data.item?.id || data.item.status!==kind) throw new Error('저장 결과를 확인하지 못했습니다.')
  window.dispatchEvent(new Event('finpath:saved-items-changed'))
  return data.item as SavedItem
}
export async function getSavedConsultationItems(signal?: AbortSignal): Promise<SavedItem[]> {
  const data=await read(await authFetch('/api/chat/saved-items',{signal}))
  if(!Array.isArray(data.items)) throw new Error('저장 항목 조회 실패')
  return data.items
}
export async function removeSavedConsultationItem(id:string):Promise<void> {
  const data=await read(await authFetch('/api/chat/saved-items/remove',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id})}))
  if(data.status!=='removed') throw new Error('삭제 결과를 확인하지 못했습니다.')
  window.dispatchEvent(new Event('finpath:saved-items-changed'))
}
