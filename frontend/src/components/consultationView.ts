// Pure display selectors. Never calculate financial values or merge scenarios.
export type Obj=Record<string,unknown>
export const obj=(v:unknown):Obj=>v!==null&&typeof v==='object'&&!Array.isArray(v)?v as Obj:{}
export const rows=(v:unknown):Obj[]=>Array.isArray(v)?v.filter(x=>x!==null&&typeof x==='object'&&!Array.isArray(x)) as Obj[]:[]
export const str=(v:unknown)=>typeof v==='string'?v:''
export const texts=(v:unknown):string[]=>Array.isArray(v)?v.filter((x):x is string=>typeof x==='string'&&!!x.trim()):[]

// Current acceptance is authoritative; older saved responses may omit this field.
export function reviewBlockedAgents(result: unknown): Set<string> {
  const state = obj(result)
  const blocked = new Set<string>()
  const rejected = new Set(['revise', 'failed', 'needs_check'])
  for (const row of rows(obj(state.execution).candidate_delivery)) {
    const agent = str(row.agent)
    const statuses = Object.prototype.hasOwnProperty.call(row, 'acceptance_status')
      ? [row.acceptance_status]
      : [row.evidence_status, row.reflection_status]
    if (agent && statuses.some(status => rejected.has(str(status)))) blocked.add(agent)
  }
  const response = obj(state.response)
  const coverage = obj(response.objective_coverage || obj(response.dashboard).objective_coverage)
  if (coverage.status === 'partial') {
    for (const row of rows(coverage.tasks)) {
      if (row.status !== 'covered' && str(row.agent)) blocked.add(str(row.agent))
    }
  }
  return blocked
}

