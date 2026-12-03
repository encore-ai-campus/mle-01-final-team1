import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Activity, ArrowUp, Loader2, Square, UserRound } from 'lucide-react'
import { Finy } from '../components/Finy'
import { chatApi, approveChatChange, profileMeApi, type ChatResponse, type Answers, type Question, type Change, type RegistrationSuggestion } from '../api/chat'

type Obj=Record<string,unknown>
type Msg={id:string;role:'user'|'bot';text:string;result?:ChatResponse;error?:boolean;request?:{text:string;answers?:Answers;clarificationReply?:boolean;displayText?:string}}
const obj=(v:unknown):Obj=>v!==null&&typeof v==='object'&&!Array.isArray(v)?v as Obj:{}
const rows=(v:unknown):Obj[]=>Array.isArray(v)?v.filter(x=>x!==null&&typeof x==='object'&&!Array.isArray(x)) as Obj[]:[]
const str=(v:unknown)=>typeof v==='string'?v:''
const amount=(v:unknown)=>typeof v==='number'&&Number.isFinite(v)?v.toLocaleString('ko-KR')+'원':typeof v==='string'&&v.trim()?v:'미확인'
const fmt=(v:unknown,unit?:unknown)=>typeof v==='number'&&Number.isFinite(v)?`${v.toLocaleString('ko-KR')}${unit==='KRW'?'원':unit==='KRW/month'?'원/월':unit==='month'?'개월':unit==='%/year'?'% (연)':typeof unit==='string'?' '+unit:''}`:str(v)||'미확인'
const names:Record<string,string>={deposit_total_krw:'전체 보유자금',net_interest_krw:'세후 예상 이자',net_maturity_krw:'세후 예상 만기금',tax_krw:'예상 세금',base_rate:'기본금리',max_rate:'최고금리',min_rate:'최저금리',average_rate:'평균금리',term_months:'기간',monthly_limit_krw:'월 납입한도',principal_limit_krw:'예치 한도',principal_krw:'원금',gross_interest_krw:'세전 이자',gross_maturity_krw:'세전 만기금',funding_gap_krw:'부족액',projected_goal_amount_krw:'예상 목표금액',monthly_contribution_krw:'월 납입액',monthly_budget_krw:'월 저축 예산',monthly_net_income_krw:'월 실수령액',annual_gross_income_krw:'세전 연소득',available_assets_krw:'가용 자산',emergency_reserve_krw:'비상금',fixed_principal_krw:'적립 원금',additional_liquid_savings_krw:'별도 유동 저축',target_amount_krw:'목표 금액',monthly_allocation_krw:'월 배정액',estimated_refund_krw:'조건부 예상 환급액'}
const agentNames:Record<string,string>={product:'금융상품',policy:'청년정책',fund:'재무 계산'}
const statusNames:Record<string,string>={completed:'완료',partial:'부분 완료',waiting_for_user:'추가 확인',failed:'실패',needs_input:'정보 필요',pending:'대기',skipped:'생략',running:'실행 중'}
const stageNames:Record<string,string>={supervisor:'Supervisor','context.profile':'프로필 조회','context.memory':'기억 조회','llm.decision':'사전 판단','llm.planner':'계획 수립','agent.product':'금융상품 검색','agent.policy':'정책 검색','agent.fund':'재무 분석',evidence:'근거 검증',reflection:'분석 검수',final_advice:'답변 구성'}
const safeUrl=(v:unknown)=>{try{const u=new URL(str(v));return ['https:','http:'].includes(u.protocol)&&!u.username&&!u.password?u.href:undefined}catch{return undefined}}
const suggestions=['취업한 지 얼마 안 됐는데, 앞으로 목돈을 좀 모으고 싶어요. 저한테 맞는 적금 상품을 추천해 줄 수 있나요?','금리 높은 적금 3개 추천해줘','내 조건으로 받을 수 있는 청년 정책을 알아보고 싶어요.']
const uid=()=>Math.random().toString(36).slice(2)
const candidateKey=(ref:unknown)=>{const r=obj(ref);return [r.source_task_id,r.source_run_id,r.candidate_id].every(x=>typeof x==='string'&&x.length>0)?`${r.source_task_id}/${r.source_run_id}/${r.candidate_id}`:''}
const metricCandidates=(m:Obj):string[]=>Array.isArray(m.candidate_refs)?m.candidate_refs.filter((x):x is string=>typeof x==='string'):typeof m.candidate_ref==='string'?[m.candidate_ref]:[]
function CandidateCalculations({card,metrics,calculations}:{card:Obj;metrics:Obj[];calculations:Obj[]}) {
  const key=candidateKey(card.ref);if(!key)return null
  const linked=Array.isArray(card.dashboard_calculation_ids)?new Set(card.dashboard_calculation_ids):null
  const selected=metrics.filter(m=>(!linked||linked.has(m.dashboard_calculation_id))&&m.scenario_id===card.scenario_id&&metricCandidates(m).length===1&&metricCandidates(m)[0]===key&&['gross_interest_krw','net_interest_krw','gross_maturity_krw','net_maturity_krw'].includes(str(m.name)))
  if(!selected.length)return null
  const groups=new Map<string,Obj[]>()
  selected.forEach(m=>{const id=str(m.dashboard_calculation_id)||str(m.calculation_alias)||str(m.metric_id);groups.set(id,[...(groups.get(id)||[]),m])})
  return <div className="stack" style={{marginTop:10,gap:5}}><b className="small">조건부 예상 수익</b>{Array.from(groups.entries()).map(([id,ms],i)=>{const c=calculations.find(x=>x.calculation_id===id);const inputs=obj(c?.inputs);const assumptions=[...new Set(ms.flatMap(m=>Array.isArray(m.calculation_assumptions)?m.calculation_assumptions.filter((v):v is string=>typeof v==='string'):[]))];return <div className="stack" key={id} style={{gap:4}}>{(groups.size>1||c)&&<span className="xs muted">{str(c?.label)||`계산 ${i+1}`} {inputs.term_months!==undefined?'· '+fmt(inputs.term_months,'month'):''} {inputs.monthly_contribution_krw!==undefined?'· '+fmt(inputs.monthly_contribution_krw,'KRW/month'):''} {inputs.principal_krw!==undefined?'· '+fmt(inputs.principal_krw,'KRW'):''}</span>}{ms.map((m,j)=><div className="row between small" key={str(m.metric_id)||j}><span>{names[str(m.name)]||str(m.name)}{m.value_kind==='assumed'?' (가정)':''}</span><b>{fmt(m.value,m.unit)}</b></div>)}{assumptions.map((a,j)=><div className="xs muted" key={j}>{a}</div>)}</div>})}<div className="xs muted">실제 적용금리 및 만기 수령액과 다를 수 있습니다.</div></div>
}
function GeneralCalculations({metrics,cards}:{metrics:Obj[];cards:Obj[]}) {
  const displayed=new Set(cards.map(c=>candidateKey(c.ref)).filter(Boolean));const seen=new Set<string>();const selected=metrics.filter(m=>{if(metricCandidates(m).length===1&&displayed.has(metricCandidates(m)[0])&&['gross_interest_krw','net_interest_krw','gross_maturity_krw','net_maturity_krw'].includes(str(m.name)))return false;const k=JSON.stringify([m.scenario_id,m.name,m.value,m.unit,m.value_kind,metricCandidates(m)]);if(seen.has(k))return false;seen.add(k);return true})
  if(!selected.length)return null
  return <div className="card" style={{padding:12}}><b>검증된 재무 계산</b>{selected.map((m,i)=><div key={i} className="row between small"><span>{names[str(m.name)]||str(m.name)}{m.scenario_id?' · '+str(m.scenario_id):''}{m.value_kind==='assumed'?' (가정)':''}</span><b>{fmt(m.value,m.unit)}</b></div>)}</div>
}
function ComparisonTables({comparisons}:{comparisons:Obj[]}) {
  return <>{comparisons.map((cmp,i)=>cmp.kind==='candidate'?<div className="card stack" key={i} style={{padding:12,gap:8}}><b>후보 비교</b>{rows(cmp.groups).map((g,j)=><div key={j} style={{overflowX:'auto'}}><table style={{width:'100%',borderCollapse:'collapse',fontSize:'0.85rem'}}><thead><tr><th scope="col">항목</th>{rows(g.columns).map((c,k)=><th scope="col" key={k}>{str(c.name)}<div className="xs muted">{str(c.as_of)}</div></th>)}</tr></thead><tbody>{rows(g.rows).map((r,k)=><tr key={k}><th scope="row">{names[str(r.name)]||str(r.name)}</th>{rows(r.cells).map((c,l)=>{const m=obj(c.metric);return <td key={l} style={{padding:6,textAlign:'right'}}>{fmt(m.value,m.unit)}</td>})}</tr>)}</tbody></table></div>)}<div className="xs muted">공시 기준일과 적용 조건이 다를 수 있어 나란히 비교합니다. 실제 가입 여부나 수익 순위를 보장하지 않습니다.</div></div>:<div className="card" key={i} style={{padding:12,overflowX:'auto'}}><b>시나리오 비교</b>{rows(cmp.rows).length>0?<table style={{width:'100%',borderCollapse:'collapse',fontSize:'0.85rem'}}><thead><tr><th scope="col">항목</th>{rows(cmp.columns).map((c,k)=><th scope="col" key={k}>{str(c.label)}</th>)}</tr></thead><tbody>{rows(cmp.rows).map((r,k)=><tr key={k}><th scope="row">{names[str(r.name)]||str(r.name)}</th>{rows(r.cells).map((c,l)=>{const m=obj(c.metric);return <td key={l} style={{padding:6,textAlign:'right'}}>{fmt(m.value,m.unit)}</td>})}</tr>)}</tbody></table>:<p className="small muted">동일 기준으로 검증된 비교 지표가 아직 없습니다.</p>}</div>)}</>
}
const conditionNames:Record<string,string>={no_restriction:'명시적 제한 없음',no_preferential_condition:'별도 우대조건 없음',satisfied:'확인된 조건 충족',not_satisfied:'조건 불충족',needs_check:'추가 확인 필요',not_disclosed:'자료 미기재',source_unresolved:'원문 확인 필요',ambiguous:'조건 상충 / 확인 필요'}
function ConditionAssessment({value}:{value:unknown}) {
  const a=obj(value), conditions=rows(a.conditions);if(!conditions.length)return null
  return <details style={{marginTop:8}}><summary className="small">가입·지원 조건별 확인</summary>{conditions.map((c,i)=><div className="small" key={i} style={{marginTop:6}}><div className="row between"><span>{str(c.label)||str(c.field)}</span><b>{conditionNames[str(c.status)]||'미확인'}</b></div>{str(c.source_text)&&<div className="xs muted" style={{whiteSpace:'pre-wrap'}}>{str(c.source_text)}</div>}</div>)}<p className="xs muted">{str(a.note)}</p></details>
}
function Coverage({value}:{value:unknown}) {
  const c=obj(value);if(c.status!=='partial')return null
  const reason:Record<string,string>={REQUESTED_FACT_INCOMPLETE:'요청된 조사 사실 일부 누락',NO_VERIFIED_CANDIDATE:'확인된 후보 없음',SEARCH_PARTIAL:'검색 조건 일부 확인 필요',FUND_PARTIAL_CALCULATION:'계산 일부 미완료',NO_VERIFIED_CALCULATION:'검수된 계산 없음',TASK_NOT_COMPLETED:'실행 미완료',REVIEW_NOT_PASSED:'검수 미통과'}
  return <div className="card stack" style={{padding:12,gap:6}}><b>상담 확인 범위</b><span className="small muted">전체 목표가 완료된 것은 아닙니다. 확인된 결과만 표시합니다.</span>{rows(c.tasks).filter(t=>t.status!=='covered').map((t,i)=><div className="small" key={str(t.task_id)||i}>{agentNames[str(t.agent)]||'작업'}{t.scenario_id?' · '+str(t.scenario_id):''}: {Array.isArray(t.reason_codes)?t.reason_codes.map(x=>reason[str(x)]||'추가 확인 필요').filter((x,j,a)=>a.indexOf(x)===j).join(' · '):'추가 확인 필요'}</div>)}</div>
}
function VerifiedComparisons({dashboard}:{dashboard:unknown}) {
  const d=obj(dashboard),v=obj(d.verified_comparison_view),metrics=rows(d.metrics),calculations=rows(d.calculations),catalog=rows(d.candidate_catalog)
  const groups=rows(v.groups), comparisons=rows(v.candidate_metric_rows)
  if(!groups.length&&!comparisons.length)return null
  const candidateName=(ref:unknown)=>{const c=catalog.find(x=>candidateKey(x.ref)===ref);return c?[str(c.institution_name),str(c.name)].filter(Boolean).join(' · '):'확인된 후보'}
  return <details className="card" style={{padding:12}}><summary className="small">검증된 독립 계산 및 동일 기준 비교</summary>
    {comparisons.map((g,i)=><div key={i} style={{marginTop:8}}><b className="small">{names[str(g.name)]||str(g.name)} · {fmt(g.term_months,'month')} · {str(g.as_of)}</b>{rows(g.cells).map((cell,j)=>{const m=metrics.find(m=>m.metric_id===cell.metric_id&&m.dashboard_calculation_id===cell.calculation_id);return m?<div className="row between small" key={j}><span>{candidateName(cell.candidate_ref)}</span><b>{fmt(m.value,m.unit)}</b></div>:null})}</div>)}
    {groups.map((g,i)=>{const c=calculations.find(x=>x.calculation_id===g.calculation_id);const ids=Array.isArray(g.metric_ids)?g.metric_ids:[];const ms=metrics.filter(m=>m.dashboard_calculation_id===g.calculation_id&&ids.includes(m.metric_id));if(!c||!ms.length)return null;return <div key={str(g.calculation_id)||i} style={{marginTop:8}}><b className="small">{str(c.label)||str(c.tool)}{g.scenario_id?' · '+str(g.scenario_id):''}</b><div className="xs muted">{str(c.as_of)} {Array.isArray(g.candidate_refs)?g.candidate_refs.map(candidateName).join(' / '):''}</div>{ms.map((m,j)=><div className="row between small" key={str(m.metric_id)||j}><span>{names[str(m.name)]||str(m.name)}{m.value_kind==='assumed'?' (가정)':''}</span><b>{fmt(m.value,m.unit)}</b></div>)}</div>})}<p className="xs muted">{str(v.note)||'서로 다른 기준의 수치를 순위로 비교하지 않습니다.'}</p></details>
}
function RegistrationSuggestions({items,busy,handled,onChoose}:{items:RegistrationSuggestion[];busy:boolean;handled:Record<string,string>;onChoose:(id:string,action:'approve'|'reject')=>void}) {
  const labels:Record<string,string>={product_name:'상품명',policy_name:'정책명',institution_name:'기관',product_type:'상품 유형',liability_type:'대출 유형',status:'계약 상태',principal_krw:'원금',original_principal_krw:'최초 원금',balance_krw:'현재 잔액',monthly_contribution_krw:'월 납입액',monthly_payment_krw:'월 상환액',annual_rate_pct:'약정금리',amount_krw:'지원 금액',opened_at:'가입일',maturity_date:'만기일',start_date:'지원 시작일',end_date:'지원 종료일'}
  const enums:Record<string,string>={active:'이용 중',receiving:'수령 중',savings:'적금',deposit:'예금',rent_loan:'전세대출',credit_loan:'신용대출',mortgage:'주택담보대출'}
  return <>{items.filter(x=>x.blocking===false&&x.status==='suggested'&&x.operation==='create'&&/^suggestion_[0-9a-f]{32}$/.test(x.change_id)).map(x=><div className="card stack" style={{padding:12,gap:6,marginTop:8}} key={x.change_id}><b>금융 프로필 등록 제안 (선택)</b><span className="xs muted">말씀하신 실제 계약을 등록할 수 있습니다. 승인하지 않아도 상담을 계속할 수 있습니다. 공시 금리는 개인 계약의 약정금리로 저장하지 않습니다.</span>{Object.entries(obj(x.proposed_value)).filter(([k])=>labels[k]).map(([k,value])=><div className="row between small" key={k}><span>{labels[k]}</span><b>{k.endsWith('_krw')?amount(value):k.endsWith('_pct')?fmt(value,'%/year'):enums[str(value)]||str(value)||'미확인'}</b></div>)}{x.missing_fields?.length?<span className="xs muted">미확인: {x.missing_fields.map(k=>labels[k]||k).join(', ')}</span>:null}{handled[x.change_id]?<span className="small muted">{handled[x.change_id]==='approved'?'등록 완료':'거절됨'}</span>:<div className="row"><button className="btn btn-primary btn-sm" disabled={busy} onClick={()=>onChoose(x.change_id,'approve')}>승인 및 저장</button><button className="btn btn-sm" disabled={busy} onClick={()=>onChoose(x.change_id,'reject')}>등록하지 않기</button></div>}</div>)}</>
}
function Cards({result}:{result:ChatResponse}) {
  const r=result.response
  return <div className="stack" style={{gap:10,marginTop:8}}>
    {rows(r.candidate_cards).map((c,i)=>{const a=obj(c.key_attributes),e=obj(c.eligibility),url=safeUrl(c.official_url)||safeUrl(c.application_url);return <div className="card" key={i} style={{padding:12}}>
      <div className="row between"><b>{str(c.institution_name)&&<span>{str(c.institution_name)} · </span>}{str(c.name)}</b><span className="xs muted">{agentNames[str(c.agent)]||str(c.category)}{c.scenario_id?' · '+str(c.scenario_id):''}</span></div>
      <div className="small muted">{e.status==='eligible'?'확인된 조건 충족': '가입·신청 조건 확인 필요'} · {c.availability==='active'?'공시상 유효': '판매·모집 상태 확인 필요'}{c.as_of?' · 자료 기준 '+str(c.as_of):''}</div>
      {rows(a.rate_options).map((o,j)=><div key={j} style={{marginTop:8}}>{['term_months','base_rate','max_rate','min_rate','average_rate'].filter(k=>o[k]!==undefined).map(k=><div className="row between small" key={k}><span>{names[k]}</span><b>{fmt(obj(o[k]).value,obj(o[k]).unit)}</b></div>)}</div>)}
      {['monthly_limit_krw','principal_limit_krw'].filter(k=>a[k]!==undefined).map(k=><div key={k} className="row between small"><span>{names[k]}</span><b>{fmt(obj(a[k]).value,obj(a[k]).unit)}</b></div>)}
      <ConditionAssessment value={c.condition_assessment}/>
      {str(c.summary_reason)&&<p className="small">{str(c.summary_reason)}</p>}
      {url&&<a className="btn btn-sm" href={url} target="_blank" rel="noopener noreferrer">공식 정보 확인</a>}
      {str(c.as_of)&&<div className="xs muted">공시 자료 기준: {str(c.as_of)}</div>}<CandidateCalculations card={c} metrics={rows(obj(r.dashboard).metrics)} calculations={rows(obj(r.dashboard).calculations)}/>
    </div>})}
    <GeneralCalculations metrics={rows(obj(r.dashboard).metrics)} cards={rows(r.candidate_cards)}/>
    {rows(obj(r.dashboard).roadmap).length>0&&<div className="card" style={{padding:12}}><b>목표별 저축 계획</b>{rows(obj(r.dashboard).roadmap).map((r,i)=>{const values=obj(r.values);return <div key={i} style={{marginTop:8}}><b className="small">{str(obj(r.ref).goal_ref)}</b>{Object.entries(values).filter(([k,v])=>k.endsWith('_krw')&&typeof v==='number').map(([k,v])=><div className="row between small" key={k}><span>{names[k]||k}</span><b>{amount(v)}</b></div>)}</div>})}</div>}
    <ComparisonTables comparisons={rows(r.comparisons)}/>
    <Coverage value={r.objective_coverage||obj(r.dashboard).objective_coverage}/>
    <VerifiedComparisons dashboard={r.dashboard}/>
  </div>
}
function Clarifications({questions,busy,onSubmit}:{questions:Question[];busy:boolean;onSubmit:(a:Answers,natural:string,display:string)=>Promise<boolean>}) {
  const [a,setA]=useState<Answers>({}),[natural,setNatural]=useState('')
  const questionKey=JSON.stringify(questions.map(q=>[q.id,q.fields,q.partial_values]))
  useEffect(()=>{setA(prev=>Object.fromEntries(questions.map(q=>[q.id,{...Object.fromEntries(Object.entries(prev[q.id]||{}).filter(([k])=>q.fields.includes(k))),...(q.partial_values||{})}])));},[questionKey])
  const editable=questions.filter(q=>Array.isArray(q.field_specs)&&q.field_specs.some(f=>f.kind!=='unsupported'))
  const filled:Answers={}
  for(const q of questions){const f=Object.fromEntries(Object.entries(a[q.id]||{}).filter(([k,v])=>q.fields.includes(k)&&String(v).trim()!==''));if(Object.keys(f).length)filled[q.id]=f}
  async function submit(){
    const lines=questions.flatMap(q=>Object.entries(filled[q.id]||{}).map(([k,v])=>`${q.field_specs?.find(f=>f.key===k)?.label||k}${q.scenario_id?' ('+q.scenario_id+')':''}: ${typeof v==='boolean'?(v?'예':'아니요'):String(v)}`))
    if(natural.trim())lines.push(natural.trim())
    if(await onSubmit(filled,natural.trim(),lines.join('\n')))setNatural('')
  }
  return <div className="card stack" style={{padding:12,marginTop:8,gap:10}}>
    <b className="small">추가 정보 입력</b><span className="xs muted">개별 항목, 자연어 또는 두 방식을 함께 사용할 수 있어요. 아직 모르는 항목은 비워 두세요.</span>
    {editable.map(q=><div key={q.id}><div className="small">{q.question}{q.scenario_id?' ('+q.scenario_id+')':''}</div>{q.field_specs?.filter(f=>f.kind!=='unsupported').map(f=><label key={f.key} className="small" style={{display:'block',marginTop:5}}>{f.label}{f.kind==='money'?' (원)':f.kind==='months'?' (개월)':''}
      {f.kind==='bool'?<select className="input" disabled={busy} value={String(a[q.id]?.[f.key]??'')} onChange={e=>setA(p=>({...p,[q.id]:{...p[q.id],[f.key]:e.target.value}}))}><option value="">선택</option><option value="true">예</option><option value="false">아니요</option></select>:<input className="input" disabled={busy} type={f.kind==='date'?'date':'text'} inputMode={['money','months','age','rate'].includes(f.kind)?'decimal':'text'} value={String(a[q.id]?.[f.key]??'')} onChange={e=>setA(p=>({...p,[q.id]:{...p[q.id],[f.key]:e.target.value}}))} placeholder={f.kind==='money'?'예: 3,000,000 또는 300만 원':f.kind==='months'?'예: 12 또는 1년':''}/>}</label>)}</div>)}
    <label className="small" style={{display:'block'}}>또는 편하게 말씀해 주세요<textarea className="input" aria-label="추가 질문 자연어 답변" rows={3} maxLength={6000} disabled={busy} value={natural} onChange={e=>setNatural(e.target.value)} placeholder="예: 700만 원은 1년 동안 쓸 계획이 없고, 나머지는 남겨둘게요."/></label>
    <button type="button" className="btn btn-primary" disabled={busy||(!Object.keys(filled).length&&!natural.trim())} onClick={()=>void submit()}>답변하기</button>
    <span className="xs muted">서로 다른 금액을 입력하면 해당 항목을 다시 확인합니다. 입력은 승인이나 프로필 저장으로 처리되지 않습니다.</span>
  </div>
}

