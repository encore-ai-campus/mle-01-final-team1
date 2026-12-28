import { authFetch, readJson } from './authFetch'
import { requestChatStream, type ProgressListener } from './chatStream'
export type ConsultationStatus = 'completed' | 'partial' | 'waiting_for_user' | 'failed'
export type Scalar = string | number | boolean
export type Answers = Record<string, Record<string, Scalar>>
export type Question = { id: string; question: string; target: string; scenario_id?: string | null; scenario_label?: string | null; fields: string[]; partial_values?: Record<string, Scalar>; field_specs?: { key: string; label: string; kind: string; choices?: { value: string; label: string }[] }[] }
export type Change = { change_id: string; field: string; value: unknown; expected_version: number | null; supported: boolean }
export type RegistrationSuggestion = { change_id: string; suggestion_ref: string; field: 'holdings' | 'liabilities' | 'policy_benefits'; operation: 'create'; proposed_value: Record<string, unknown>; expected_version: number; status: 'suggested'; blocking: false; missing_fields?: string[]; catalog_link_status?: string }
export type InputConfirmation = {
  type: 'consultation_inputs'
  fields: Record<string, string | number>
  labels: Record<string, string>
  profile_candidates?: ConfirmationField[]
  consultation_only?: ConfirmationField[]
  save_consent_required?: boolean
}
export type ConfirmationField = {
  field: string
  value: string | number
  label: string
  db_field: boolean
  db_path?: string | null
  expected_value?: string | number | null
  approval_supported: boolean
  reason: string
}
export type ProductFactRateField = 'base_rate' | 'max_rate' | 'min_rate' | 'average_rate'
export type ProductFactCard = {
  product_id: string
  source_task_id: string
  scenario_id: string | null
  name: string
  institution_name: string
  rate_options: {
    rate_option_id: string
    disclosure_month: string
    term_months?: number
    rate_type?: string
    saving_type?: string
    repayment_type?: string
    rates: Partial<Record<ProductFactRateField, number>>
    rate_bases?: Partial<Record<ProductFactRateField, string>>
    average_rate_status?: 'not_provided'
  }[]
  details: { field: string; value: string | number }[]
}
export type IncomeBasis = 'net' | 'gross' | 'skip'
export type ProfileSaveOffer = {
  change_id: string
  fields: { field: string; label: string; value: Scalar; current_value: Scalar | null }[]
  reported_monthly_income_krw?: number
  current_monthly_net_income_krw?: number | null
  current_annual_gross_income_krw?: number | null
}
export type ConsultationResponse = {
  schema_version: string
  answer: string
  summary?: string
  sections?: { title: string; body: string; [key: string]: unknown }[]
  warnings?: string[]
  candidate_cards: unknown[]
  product_fact_cards?: ProductFactCard[]
  comparisons: unknown[]
  dashboard: unknown
  questions?: Question[]
  objective_coverage?: unknown
  profile_registration_suggestions?: RegistrationSuggestion[]
  input_confirmation?: InputConfirmation
  consultation_summary?: {
    field: string
    label: string
    value: Scalar
  }[]
  profile_save?: ProfileSaveOffer
  profile_saved?: boolean
  profile_save_unavailable?: boolean
}
export type ExecutionReport = { route: string; route_reason: string; llm_calls: number; max_llm_calls: number; elapsed_ms: number; budget_error: string | null; events: { name: string; elapsed_ms: number; status: string }[]; tasks?: { task_id: string; agent: string; scenario_id?: string | null; status: string; depends_on: string[]; candidate_scope?: { template_task_id: string; source_task_id: string; source_run_id: string; plan_revision: number; candidate_id: string; rate_option_id: string | null } | null }[] }
export type ChatResponse = { consultation_id: string | null; status: ConsultationStatus; error_code: string | null; response: ConsultationResponse; final_advice: unknown; post_response: unknown; pending_input: Question[]; basic_profile_changes: Change[]; financial_profile_changes: Change[]; profile_registration_suggestions?: RegistrationSuggestion[]; execution: ExecutionReport }
const read = (response: Response) => readJson(response, '요청을 처리하지 못했습니다.')
export async function chatApi(
  message: string,
  consultationId: string | null = null,
  signal?: AbortSignal,
  answers?: Answers,
  clarificationReply = false,
  confirmationAction?: 'confirm' | 'consult_only',
  onProgress?: ProgressListener,
  incomeBasis?: 'net' | 'gross',
): Promise<ChatResponse> {
  const init: RequestInit = {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      message,
      ...(consultationId ? { consultation_id: consultationId } : {}),
      ...(answers ? { answers } : {}),
      ...(clarificationReply ? { clarification_reply: true } : {}),
      ...(confirmationAction ? { confirmation_action: confirmationAction } : {}),
      ...(incomeBasis ? { income_basis: incomeBasis } : {}),
    }),
    signal,
  }
  const data = (onProgress
    ? await requestChatStream(authFetch, init, onProgress, read)
    : await read(await authFetch('/api/chat', init))) as ChatResponse | null

  if (
    !data ||
    !['completed', 'partial', 'waiting_for_user', 'failed'].includes(data.status) ||
    typeof data.response?.answer !== 'string' ||
    !data.response.answer.trim()
  ) {
    throw new Error(
      '상담 응답 형식이 올바르지 않습니다. 백엔드와 프론트 버전을 확인해 주세요.',
    )
  }

  return data as ChatResponse
}
export async function approveChatChange(
  consultationId: string,
  changeId: string,
  action: 'approve' | 'reject',
  incomeBasis?: IncomeBasis,
  annualGrossIncome?: number,
) {
  const data = await read(await authFetch('/api/chat/approval', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      consultation_id: consultationId,
      change_id: changeId,
      action,
      income_basis: incomeBasis,
      annual_gross_income_krw: annualGrossIncome,
    }),
  }))
  if (data.change_id!==changeId || data.status!==(action==='approve'?'approved':'rejected')) throw new Error('승인 상태를 확인하지 못했습니다.')
  return data as {change_id:string;status:'approved'|'rejected';new_version?:number}
}
export async function profileMeApi(signal?:AbortSignal):Promise<Record<string,unknown>> {
  return read(await authFetch('/api/profile/me',{signal}))
}