export const names:Record<string,string>={deposit_total_krw:'전체 보유자금',net_interest_krw:'세후 예상 이자',net_maturity_krw:'세후 예상 만기금',tax_krw:'예상 세금',base_rate:'기본금리',max_rate:'최고금리',min_rate:'최저금리',average_rate:'평균금리',term_months:'기간',monthly_limit_krw:'월 납입한도',principal_limit_krw:'예치 한도',principal_krw:'원금',gross_interest_krw:'세전 이자',gross_maturity_krw:'세전 만기금',funding_gap_krw:'부족액',projected_goal_amount_krw:'예상 목표금액',monthly_contribution_krw:'월 납입액',monthly_budget_krw:'월 저축 예산',monthly_net_income_krw:'월 실수령액',annual_gross_income_krw:'세전 연소득',available_assets_krw:'가용 자산',emergency_reserve_krw:'비상금',fixed_principal_krw:'적립 원금',additional_liquid_savings_krw:'별도 유동 저축',target_amount_krw:'목표 금액',monthly_allocation_krw:'월 배정액',estimated_refund_krw:'조건부 예상 환급액',confirmed_refund_krw:'확인된 환급액',projected_total_assets_krw:'예상 총자산',total_assets_krw:'총자산',net_worth_krw:'순자산',total_debt_krw:'총부채',cash_krw:'현금',other_assets_krw:'기타 자산',unmatured_principal_krw:'만기 전 원금',first_month_payment_krw:'첫 달 상환액',last_month_payment_krw:'마지막 달 상환액',total_payment_krw:'총 상환액',total_interest_krw:'총 이자',total_principal_krw:'총 원금',total_cost_krw:'총 비용',remaining_debt_krw:'남은 부채',annual_rate_pct:'연 적용 가정금리',tax_rate_pct:'세율 가정',achievement_pct:'목표 달성률',required_monthly_contribution_krw:'필요 월 납입액',monthly_surplus_krw:'월 잉여자금',monthly_deficit_krw:'월 부족액',new_savings_capacity_krw:'추가 저축 가능액',total_benefit_krw:'예상 총 지원금',monthly_benefit_krw:'월 지원금',total_support_krw:'예상 총 지원금',monthly_support_krw:'월 지원금',nominal_benefit_krw:'조건부 총 지원금',cash_support_krw:'현금 지원금',expense_offset_limit_krw:'비용 상계 한도',restricted_or_noncash_krw:'사용 제한·비현금 혜택',amount_krw:'금액',payment_krw:'상환액',interest_krw:'이자',horizon_months:'평가 기간',payment_count:'지급 횟수',contribution_timing:'납입 시점',interest_type:'이자 방식',repayment_method:'상환 방식',rate_kind:'금리 유형',goal_achieved:'목표 달성 여부',feasible:'계획 가능 여부',months:'개월 수',product_type:'상품 유형',product_name:'상품명',policy_name:'정책명',institution_name:'금융기관',status:'상태',opened_at:'가입일',maturity_date:'만기일',balance_krw:'현재 잔액',original_principal_krw:'대출 원금',monthly_payment_krw:'월 상환액',liability_type:'부채 유형',start_date:'시작일',end_date:'종료일'}
// Same names as the server's answer text (metric_display.METRIC_LABELS);
// backend/tests/test_scenario_result_delivery.py keeps the two complete.
Object.assign(names,{
  affordable_principal_krw:'상환 예산 기준 감당 가능한 원금',
  after_term_months:'변경 후 기간',
  base_monthly_surplus_krw:'기준 월 잉여액',
  break_even_rate_pct:'손익분기 금리',
  cash_deficit_krw:'자금 부족액',
  clawback_krw:'환수액',
  comparison_assets_krw:'비교 종료일 자산',
  debt_burden_pct:'부채 부담률',
  deposit_principal_krw:'예금 원금',
  eligible_expense_monthly_krw:'월 지원 대상 지출',
  ending_cash_krw:'예상 가용 현금',
  expense_offset_krw:'지출 절감액',
  extra_principal_repaid_krw:'추가상환한 원금',
  fees_krw:'수수료',
  funding_gap_at_horizon_krw:'평가 종료일 목표 부족액',
  housing_total_cost_krw:'비교 기간 주거비 총액',
  hypothetical_loan_principal_krw:'부족분 가정 대출 원금',
  immediate_cash_outflow_krw:'즉시 상환 및 수수료 지출',
  immediate_net_refunds_krw:'즉시 순환급금',
  interest_saved_krw:'조기상환 이자 절감액',
  jeonse_deposit_krw:'전세보증금',
  keep_interest_krw:'기존 계약 유지 시 세전 이자',
  loan_principal_krw:'가정 대출 원금',
  loan_total_cost_krw:'가정 대출 이자 및 수수료',
  loan_total_interest_krw:'가정 대출 총 이자',
  locked_own_deposit_krw:'보증금에 묶인 자기자금',
  max_limit_krw:'최대 한도',
  max_monthly_contribution_krw:'최대 월 납입액',
  max_payment_krw:'최대 월 상환액',
  min_subscription_amount_krw:'최소 가입 금액',
  monthly_available_krw:'월 가용자금',
  monthly_budget_shortfall_krw:'월 예산 부족액',
  monthly_debt_payment_krw:'월 부채 상환액',
  monthly_housing_cost_krw:'월 주거비',
  monthly_loan_interest_krw:'월 대출 이자',
  monthly_max_loan_payment_krw:'최대 월 대출 상환액',
  monthly_payment_shortfall_krw:'월 상환 예산 부족액',
  monthly_remaining_budget_krw:'월 잔여 예산',
  monthly_required_krw:'월 필요 납입액',
  monthly_shortfall_krw:'월 부족액',
  net_gain_or_loss_krw:'원금 대비 순손익',
  net_position_krw:'목표저축에서 잔여부채를 뺀 순포지션',
  net_saving_krw:'수수료 차감 후 순절감액',
  opening_net_worth_krw:'시작 순자산',
  own_funds_krw:'투입할 자기자금',
  projected_net_worth_krw:'예상 순자산',
  projected_total_debt_krw:'예상 잔여부채',
  refund_krw:'비용 차감 후 해지 환급금',
  refundable_deposit_krw:'반환 가정 보증금',
  released_mandatory_cash_krw:'완제 등으로 남은 의무상환 예산',
  remaining_available_assets_krw:'잔여 가용자산',
  remaining_cash_krw:'가용 현금',
  remaining_loan_principal_krw:'잔여 대출 원금',
  remaining_months:'남은 계약 기간',
  required_funding_krw:'필요 자금',
  required_months:'필요 기간',
  retained_contract_value_krw:'유지 계약 종료일 가치',
  support_amount_krw:'자료상 지원액',
  target_period_months:'목표일까지 남은 기간',
  theoretical_upper_bound_krw:'이론적 대출 원금 상한',
  total_cash_support_krw:'예상 현금 지원',
  total_expense_offset_krw:'예상 지출 절감',
  total_loan_interest_krw:'예상 대출 이자',
  total_prepayment_fees_krw:'추가상환 수수료 합계',
  total_product_interest_krw:'예상 상품 이자',
  unallocated_monthly_budget_krw:'미배정 월 예산',
  unused_support_krw:'미사용 지원액',
  upfront_fee_shortfall_krw:'선납 수수료 부족액',
  loan_fees_krw:'대출 부대비용',
  post_goal_monthly_budget_krw:'목표 이후 월 상환 예산',
  loan_principal_paid_krw:'상환한 대출 원금',
  loan_interest_krw:'대출 이자',
  product_interest_krw:'상품 이자',
  fees_and_one_time_expenses_krw:'수수료 및 일시 지출',
  income_krw:'소득',
  living_expenses_krw:'생활비',
})
export const agentNames:Record<string,string>={product:'금융상품',policy:'청년정책',fund:'재무 계산'}
export const conditionStatusLabel=(status:unknown)=>({no_restriction:'제한 없음 (공시)',no_preferential_condition:'별도 우대조건 없음',no_limit:'한도 제한 없음 (공시)',not_listed:'별도 조건 기재 없음',disclosed:'조건 기재됨',satisfied:'해당 항목 충족',not_satisfied:'해당 항목 불충족',not_disclosed:'미공시',source_unresolved:'근거 확인 필요',ambiguous:'조건 상충 · 확인 필요',needs_check:'기재 조건 미확인'} as Record<string,string>)[str(status)]||'미확인'
export function candidateConditionHeadline(card:Obj){
  const e=obj(card.eligibility),cond=obj(card.condition_assessment),cs=rows(cond.conditions)
  const availabilityLabels:Record<string,string> = card.agent === 'policy'
    ? {active:'공고상 신청 기간 내',expired:'신청 종료',upcoming:'신청 시작 전',unknown:'신청 상태 확인 필요'}
    : {active:'공시상 유효',expired:'판매·모집 종료',upcoming:'판매·모집 시작 전',unknown:'판매·모집 상태 미확인'}
  const availability = availabilityLabels[str(card.availability)] || availabilityLabels.unknown
  if(cond.assessment_scope!=='catalog_record')return [e.status==='eligible'?'확인된 조건 충족':e.status==='ineligible'?'가입·신청 조건 불충족':'가입·신청 조건 미확인',availability].join(' · ')
  const parts:string[]=[]
  const add=(field:string,label:string)=>{const r=cs.find(c=>c.field===field);if(!r)return;const s=str(r.status);if(s==='no_restriction')parts.push(label+' 제한 없음');else if(s==='no_preferential_condition')parts.push('별도 우대조건 없음');else if(s==='not_listed')parts.push(field==='eligible_member'?'별도 가입 제한 기재 없음':field==='special_condition'?'별도 우대조건 기재 없음':label+' 조건 기재 없음');else if(s==='disclosed')parts.push(label+' 기재됨');else if(s==='ambiguous'&&card.agent==='policy')parts.push(label+' 조건 상충 · 공고 확인');else if(s==='needs_check'&&card.agent==='policy'&&str(r.source_text))parts.push(label+' 자격 확인 필요');else if(['needs_check','ambiguous','source_unresolved'].includes(s))parts.push(label+' 미확인')}
  if(card.agent==='product'){
    const code=cs.find(c=>c.field==='join_restriction_code'),member=cs.find(c=>c.field==='eligible_member')
    if(code&&['needs_check','ambiguous'].includes(str(code.status))&&member?.status==='not_listed')parts.push('가입 제한 조건 미확인');else add('eligible_member','가입 대상')
    add('special_condition','우대조건')
  }else if(card.agent==='policy'){add('age_limit_flag','연령');add('income_condition_note','소득')}
  if(e.status==='needs_check'&&!parts.some(p=>p.includes('미확인')||p.includes('상충')))parts.push('기재 조건 일부 미확인')
  if(!parts.length&&e.status==='eligible')parts.push('공시 조건 검토 완료')
  return [...new Set([...parts,availability])].join(' · ')
}
const internalKey=/^[a-z][a-z0-9]*(?:_[a-z0-9]+)*_(?:krw|pct|months|count)$/
export const label=(name:unknown)=>names[str(name)]||(internalKey.test(str(name))?'':str(name))||'계산 항목'
export function fmt(v:unknown,unit?:unknown) {
  let n:string
  if(typeof v==='number'&&Number.isFinite(v)) n=v.toLocaleString('ko-KR',{maximumFractionDigits:20})
  else if(typeof v==='string'&&/^-?\d+(?:\.\d+)?$/.test(v)) {const [a,b]=v.split('.');n=a.replace(/\B(?=(\d{3})+(?!\d))/g,',')+(b!==undefined?'.'+b:'')}
  else if(typeof v==='boolean') return v?'예':'아니요'
  else if(typeof v==='string'&&v.trim()) return v
  else return '미확인'
  return n+(unit==='KRW'?'원':unit==='KRW/month'?'원/월':unit==='month'?'개월':unit==='%/year'?'% (연)':unit==='%'?'%':unit==='percentage_point'?'%p':typeof unit==='string'?' '+unit:'')
}
export const amount=(v:unknown)=>fmt(v,'KRW')
export function inferUnit(k:string) {return k.endsWith('_krw')?'KRW':k.endsWith('_pct')?'%':k.endsWith('_months')||k==='months'?'month':undefined}
export const candidateKey=(ref:unknown)=>{const r=obj(ref);return [r.source_task_id,r.source_run_id,r.candidate_id].every(x=>typeof x==='string'&&x.length>0)?`${r.source_task_id}/${r.source_run_id}/${r.candidate_id}`:''}
export const safeUrl=(v:unknown)=>{try{const u=new URL(str(v));return ['https:','http:'].includes(u.protocol)&&!u.username&&!u.password?u.href:undefined}catch{return undefined}}
export function policyCardDetails(card:Obj) {
  const attrs = obj(card.key_attributes)
  const conditions = rows(obj(card.condition_assessment).conditions)
  const policyDescription = str(attrs.policy_description).trim()
  const benefits = [...new Set(rows(attrs.benefits).map(benefit => str(benefit.description).trim()).filter(Boolean))]
  const lines = [...benefits, policyDescription].flatMap(raw => raw.split(/\r?\n/).map(line => line.trim()).filter(Boolean))
  const supportWithAmount = lines.find(line => /\d[\d,.]*\s*(?:만\s*원|천\s*원|원)/.test(line)
    && /지원|지급|매칭/.test(line) && !/^[-○·\s]*(?:지원\s*대상|자격|소득\s*기준)/.test(line))
  const support = (supportWithAmount || lines.find(line => /지원\s*(?:내용|금액)|주요\s*내용/.test(line)) || benefits[0] || policyDescription)
    .replace(/^\s*(?:[-○❍·]\s*)?(?:지원\s*(?:내용|금액)|주요\s*내용)\s*[:：]\s*/, '')
  const ageCondition = conditions.find(row => row.field === 'age_limit_flag')
  const incomeCondition = conditions.find(row => row.field === 'income_condition_note')
  const validAge = (value:unknown): value is number => typeof value === 'number' && Number.isInteger(value) && value > 0 && value <= 120
  const min = validAge(attrs.min_age) ? attrs.min_age : null
  const max = validAge(attrs.max_age) ? attrs.max_age : null
  const canShowAge = attrs.age_limit_flag === 'Y' && ageCondition?.status !== 'ambiguous'
  const ageRange = min !== null && max !== null
    ? min <= max ? (min === max ? `만 ${min}세` : `만 ${min}~${max}세`) : ''
    : min !== null ? `만 ${min}세 이상` : max !== null ? `만 ${max}세 이하` : ''
  const ageSource = str(ageCondition?.source_text).trim()
  const ageExcerpt = ageCondition?.status !== 'no_restriction' && !/^[YN]$/i.test(ageSource) ? ageSource : ''
  const age = (canShowAge ? ageRange : '') || ageExcerpt
  const income = str(incomeCondition?.source_text) || str(attrs.income_condition_note)
  const start = str(attrs.application_start_date)
  const end = str(attrs.application_end_date)
  const applicationPeriod = start && end ? `${start} ~ ${end}`
    : str(attrs.application_period).trim() || (start ? `${start}부터` : end ? `${end}까지` : '')
  const referenceUrls = [...new Set(texts(attrs.reference_urls).flatMap(url => safeUrl(url) || []))]
  return {
    updatedOn: str(attrs.source_updated_on),
    applicationPeriod,
    support: support.length > 210 ? `${support.slice(0, 209)}…` : support,
    age,
    income,
    applicationMethod: str(attrs.application_method),
    benefits,
    policyDescription,
    referenceUrls,
  }
}