export default function Chat(){
  const [msgs,setMsgs]=useState<Msg[]>([]),[input,setInput]=useState(''),[busy,setBusy]=useState(false),[profile,setProfile]=useState<Obj|null>(null),[profileError,setProfileError]=useState(false),[handled,setHandled]=useState<Record<string,string>>({}),[approvalError,setApprovalError]=useState('')
  const [params,setParams]=useSearchParams(); const sentQ=useRef<string|null>(null)
  const active=useRef<AbortController|null>(null),session=useRef<string|null>(null),scroll=useRef<HTMLDivElement>(null)
  const last=[...msgs].reverse().find(m=>m.role==='bot'&&m.result)?.result
  const pending=session.current&&last?.consultation_id===session.current&&['waiting_for_user','partial'].includes(last.status)?last.pending_input||[]:[]
  const changes=session.current&&last?.consultation_id===session.current&&last.status==='waiting_for_user'?[...(last.basic_profile_changes||[]),...(last.financial_profile_changes||[])].filter(c=>!handled[c.change_id]):[]
  async function refresh(signal?:AbortSignal){try{const p=await profileMeApi(signal);if(!signal?.aborted){setProfile(p);setProfileError(false)}}catch{if(!signal?.aborted){setProfile(null);setProfileError(true)}}}
  useEffect(()=>{const c=new AbortController();void refresh(c.signal);return()=>{c.abort();active.current?.abort();active.current=null}},[])
  useEffect(()=>{scroll.current?.scrollTo({top:scroll.current.scrollHeight})},[msgs,busy])
  async function run(text:string,answers?:Answers,retry=false,clarificationReply=false,displayText?:string):Promise<boolean>{
    if(active.current||busy||!text.trim()||changes.length)return false
    const c=new AbortController();active.current=c;setBusy(true);setApprovalError('');const id=uid()
    if(!retry)setMsgs(p=>[...p,{id:uid(),role:'user',text:displayText||text}]);setInput('')
    try{const r=await chatApi(text,session.current,c.signal,answers,clarificationReply);if(active.current!==c)return false;if(r.consultation_id)session.current=r.consultation_id;setMsgs(p=>[...p,{id,role:'bot',text:r.response.answer,result:r,error:r.status==='failed',request:{text,answers,clarificationReply,displayText}}]);return r.status!=='failed'}
    catch(e){if(active.current!==c||c.signal.aborted)return false;setMsgs(p=>[...p,{id,role:'bot',text:e instanceof Error?e.message:'상담 요청 오류',error:true,request:{text,answers,clarificationReply,displayText}}]);return false}
    finally{if(active.current===c){active.current=null;setBusy(false)}}
  }
  useEffect(()=>{const q=params.get('q');if(!q||sentQ.current===q)return;sentQ.current=q;setParams({}, {replace:true});void run(q)},[params])
  function stop(){if(!active.current)return;active.current.abort();active.current=null;session.current=null;setBusy(false);setMsgs(p=>[...p,{id:uid(),role:'bot',text:'응답 표시를 중단했습니다. 숨은 서버 결과와 섞이지 않도록 다음 질문은 새 상담에서 시작합니다.'}])}
  function reset(){active.current?.abort();active.current=null;session.current=null;setMsgs([]);setInput('');setBusy(false);setHandled({});setApprovalError('')}
  async function approve(c:Pick<Change,'change_id'>,action:'approve'|'reject'){
    if(!session.current||busy)return;const sid=session.current;setBusy(true);setApprovalError('')
    try{const r=await approveChatChange(sid,c.change_id,action);if(session.current!==sid)return;setHandled(p=>({...p,[c.change_id]:r.status}));setMsgs(p=>[...p,{id:uid(),role:'bot',text:r.status==='approved'?'프로필 변경이 승인되어 저장되었습니다.':'프로필 변경 요청을 취소했습니다.'}]);if(r.status==='approved')void refresh()}
    catch(e){if(session.current===sid)setApprovalError(e instanceof Error?e.message:'승인 실패')}
    finally{if(session.current===sid)setBusy(false)}
  }
  const b=obj(profile?.basic_profile),f=obj(profile?.financial_profile)
  return <div className="chat-layout" style={{maxWidth:1240,margin:'0 auto'}}>
    <section className="chat-main" aria-label="상담 대화"><header className="chat-head"><div className="row"><Finy size={40} mood={busy?'thinking':'idle'}/><div><b>피니 · 청년 금융상담</b><div className="xs muted">검증된 상담 결과 기반</div></div></div><button className="btn btn-sm" disabled={busy&&!active.current} onClick={reset}>새 대화</button></header>
      <div className="chat-scroll" ref={scroll} aria-live="polite">{msgs.length===0&&<div style={{margin:'auto 0',textAlign:'center'}}><Finy size={90} mood="float" hello/><h2>무엇을 도와드릴까요?</h2><p className="muted">저축·목표·금융상품과 청년 정책을 상담해 보세요.</p><div className="chips">{suggestions.map(s=><button key={s} className="chip" onClick={()=>void run(s)}>{s}</button>)}</div></div>}
        {msgs.map(m=>m.role==='user'?<div className="msg user" key={m.id}><div className="bubble-user">{m.text}</div></div>:<div className="msg" key={m.id} style={{alignItems:'flex-start',gap:8}}><Finy size={30} mood="idle"/><div style={{minWidth:0,flex:1}}><div className="card" style={{padding:12,whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{m.text}{m.result&&<div className="xs muted" style={{marginTop:8}}>{statusNames[m.result.status]}</div>}</div>{m.result&&['completed','partial'].includes(m.result.status)&&<Cards result={m.result}/>} {m.result&&m.result.consultation_id===session.current&&<RegistrationSuggestions items={m.result.profile_registration_suggestions||m.result.response.profile_registration_suggestions||[]} busy={busy||changes.length>0} handled={handled} onChoose={(change_id,action)=>void approve({change_id},action)}/>} {m.error&&m.request&&m===msgs[msgs.length-1]&&<button className="btn btn-sm" disabled={busy} onClick={()=>void run(m.request!.text,m.request!.answers,true,m.request!.clarificationReply,m.request!.displayText)}>다시 시도</button>}</div></div>)}
        {busy&&<div className="row small muted"><Loader2 size={16}/>상담 요청을 처리하고 있습니다.</div>}
        {pending.length>0&&!changes.length&&<Clarifications questions={pending} busy={busy} onSubmit={(a,natural,display)=>run(natural||'추가 질문에 대한 답변입니다.',a,false,true,display)}/>}
        {changes.length>0&&<div className="card stack" style={{padding:12}}><b>프로필 변경 확인</b>{changes.map(c=><div key={c.change_id}><div className="small">{names[c.field]||c.field}: {typeof c.value==='number'?amount(c.value):'프로필 화면에서 확인'}</div><div className="row"><button className="btn btn-primary btn-sm" disabled={busy||!c.supported} onClick={()=>void approve(c,'approve')}>승인 및 저장</button><button className="btn btn-sm" disabled={busy} onClick={()=>void approve(c,'reject')}>취소</button>{!c.supported&&<Link to="/profile" className="small">프로필 관리</Link>}</div></div>)}</div>}
        {approvalError&&<p className="small" role="alert">{approvalError}</p>}
        {pending.length>0&&last?.status==='partial'&&<p className="xs muted">위 항목에 답하면 미완료 계산을 다시 검토합니다. 다른 질문은 아래 채팅창에서 입력하세요.</p>}
      </div><div className="composer"><div className="composer-box"><textarea value={input} rows={1} maxLength={6000} disabled={!!changes.length} aria-label="질문 입력" placeholder="질문 또는 추가 답변을 입력해 주세요" onChange={e=>setInput(e.target.value)} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();void run(input)}}}/>{busy?<button className="btn btn-primary btn-icon" aria-label="응답 표시 중단" onClick={stop} disabled={!active.current}><Square size={15}/></button>:<button className="btn btn-blue btn-icon" aria-label="전송" disabled={!input.trim()||!!changes.length} onClick={()=>void run(input)}><ArrowUp size={18}/></button>}</div><div className="xs muted" style={{textAlign:'center',marginTop:8}}>상담 결과는 참고용입니다. 최종 가입 및 승인 조건은 공식 기관에서 확인하세요.</div></div>
    </section><aside className="side-panel"><div className="card" style={{padding:16}}><div className="row between"><b><UserRound size={15}/> 내 금융 프로필</b><Link to="/profile" className="btn btn-sm">관리</Link></div>{profileError?<p className="small muted">프로필 조회 실패 · 상담은 별도 확인 후 진행됩니다.</p>:!profile?<p className="small muted">조회 중</p>:<>{[['월 실수령액',amount(f.monthly_net_income_krw)],['세전 연소득',amount(f.annual_gross_income_krw)],['가용 자산',amount(f.available_assets_krw)],['지역',[str(b.region_sido),str(b.region_sigungu)].filter(Boolean).join(' ')||'미확인']].map(([k,v])=><div key={k} className="row between small"><span>{k}</span><b>{v}</b></div>)}</>}</div><div className="card stack" style={{padding:16,gap:8}}><details><summary className="small"><Activity size={15}/> 개발자용 실행 정보</summary>{last?.execution?<><div className="small">{last.execution.route} · {(last.execution.elapsed_ms/1000).toFixed(1)}초 · LLM {last.execution.llm_calls}회</div>{(last.execution.tasks||[]).map(t=><div key={t.task_id} className="small" style={{borderTop:'1px solid var(--border)',paddingTop:5}}>{agentNames[t.agent]||t.agent} · {t.scenario_id||'공통/단일'}{t.candidate_scope?' · 후보 '+t.candidate_scope.candidate_id:''} · {statusNames[t.status]||t.status}</div>)}{last.execution.events?.filter(e=>stageNames[e.name]).map((e,i)=><div key={i} className="row between xs muted"><span>{stageNames[e.name]}{e.status==='failed'?' (실패)':''}</span><span>{(e.elapsed_ms/1000).toFixed(1)}초</span></div>)}</>:<span className="small muted">실제 실행 결과가 여기에 표시됩니다.</span>}</details></div></aside></div>
}
