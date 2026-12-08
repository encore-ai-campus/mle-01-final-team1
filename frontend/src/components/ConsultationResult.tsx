import { useState } from 'react'
import { Link } from 'react-router-dom'
import type { ChatResponse } from '../api/chat'
import { saveConsultationItem, type SavedKind } from '../api/savedConsultations'
import { obj, rows, str, texts, fmt, label, inferUnit, candidateKey, safeUrl, kindLabel, primaryMetrics, groupCalculations, linkedToCard, scenarioName, agentNames, verifiedComparisonRows, coverageReasons, conditionStatusLabel, candidateConditionHeadline, candidateSourceNames, policyCardDetails, type Obj, type CalculationGroup } from './consultationView'
import './consultation-result.css'

function ValueRows({values}:{values:Obj[]}) {
  return <div className="fp-values">{values.map((m,i)=><div key={str(m.metric_id)||i} className="fp-value-row"><span>{label(m.name)}{m.value_kind?' · '+kindLabel(m.value_kind):''}</span><b className="num">{fmt(m.value,m.unit)}</b></div>)}</div>
}
function FieldRows({values}:{values:Obj}) {
  return <div className="fp-values">{Object.entries(values).filter(([,v])=>v===null||['string','number','boolean'].includes(typeof v)).map(([k,v])=><div key={k} className="fp-value-row"><span>{label(k)}</span><b className="num">{fmt(v,inferUnit(k))}</b></div>)}</div>
}
function Notes({values}:{values:string[]}) {
  return values.length?<ul className="fp-notes">{[...new Set(values)].map((v,i)=><li key={i}>{v}</li>)}</ul>:null
}
function SeriesChart({series}:{series:Obj}) {
  const ref=obj(series.ref), points=rows(series.points), timeKey=str(ref.time_key)||'month'
  const columns=rows(ref.columns), preferred=['projected_total_assets_krw','net_worth_krw','remaining_debt_krw','payment_krw','cash_krw','total_benefit_krw','amount_krw']
  const col=preferred.map(k=>columns.find(c=>c.key===k&&c.unit==='KRW')).find(Boolean)||columns.find(c=>c.unit==='KRW')
  if(!col||points.length<2)return null
  const key=str(col.key), xy=points.map(p=>[p[timeKey],p[key]])
  if(!xy.every(pair=>pair.every(v=>typeof v==='number'&&Number.isFinite(v))))return null
  const data=xy as number[][]; if(data.some((p,i)=>i>0&&p[0]<=data[i-1][0]))return null
  const first=data[0],last=data[data.length-1],ymin=Math.min(...data.map(p=>p[1])),ymax=Math.max(...data.map(p=>p[1])),span=ymax-ymin||1
  const x=(v:number)=>8+(v-first[0])/(last[0]-first[0])*284,y=(v:number)=>100-(v-ymin)/span*88
  return <figure className="fp-series"><figcaption><b>{label(key)}</b><span className="small muted">{kindLabel(ref.value_kind)} · 원본 시계열</span></figcaption><svg viewBox="0 0 300 112" role="img" aria-label={`${label(key)} ${fmt(first[1],col.unit)}에서 ${fmt(last[1],col.unit)}`}><line x1="8" y1="100" x2="292" y2="100" stroke="var(--border)"/><polyline fill="none" stroke="var(--primary)" strokeWidth="2.5" points={data.map(p=>`${x(p[0])},${y(p[1])}`).join(' ')}/></svg><div className="row between xs muted"><span>{first[0]}개월 · {fmt(first[1],col.unit)}</span><span>{last[0]}개월 · {fmt(last[1],col.unit)}</span></div></figure>
}
function Calculation({group,dashboard,compact=false}:{group:CalculationGroup;dashboard:unknown;compact?:boolean}) {
  const {calc,metrics}=group
  const series=rows(obj(dashboard).series).filter(s=>obj(s.ref).dashboard_calculation_id===calc.calculation_id&&(obj(s.ref).scenario_id??null)===(calc.scenario_id??null))
  const snaps=rows(obj(dashboard).asset_snapshots).filter(s=>obj(s.ref).dashboard_calculation_id===calc.calculation_id&&(obj(s.ref).scenario_id??null)===(calc.scenario_id??null))
  const goals=rows(obj(dashboard).goals).filter(s=>obj(s.ref).dashboard_calculation_id===calc.calculation_id&&(obj(s.ref).scenario_id??null)===(calc.scenario_id??null))
  const roadmap=rows(obj(dashboard).roadmap).filter(s=>obj(s.ref).dashboard_calculation_id===calc.calculation_id&&(obj(s.ref).scenario_id??null)===(calc.scenario_id??null))
  // A verified unique end-state/goal result can supply a missing headline,
  // but never sum multiple goals or choose among ambiguous snapshots.
  const derived:Obj[]=[]
  for(const list of [snaps,goals])if(list.length===1){const v=obj(list[0].values),ref=obj(list[0].ref);for(const [k,value] of Object.entries(v))if(inferUnit(k)&&value!==null&&value!==undefined&&!metrics.some(m=>m.name===k)&&!derived.some(m=>m.name===k))derived.push({name:k,value,unit:inferUnit(k),value_kind:ref.value_kind??calc.value_kind})}
  const primary=primaryMetrics([...metrics,...derived],calc.tool)
  return <section className="fp-calculation"><div className="fp-calc-head"><b>{str(calc.label)||'재무 계산'}</b><span className="xs muted">{kindLabel(calc.value_kind)}{calc.as_of?' · '+str(calc.as_of):''}</span></div>
    {calc.feasible===false&&<p className="fp-warning">현재 가정에서는 실행 가능한 계획이 아닙니다.</p>}
    {primary.length>0?<div className={'fp-kpis'+(compact?' fp-compact':'')}>{primary.map((m,i)=><div key={str(m.metric_id)||i}><span className="small muted">{label(m.name)} · {kindLabel(m.value_kind)}</span><strong className={i===0?'fp-kpi-main num':'fp-kpi-sub num'}>{fmt(m.value,m.unit)}</strong></div>)}</div>:metrics.length>0?<ValueRows values={metrics}/>:null}
    {!compact&&series.map((s,i)=><SeriesChart key={str(obj(s.ref).series_id)||i} series={s}/>)}
    <details className="fp-details"><summary>계산 조건 및 상세 결과</summary><FieldRows values={obj(calc.inputs)}/>{primary.length>0&&<ValueRows values={metrics}/>}<Notes values={[...texts(calc.assumptions),...texts(calc.warnings)]}/>{compact&&series.map((s,i)=><SeriesChart key={str(obj(s.ref).series_id)||i} series={s}/>)}{[...snaps,...goals,...roadmap].map((s,i)=><div key={i}><b className="small">{i<snaps.length?'예상 자산 구성':'목표별 계산'}{obj(s.ref).goal_ref?' · '+str(obj(s.ref).goal_ref):''}</b><FieldRows values={obj(s.values)}/></div>)}</details>
    {texts(calc.warnings).length>0&&<Notes values={texts(calc.warnings)}/>}
  </section>
}
function SaveControls({action,result,groups,busy}:{action:Obj;result:ChatResponse;groups:CalculationGroup[];busy:boolean}) {
  const [pending,setPending]=useState(false),[receipt,setReceipt]=useState<string[]>([]),[error,setError]=useState(''),[chosen,setChosen]=useState('')
  const options=rows(action.plan_options).filter(o=>groups.some(g=>g.calc.calculation_id===o.calculation_id))
  const [showPlan,setShowPlan]=useState(false)
  const option=options.find(o=>o.calculation_id===chosen)||options[0],plan=groups.find(g=>g.calc.calculation_id===option?.calculation_id)
  async function save(kind:SavedKind,cid?:string){if(!result.consultation_id||pending||busy)return;setPending(true);setError('');try{await saveConsultationItem(result.consultation_id,str(action.save_ref),kind,cid);setReceipt(p=>[...p,kind==='interested'?'interest':cid||''])}catch(e){setError(e instanceof Error?e.message:'저장 실패')}finally{setPending(false)}}
  if(!str(action.save_ref)||!result.consultation_id)return null
  return <div className="fp-save-controls"><button type="button" className="btn btn-sm" disabled={busy||pending||receipt.includes('interest')} onClick={()=>void save('interested')}>{receipt.includes('interest')?'관심 등록됨':'관심 등록'}</button>{options.length>0&&<button type="button" className="btn btn-sm" disabled={busy||pending} onClick={()=>setShowPlan(!showPlan)}>계획 저장</button>}
    {showPlan&&plan&&<div className="fp-plan-confirm"><label className="small">저장할 독립 계산<select className="input" value={str(option?.calculation_id)} onChange={e=>setChosen(e.target.value)}>{options.map((o,i)=><option key={str(o.calculation_id)} value={str(o.calculation_id)}>{str(o.label)||'계산'} · {i+1}</option>)}</select></label><FieldRows values={obj(plan.calc.inputs)}/><ValueRows values={primaryMetrics(plan.metrics,plan.calc.tool)}/><p className="xs muted">예정 계획으로만 저장합니다. 실제 자산·가입 내역은 변경하지 않습니다.</p><button className="btn btn-primary btn-sm" disabled={busy||pending||receipt.includes(str(option?.calculation_id))} onClick={()=>void save('planned',str(option?.calculation_id))}>{receipt.includes(str(option?.calculation_id))?'계획 저장됨':'이 계획 저장 확인'}</button></div>}
    {error&&<p role="alert" className="fp-warning">{error}</p>}</div>
}
function CandidateCard({card,result,groups,busy,registerBlocked,onRegister}:{card:Obj;result:ChatResponse;groups:CalculationGroup[];busy:boolean;registerBlocked:boolean;onRegister:(card:Obj)=>void}) {
  const r=obj(result.response),a=obj(card.key_attributes),cond=obj(card.condition_assessment), url=safeUrl(card.official_url)||safeUrl(card.application_url),key=candidateKey(card.ref)
  const action=rows(r.saved_item_actions).find(x=>x.candidate_key===key)||{}
  const rates=rows(a.rate_options)
  const sources=candidateSourceNames(card)
  const policy = card.agent === 'policy' ? policyCardDetails(card) : null
  const applicationUrl = policy ? safeUrl(card.application_url) : undefined
  const policyReferences = policy?.referenceUrls.filter(href => href !== applicationUrl) || []
  const displayedDate = policy ? (policy.updatedOn ? `자료 수정일 ${policy.updatedOn}` : '')
    : card.as_of ? `자료 기준 ${str(card.as_of)}` : '자료 기준일 미확인'
  return <article className="card fp-candidate">
    <div className="fp-candidate-title">
      <span className="xs muted">{str(card.institution_name)||agentNames[str(card.agent)]}</span>
      <b>{str(card.name)}</b>
      {card.selected_for_answer===false && <span className="xs muted">검수 통과 검색 후보 · 최종 답변에서 별도 선택하지 않음</span>}
      {displayedDate && <span className="xs muted">{displayedDate}</span>}
    </div>
    {policy && <div className="fp-policy-facts">
      {policy.support && <div className="fp-policy-support"><b>지원 내용</b><div>{policy.support}</div></div>}
      <dl>
        {policy.applicationPeriod && <div><dt>신청 기간</dt><dd>{policy.applicationPeriod}</dd></div>}
        {policy.age && <div><dt>연령 조건</dt><dd>{policy.age}</dd></div>}
        {policy.income && <div><dt>소득 조건</dt><dd>{policy.income}</dd></div>}
      </dl>
    </div>}
    {rates.length>0&&<div className="fp-rate">{rates.slice(0,3).map((rate,i)=><div key={i} className="fp-rate-preview"><span className="xs muted">{fmt(obj(rate.term_months).value,obj(rate.term_months).unit)}{rates.length>1?' · 공시 옵션 '+(i+1):''}</span>{['base_rate','max_rate','average_rate','min_rate'].filter(k=>obj(rate[k]).value!=null).map(k=><div className="fp-value-row" key={k}><span>{label(k)}</span><strong className="num">{fmt(obj(rate[k]).value,obj(rate[k]).unit)}</strong></div>)}</div>)}{rates.length>3&&<span className="xs muted">나머지 옵션은 상세 정보에서 확인</span>}{(cond.preferential_rate_caveat===true||(cond.preferential_rate_caveat===undefined&&rates.some(o=>obj(o.max_rate).value!=null)))&&<span className="xs muted">최고금리는 공시 금리이며 실제 적용금리와 다를 수 있습니다.</span>}</div>}
    <div className="fp-condition small">{candidateConditionHeadline(card)}</div>
    {sources.length>0&&<p className="xs muted">출처 · {sources.map((name,index)=><span key={name}>
      {index>0&&' · '}{name==='금융감독원 금융상품통합비교공시'
        ? <a href="https://finlife.fss.or.kr/finlife/main/main.do?menuNo=700000" target="_blank" rel="noopener noreferrer">{name}</a>
        : name}
    </span>)}</p>}
    {policy && (applicationUrl || url || policyReferences.length > 0) && <div className="fp-policy-links">
      {applicationUrl && <a className="btn btn-sm" href={applicationUrl} target="_blank" rel="noopener noreferrer">신청 페이지</a>}
      {!applicationUrl && url && <a className="btn btn-sm" href={url} target="_blank" rel="noopener noreferrer">공식 정보</a>}
      {policyReferences.filter(href => href !== url).map((href, index, links) =>
        <a key={href} className="btn btn-sm" href={href} target="_blank" rel="noopener noreferrer">
          {links.length > 1 ? `참고 공고 ${index + 1}` : '참고 공고'}
        </a>)}
    </div>}
    {groups.map(g=><Calculation key={str(g.calc.calculation_id)} group={g} dashboard={r.dashboard} compact/>)}
    <details className="fp-details"><summary>{policy ? '정책 상세 정보' : '상품 상세 정보'}</summary>
      {policy && <div className="fp-policy-original">
        {policy.benefits.map(benefit => <div key={benefit}><b>지원 원문</b><p>{benefit}</p></div>)}
        {policy.policyDescription && !policy.benefits.includes(policy.policyDescription)
          && <div><b>정책 설명</b><p>{policy.policyDescription}</p></div>}
        {policy.applicationMethod && <div><b>신청 방법</b><p>{policy.applicationMethod}</p></div>}
      </div>}
      {rates.map((o,i)=><div key={i} className="fp-rate-option"><span className="xs muted">{str(o.rate_option_id)?'공시 옵션 '+(i+1):'금리 정보'}</span><ValueRows values={['term_months','base_rate','max_rate','min_rate','average_rate'].filter(k=>o[k]!==undefined).map(k=>({name:k,...obj(o[k])}))}/></div>)}<ValueRows values={['monthly_limit_krw','principal_limit_krw'].filter(k=>a[k]!==undefined).map(k=>({name:k,...obj(a[k])}))}/>{str(card.summary_reason)&&<p className="small">{str(card.summary_reason)}</p>}{rows(cond.conditions).map((c,i)=><div key={i} className="fp-condition-line"><b>{str(c.label)||str(c.field)}</b><div className="small muted">{conditionStatusLabel(c.status)}</div>{str(c.source_text)&&<p className="small">{str(c.source_text)}</p>}</div>)}{str(cond.note)&&<p className="xs muted">{str(cond.note)}</p>} {!policy&&url&&<a className="btn btn-sm" href={url} target="_blank" rel="noopener noreferrer">공식 정보 확인</a>}<button type="button" className="btn btn-sm" disabled={busy||registerBlocked} onClick={()=>onRegister(card)}>이미 가입·수혜 중이라면 등록 상담</button></details>
    <div className="fp-card-actions"><SaveControls action={action} result={result} groups={groups} busy={busy}/></div>
  </article>
}
function Comparison({comparisons}:{comparisons:Obj[]}) {
  if(!comparisons.length)return null
  return <details className="card fp-details"><summary>상세 후보·시나리오 비교</summary>{comparisons.map((c,i)=><section key={i}><b>{c.kind==='candidate'?'후보 비교':'시나리오 비교'}</b><p className="xs muted">{c.status==='side_by_side_only'||c.status==='not_comparable'?'비교 조건이 달라 직접 순위 또는 차액을 산정하지 않습니다.':'동일 기준과 검증된 비교 자료만 표시합니다.'}</p>{(c.kind==='candidate'?rows(c.groups):[c]).map((g,j)=><div key={j} className="fp-table"><table><thead><tr><th>항목</th>{rows(g.columns).map((col,k)=><th key={k}>{str(col.name)||str(col.label)}<div className="xs muted">{str(col.as_of)}</div></th>)}</tr></thead><tbody>{rows(g.rows).map((r,k)=><tr key={k}><th scope="row">{label(r.name)}</th>{rows(r.cells).map((cell,l)=><td key={l}>{fmt(obj(cell.metric).value,obj(cell.metric).unit)}</td>)}</tr>)}</tbody></table>{!rows(g.rows).length&&<p className="small muted">동일 기준의 비교 지표가 없습니다.</p>}</div>)}</section>)}</details>
}
function CoverageDetails({coverage,dashboard}:{coverage:Obj;dashboard:unknown}) {
  if(coverage.status!=='partial')return null
  const tasks=rows(coverage.tasks).filter(t=>t.status!=='covered')
  return <details className="card fp-details"><summary>상담 확인 범위 · 일부 미완료</summary><p className="small muted">전체 요청이 완료된 것은 아닙니다. 확인되지 않은 정보는 확정 결과로 표시하지 않습니다.</p>{tasks.map((t,i)=><div className="fp-condition-line" key={str(t.task_id)||i}><b className="small">{agentNames[str(t.agent)]||'작업'}{t.scenario_id?' · '+scenarioName(t.scenario_id,dashboard):''}</b><p className="small muted">{coverageReasons(t.reason_codes).join(' · ')}</p></div>)}</details>
}
function VerifiedComparisons({dashboard}:{dashboard:unknown}) {
  const d=obj(dashboard),view=obj(d.verified_comparison_view),groups=verifiedComparisonRows(dashboard)
  const verifiedGroups=rows(view.groups)
  if(!groups.length&&!verifiedGroups.length)return null
  const catalog=rows(d.candidate_catalog)
  const name=(key:string)=>{const c=catalog.find(x=>candidateKey(x.ref)===key);return c?[str(c.institution_name),str(c.name)].filter(Boolean).join(' · '):'검증 후보'}
  const calculationGroups=groupCalculations(dashboard).groups
  return <details className="card fp-details"><summary>검증된 독립 계산 및 동일 기준 비교</summary>{groups.map((g,i)=><section key={i} className="fp-section-text"><b className="small">{label(g.group.name)} · {scenarioName(g.group.scenario_id,dashboard)} · {fmt(g.group.term_months,'month')} · {str(g.group.as_of)}</b><FieldRows values={obj(g.group.contribution_basis)}/>{g.cells.map((cell,j)=><div className="fp-value-row" key={j}><span>{name(cell.candidateKey)} · {kindLabel(cell.metric.value_kind)}</span><b className="num">{fmt(cell.metric.value,cell.metric.unit)}</b></div>)}</section>)}{verifiedGroups.map((g,i)=>{const calc=calculationGroups.find(c=>c.calc.calculation_id===g.calculation_id&&(c.calc.scenario_id??null)===(g.scenario_id??null));if(!calc)return null;const ids=texts(g.metric_ids),metrics=calc.metrics.filter(m=>ids.includes(str(m.metric_id)));if(!metrics.length)return null;return <section className="fp-section-text" key={str(g.calculation_id)||i}><b className="small">{str(calc.calc.label)||'검증된 계산'} · {scenarioName(g.scenario_id,dashboard)}</b><p className="xs muted">{texts(calc.calc.candidate_refs).map(name).join(' / ')} {str(calc.calc.as_of)}</p><ValueRows values={metrics}/></section>})}<p className="xs muted">{str(view.note)||'서로 다른 기준의 수치를 직접 비교하지 않습니다.'}</p></details>
}
function ContractSuggestion({suggestion,busy,receipt,onApprove}:{suggestion:Obj;busy:boolean;receipt?:string;onApprove:(id:string,action:'approve'|'reject')=>void}){
  const id=str(suggestion.change_id)
  if(!/^suggestion_[0-9a-f]{32}$/.test(id)||suggestion.blocking!==false||suggestion.status!=='suggested'||suggestion.operation!=='create')return null
  const fields=['product_name','policy_name','institution_name','product_type','liability_type','status','principal_krw','original_principal_krw','balance_krw','monthly_contribution_krw','monthly_payment_krw','annual_rate_pct','amount_krw','opened_at','maturity_date','start_date','end_date']
  const enums:Record<string,string>={active:'이용 중',receiving:'수령 중',savings:'적금',deposit:'예금',rent_loan:'전세대출',credit_loan:'신용대출',mortgage:'주택담보대출'}
  const values=Object.fromEntries(Object.entries(obj(suggestion.proposed_value)).filter(([k])=>fields.includes(k)).map(([k,v])=>[k,enums[str(v)]||v]))
  return <section className="card fp-approval"><b>실제 계약 정보 등록 제안 (선택)</b><p className="small muted">사용자 진술을 기준으로 제안된 변경입니다. 금융기관에서 확인한 계약 정보가 아니며, 승인할 때만 기존 프로필에 저장합니다. 승인하지 않아도 상담할 수 있습니다.</p>{Object.entries(values).map(([k,v])=><div className="fp-value-row" key={k}><span>{k==='annual_rate_pct'?'실제 약정금리':label(k)}</span><b>{fmt(v,k==='annual_rate_pct'?'%/year':inferUnit(k))}</b></div>)}{texts(suggestion.missing_fields).length>0&&<p className="xs muted">아직 미확인: {texts(suggestion.missing_fields).map(label).join(', ')}</p>}{receipt?<b className="small">{receipt==='approved'?'승인 및 저장 완료':'등록 취소됨'}</b>:<div className="row"><button className="btn btn-primary btn-sm" disabled={busy} onClick={()=>onApprove(id,'approve')}>확인 후 승인</button><button className="btn btn-sm" disabled={busy} onClick={()=>onApprove(id,'reject')}>등록하지 않기</button><Link className="small" to="/profile">프로필 관리</Link></div>}</section>
}
export default function ConsultationResult({result,busy,activeSession,registerBlocked,onRegister,handled,onApprove}:{result:ChatResponse;busy:boolean;activeSession:boolean;registerBlocked:boolean;onRegister:(card:Obj)=>void;handled:Record<string,string>;onApprove:(id:string,action:'approve'|'reject')=>void}){
  const r=obj(result.response),dashboard=r.dashboard,cards=rows(r.candidate_cards),{groups,unlinked,invalid}=groupCalculations(dashboard),summary=str(r.summary),sections=rows(r.sections),warnings=texts(r.warnings)
  const coverage=obj(r.objective_coverage||obj(dashboard).objective_coverage)
  const grouped=new Map<string,Obj[]>()
  for(const card of cards){const key=JSON.stringify([card.scenario_id??null,card.agent]);grouped.set(key,[...(grouped.get(key)||[]),card])}
  const standalone=groups.filter(g=>!cards.some(c=>linkedToCard(g,c)))
  const hasVisual=cards.length>0||groups.length>0||unlinked.length>0
  return <div className="fp-result">
    <div className="card fp-summary"><div className="xs muted">{result.status==='partial'?'부분 완료 · 검증된 범위':'상담 결과'}</div><div className="fp-summary-text">{hasVisual&&summary?summary:result.response.answer}</div>{(result.status==='partial'||coverage.status==='partial')&&<div className="fp-warning">일부 요청 또는 조건은 확인되지 않았습니다. 검증된 범위만 표시합니다.</div>}</div>
    {!activeSession&&cards.length>0&&<p className="xs muted">이전 상담 결과입니다. 저장하거나 등록하려면 현재 상담에서 다시 확인해 주세요.</p>}
    {Array.from(grouped.entries()).map(([key,list])=><section className="fp-candidate-group" key={key}><h3>{agentNames[str(list[0].agent)]||'후보'}{list[0].scenario_id?' · '+scenarioName(list[0].scenario_id,dashboard):''}</h3><div className={'fp-grid fp-grid-'+Math.min(list.length===4?2:list.length,3)}>{list.map((c,i)=><CandidateCard key={candidateKey(c.ref)||i} card={c} result={result} groups={groups.filter(g=>linkedToCard(g,c))} busy={busy||!activeSession} registerBlocked={registerBlocked} onRegister={onRegister}/>)}</div></section>)}
    {standalone.length>0&&<section><h3>검증된 재무 계산</h3><div className="fp-grid fp-grid-auto">{standalone.map(g=><div key={str(g.calc.calculation_id)} className="card fp-general"><span className="xs muted">{scenarioName(g.calc.scenario_id,dashboard)}{texts(g.calc.candidate_refs).length>1?' · 복합 계산':''}</span><Calculation group={g} dashboard={dashboard}/></div>)}</div></section>}
    {invalid.length>0&&<div className="fp-warning" role="status">계산 참조 또는 시나리오가 일치하지 않는 일부 지표는 표시에서 제외했습니다.</div>}
    {unlinked.length>0&&<details className="card fp-details" open={!groups.length}><summary>추가 검증 지표</summary>{unlinked.map((m,i)=><div key={str(m.metric_id)||i} className="fp-value-row"><span>{label(m.name)} · {scenarioName(m.scenario_id,dashboard)} · {kindLabel(m.value_kind)}</span><b>{fmt(m.value,m.unit)}</b></div>)}</details>}
    {hasVisual&&summary&&sections.length>0&&<details className="card fp-details" open={sections.length<=3&&sections.reduce((n,s)=>n+str(s.title).length+str(s.body).length,0)<=320}><summary>피니의 상세 설명 및 판단 근거</summary>{sections.map((s,i)=><section key={i} className="fp-section-text"><b>{str(s.title)}</b><p>{str(s.body)}</p></section>)}</details>}
    <Comparison comparisons={rows(r.comparisons)}/>
    <CoverageDetails coverage={coverage} dashboard={dashboard}/>
    <VerifiedComparisons dashboard={dashboard}/>
    {hasVisual&&warnings.length>0&&<div className="card fp-cautions"><b>확인 사항</b><Notes values={warnings}/></div>}
    {activeSession&&rows(result.profile_registration_suggestions||r.profile_registration_suggestions).map((s,i)=><ContractSuggestion key={str(s.change_id)||i} suggestion={s} busy={busy} receipt={handled[str(s.change_id)]} onApprove={onApprove}/>)}
  </div>
}