export function candidateSourceNames(card:Obj):string[]{
  const sources=new Set<string>()
  for(const ref of texts(card.evidence_refs)){
    const match=/^(deposit|savings|loan|youth_policy)\|[^|]+\|[^|]+\|processed$/.exec(ref)
    if(match) sources.add(match[1]==='youth_policy'?'청년정책 API':'금융감독원 금융상품통합비교공시')
  }
  return [...sources]
}
export const kindLabel=(v:unknown)=>(({assumed:'가정',estimated:'추정',planned:'예정',actual:'실제',reported:'사용자 진술',verified:'검증값'} as Record<string,string>)[str(v)]||str(v)||'계산값')
const primaryOrder=['net_maturity_krw','gross_maturity_krw','projected_total_assets_krw','projected_goal_amount_krw','total_payment_krw','total_benefit_krw','total_support_krw','nominal_benefit_krw','cash_support_krw','expense_offset_limit_krw','restricted_or_noncash_krw','total_assets_krw','net_worth_krw','first_month_payment_krw','estimated_refund_krw','confirmed_refund_krw','funding_gap_krw','required_monthly_contribution_krw','monthly_surplus_krw','monthly_deficit_krw','new_savings_capacity_krw','net_interest_krw','gross_interest_krw','total_interest_krw','achievement_pct','monthly_benefit_krw','monthly_support_krw','amount_krw']
export function primaryMetrics(metrics:Obj[],tool?:unknown):Obj[]{
  const preferred=tool==='calculate_loan_schedule'?['first_month_payment_krw','total_payment_krw','total_interest_krw']:tool==='calculate_deposit_maturity'||tool==='calculate_savings_maturity'?['net_maturity_krw','net_interest_krw','gross_maturity_krw','gross_interest_krw']:tool==='project_future_assets'?['projected_total_assets_krw','net_worth_krw','total_debt_krw']:tool==='calculate_goal_amount'||tool==='solve_savings_goal'?['projected_goal_amount_krw','funding_gap_krw','required_monthly_contribution_krw','achievement_pct']:primaryOrder
  const sorted=[...metrics].filter(m=>m.value!==null&&m.value!==undefined&&preferred.includes(str(m.name)))
  sorted.sort((a,b)=>preferred.indexOf(str(a.name))-preferred.indexOf(str(b.name)))
  // Never pick one of ambiguous repeated metric names as a headline.
  const unique=sorted.filter(m=>sorted.filter(x=>x.name===m.name).length===1)
  return unique.slice(0,2)
}
export function groupCalculations(dashboard:unknown){
  const d=obj(dashboard), metrics=rows(d.metrics), calculations=rows(d.calculations)
  const groups=calculations.filter(c=>str(c.calculation_id)&&calculations.filter(x=>x.calculation_id===c.calculation_id).length===1).map(c=>({calc:c,metrics:metrics.filter(m=>m.dashboard_calculation_id===c.calculation_id&&(m.scenario_id??null)===(c.scenario_id??null))}))
  const taken=new Set(groups.flatMap(g=>g.metrics))
  const knownIds=new Set(calculations.map(c=>str(c.calculation_id)).filter(Boolean))
  const invalid=metrics.filter(m=>!taken.has(m)&&knownIds.has(str(m.dashboard_calculation_id)))
  return {groups,unlinked:metrics.filter(m=>!taken.has(m)&&!invalid.includes(m)),invalid}
}
export type CalculationGroup=ReturnType<typeof groupCalculations>['groups'][number]
// 후보 표의 금리 칸. 검색이 최고금리 순으로 고른 후보는 우대조건을 모두 채웠을 때의 최고금리를 앞에, 기본금리를 함께 보인다.
export function candidateRate(card:Obj){
  const o=rows(obj(card.key_attributes).rate_options)[0]||{}
  const v=(k:string)=>{const n=obj(o[k]).value;return typeof n==='number'&&Number.isFinite(n)?n:null}
  const term=v('term_months'),max=v('max_rate'),base=v('base_rate')
  if(obj(card.rank_basis).field==='max_rate'&&max!==null&&base!==null&&max>base)return {main:`연 ${max}%`,sub:(term?`${term}개월 · `:'')+`우대 충족 시 · 기본 ${base}%`}
  if(base!==null)return {main:`연 ${base}%`,sub:(term?`${term}개월 기본금리`:'기본금리')+(max!==null&&max>base?` · 최고 ${max}%`:'')}
  if(v('min_rate')!==null||max!==null)return {main:[v('min_rate'),max].filter(x=>x!==null).map(x=>`${x}%`).join(' ~ '),sub:'연 금리 범위'}
  if(v('average_rate')!==null)return {main:`연 ${v('average_rate')}%`,sub:'평균금리'}
  return {main:'-',sub:''}
}
const rateBasisNames:Record<string,string>={base_rate:'기본금리 기준',max_rate:'우대 충족 시'}
export const rateBasisLabel=(v:unknown)=>rateBasisNames[str(v)]||''
// 후보 표의 예상 금액 칸. 같은 후보를 기본금리·최고금리로 각각 계산했으면 두 줄(기본금리 먼저), 아니면 한 줄.
export function candidateAmounts(linked:CalculationGroup[]):{metric:Obj;basis:string}[]{
  const lines=linked.map(g=>({metric:primaryMetrics(g.metrics,g.calc.tool)[0],basis:str(g.calc.rate_basis)})).filter((x):x is {metric:Obj;basis:string}=>!!x.metric)
  const base=lines.find(x=>x.basis==='base_rate'),max=lines.find(x=>x.basis==='max_rate')
  if(base&&max&&lines.filter(x=>x.basis in rateBasisNames).length===2&&base.metric.name===max.metric.name)
    return [{metric:base.metric,basis:rateBasisNames.base_rate},{metric:max.metric,basis:rateBasisNames.max_rate}]
  return lines.slice(0,1).map(x=>({metric:x.metric,basis:''}))
}
export function linkedToCard(group:CalculationGroup,card:Obj){const key=candidateKey(card.ref), c=group.calc;return !!key&&texts(c.candidate_refs).length===1&&texts(c.candidate_refs)[0]===key&&(c.scenario_id??null)===(card.scenario_id??null)&&(!Array.isArray(card.dashboard_calculation_ids)||card.dashboard_calculation_ids.includes(c.calculation_id))}
export function scenarioName(id:unknown,dashboard:unknown){if(id===null||id===undefined)return '공통 / 단일 계산';return str(rows(obj(dashboard).scenarios).find(s=>s.id===id)?.label)||str(id)}

