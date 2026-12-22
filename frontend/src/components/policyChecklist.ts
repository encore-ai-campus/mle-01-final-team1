import type { ChecklistGroup } from '../data/mock'
import { obj, rows, safeUrl, str, policyCardDetails, type Obj } from './consultationView'

export function policyChecklistGroup(card: Obj): ChecklistGroup | null {
  if (card.agent !== 'policy') return null
  const candidateId = str(obj(card.ref).candidate_id)
  const title = str(card.name).trim()
  if (!candidateId || !title) return null

  const policy = policyCardDetails(card)
  const conditions = rows(obj(card.condition_assessment).conditions)
  const items: ChecklistGroup['items'] = []
  const id = `consultation-policy:${candidateId}`
  const add = (label: string, kind: '자격' | '서류' | '절차', detail?: string) => {
    if (label && !items.some(item => item.label === label)) {
      items.push({ id: `${id}:${items.length + 1}`, label, detail, kind, done: false })
    }
  }

  for (const condition of conditions) {
    const status = str(condition.status)
    const name = str(condition.label) || str(condition.field)
    const source = str(condition.source_text).trim()
    if (status === 'not_satisfied') continue
    if (status === 'no_restriction') continue
    if (/^제한\s*없음$/.test(source)) continue
    if (source && !['Y', 'N'].includes(source)) {
      const short = source.length <= 100 ? source : `${source.slice(0, 85).trimEnd()}…`
      // 짧은 값(예: '서울')은 항목 이름을 붙여야 무엇을 확인하는지 보인다
      const text = name && source.length <= 20 && !source.includes(name) ? `${name} ${short}` : short
      add(`${text} 확인`, '자격', source.length > 100 ? source : undefined)
    }
    else if (['needs_check', 'ambiguous', 'source_unresolved', 'not_disclosed'].includes(status)) add(`${name}은 공식 공고에서 확인`, '자격')
  }
  if (!items.some(item => item.kind === '자격')) add('신청 자격과 거주 지역 적용 여부를 공식 공고에서 확인', '자격')
  add('제출서류를 공식 공고에서 확인', '서류')
  // 신청 방법이 'A→B→C' 처럼 단계로 적혀 있으면 단계별 항목으로 잘라 넣는다(최대 5단계, 나머지는 상세로).
  const steps = policy.applicationMethod.split(/\s*(?:→|->|⇒|>)\s*/).map(step => step.trim()).filter(Boolean)
  if (steps.length >= 2 && steps.every(step => step.length <= 40)) {
    steps.slice(0, 5).forEach((step, index) => add(`${index + 1}단계 ${step}`, '절차'))
    if (steps.length > 5) add(`이후 절차 ${steps.length - 5}단계 확인`, '절차', steps.slice(5).join(' → '))
  }
  else if (policy.applicationMethod) add('신청 방법 확인', '절차', policy.applicationMethod)
  else add('신청 방법을 공식 공고에서 확인', '절차')
  if (policy.applicationPeriod) add(`신청 기간 확인: ${policy.applicationPeriod}`, '절차')

  const deadline = str(obj(card.key_attributes).application_end_date)
  const url = safeUrl(card.application_url) || safeUrl(card.official_url) || policy.referenceUrls[0] || ''
  return { id, title, infoId: candidateId, deadline: /^\d{4}-\d{2}-\d{2}$/.test(deadline) ? deadline : '미확인', url, items }
}

// Previous browser-only groups stored the entire source text as a single row label.
// Keep item IDs and completion state while moving that text into expandable details.
export function tidyPolicyChecklist(groups: ChecklistGroup[]): ChecklistGroup[] {
  return groups.map(group => {
    if (!group.id.startsWith('consultation-policy:')) return group
    return { ...group, items: group.items.map(item => {
      if (item.detail) return item
      if (item.label.startsWith('신청 방법 확인: ')) return { ...item, label: '신청 방법 확인', detail: item.label.slice('신청 방법 확인: '.length) }
      const match = item.kind === '자격' && item.label.match(/^(.+?) 확인: (.+)$/s)
      if (!match) return item
      const source = match[2]
      const short = source.length <= 100 ? source : `${source.slice(0, 85).trimEnd()}…`
      return { ...item, label: `${short} 확인`, detail: source.length > 100 ? source : undefined }
    }) }
  })
}
