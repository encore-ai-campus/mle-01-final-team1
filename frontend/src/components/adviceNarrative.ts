/** Display projection only. Never rank candidates or recalculate amounts. */
export type NarrativeSection = { title: string; body: string }
export type NarrativeView = {
  lead: string
  sections: NarrativeSection[]
  warnings: string[]
  extras: string[]
  structured: boolean
}
type Obj = Record<string, unknown>
const obj = (v: unknown): Obj | null => v !== null && typeof v === 'object' && !Array.isArray(v) ? v as Obj : null
const string = (v: unknown): string => typeof v === 'string' ? v : ''
const unique = (xs: string[]): string[] => [...new Set(xs)]

/** Return the legacy answer unchanged if its structure cannot be accounted for. */
export function adviceNarrative(response: unknown, coveredPolicyLinks: readonly string[] = []): NarrativeView {
  const r = obj(response) ?? {}
  const answer = string(r.answer)
  const lead = string(r.summary)
  const fallback = (): NarrativeView => ({ lead: answer || lead, sections: [], warnings: [], extras: [], structured: false })
  if (!lead.trim()) return fallback()
  if (r.sections !== undefined && !Array.isArray(r.sections)) return fallback()
  const rawSections: Obj[] = []
  for (const value of (r.sections ?? []) as unknown[]) {
    const section = obj(value)
    if (!section || typeof section.title !== 'string' || typeof section.body !== 'string') return fallback()
    rawSections.push(section)
  }
  if (r.warnings !== undefined && (!Array.isArray(r.warnings) || r.warnings.some(w => typeof w !== 'string'))) return fallback()
  const warnings = unique(((r.warnings ?? []) as string[]).filter(w => w.trim()))
  // This is the exact legacy renderer contract, not a heuristic sentence parser.
  const prefix = [lead, ...rawSections.map(s => `${s.title}\n${s.body}`)].join('\n\n')
  if (answer && answer !== prefix && !answer.startsWith(prefix + '\n\n')) return fallback()
  const tail = answer && answer !== prefix ? answer.slice(prefix.length + 2) : ''
  const extras: string[] = []
  const covered = new Set(coveredPolicyLinks)
  // Extract only a warning block whose complete lines match declared warnings.
  // Unknown suffixes, multiline warnings and old response variations stay visible.
  for (const block of tail ? tail.split('\n\n') : []) {
    if (warnings.includes(block)) continue
    if (block.startsWith('주의사항\n')) {
      const lines = block.slice('주의사항\n'.length).split('\n')
      if (lines.every(line => line.startsWith('- ') && warnings.includes(line.slice(2)))) continue
    }
    if (block.startsWith('정책 신청 링크\n')) {
      const lines = block.slice('정책 신청 링크\n'.length).split('\n')
      const remaining = lines.filter(line => !covered.has(line))
      if (remaining.length) extras.push(['정책 신청 링크', ...remaining].join('\n'))
      continue
    }
    if (block.trim()) extras.push(block)
  }
  // Exact JSON identity only. Same title or same amount is NOT an identity.
  // Never collapse an independently sourced section or comparison.
  let previousKey: string | undefined
  const sections: NarrativeSection[] = []
  for (const s of rawSections) {
    const key = JSON.stringify(s)
    if (!('comparison' in s) && previousKey === key) continue
    previousKey = 'comparison' in s ? undefined : key
    sections.push({ title: s.title as string, body: s.body as string })
  }
  return { lead, sections, warnings, extras, structured: true }
}

/** Warnings are shown prominently once; only identical assumptions are hidden. */
export function separateCalculationNotes(assumptions: string[], warnings: string[]) {
  const visibleWarnings = unique(warnings.filter(w => w.trim()))
  const warningSet = new Set(visibleWarnings)
  return { assumptions: unique(assumptions.filter(a => a.trim() && !warningSet.has(a))), warnings: visibleWarnings }
}