// Exact reference joins for main's verified_comparison_view. No ranking, sums or inferred cells.
export function verifiedComparisonRows(dashboard:unknown){
  const d=obj(dashboard),view=obj(d.verified_comparison_view),groups=groupCalculations(dashboard).groups
  const out:{group:Obj;cells:{candidateKey:string;metric:Obj}[]}[]=[]
  for(const group of rows(view.candidate_metric_rows)){
    const cells:{candidateKey:string;metric:Obj}[]=[]
    for(const cell of rows(group.cells)){
      const key=str(cell.candidate_ref),mid=str(cell.metric_id)
      const calc=groups.find(g=>g.calc.calculation_id===cell.calculation_id&&(g.calc.scenario_id??null)===(group.scenario_id??null)&&texts(g.calc.candidate_refs).length===1&&texts(g.calc.candidate_refs)[0]===key&&g.calc.feasible!==false)
      if(!key||!mid||!calc)continue
      const ms=calc.metrics.filter(m=>m.metric_id===mid&&m.name===group.name&&m.unit==='KRW'&&m.amount_basis===group.amount_basis&&m.value!==null&&m.value!==undefined)
      if(ms.length===1)cells.push({candidateKey:key,metric:ms[0]})
    }
    if(cells.length>=2&&cells.length===rows(group.cells).length&&new Set(cells.map(c=>c.candidateKey)).size===cells.length)out.push({group,cells})
  }
  return out
}
export function coverageReasons(value:unknown){
  const labels:Record<string,string>={REQUESTED_FACT_INCOMPLETE:'요청된 조사 사실 일부 누락',SEARCH_MODE_MISMATCH:'검색 범위 재확인 필요',NO_VERIFIED_SEARCH_COVERAGE:'확인된 검색 결과 없음',NO_VERIFIED_CANDIDATE:'확인된 후보 없음',NO_VERIFIED_FACT:'확인된 조사 사실 없음',SEARCH_PARTIAL:'검색 조건 일부 확인 필요',FUND_PARTIAL_CALCULATION:'계산 일부 미완료',NO_VERIFIED_CALCULATION:'검수된 계산 없음',TASK_NOT_COMPLETED:'실행 미완료',REVIEW_NOT_PASSED:'검수 미통과',TASK_UNVERIFIED:'검수 미완료',UNVERIFIED_DEPENDENCY:'선행 결과 미검증',STALE_OR_INVALID_RESULT:'최신 결과 아님',CANDIDATE_DISCLOSURE_GAP:'공시 조건상 계산 제외'}
  const result=[...new Set(texts(value).map(x=>labels[x]||'추가 확인 필요'))]
  return result.length?result:['추가 확인 필요']
}
