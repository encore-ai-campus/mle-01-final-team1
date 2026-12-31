import { useState, type ReactNode } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import type { ChatResponse, ProductFactCard, ProductFactRateField } from '../api/chat'
import { saveConsultationItem } from '../api/savedConsultations'
import { useStore } from '../store'
import { policyChecklistGroup } from './policyChecklist'
import { obj, rows, str, texts, fmt, label, inferUnit, candidateKey, safeUrl, kindLabel, primaryMetrics, groupCalculations, candidateRate, candidateAmounts, rateBasisLabel, linkedToCard, scenarioName, agentNames, verifiedComparisonRows, coverageReasons, conditionStatusLabel, candidateConditionHeadline, candidateSourceNames, policyCardDetails, type Obj, type CalculationGroup } from './consultationView'
import { adviceNarrative, separateCalculationNotes } from './adviceNarrative'
import { bodyLines, compactWarnings, contractDecision, dedupeCalculations, mentionedCandidate, sharedBasis, splitTags, type ContractDecision, type TextPiece } from './resultDisplay'
import './consultation-result.css'
import { splitConditions } from '../data/conditions'
import { cardInfoId, detailPath, rememberCard } from '../data/cardInfo'
import { CheckCircle2, FileText, HelpCircle, XCircle } from 'lucide-react'

// 조건 상태 → 데모 배지 색 (문구는 conditionStatusLabel 그대로 사용)
type Tone = 'ok' | 'check' | 'fail' | 'unknown'
const toneMeta: Record<Tone, { cls: string; color: string; Icon: typeof CheckCircle2 }> = {
  ok: { cls: 'b-green', color: 'var(--green)', Icon: CheckCircle2 },
  check: { cls: 'b-amber', color: 'var(--amber)', Icon: HelpCircle },
  fail: { cls: 'b-red', color: 'var(--red)', Icon: XCircle },
  unknown: { cls: 'b-gray', color: 'var(--text-3)', Icon: HelpCircle },
}
function conditionTone(status: unknown): Tone {
  const s = str(status)
  if (['satisfied', 'no_restriction', 'no_preferential_condition', 'no_limit'].includes(s)) return 'ok'
  if (s === 'not_satisfied') return 'fail'
  if (['needs_check', 'ambiguous', 'source_unresolved'].includes(s)) return 'check'
  return 'unknown'
}
function headlineTone(card: Obj): Tone {
  const e = obj(card.eligibility), cond = obj(card.condition_assessment), tones = rows(cond.conditions).map(c => conditionTone(c.status))
  if (e.status === 'ineligible' || tones.includes('fail')) return 'fail'
  if (tones.includes('check') || (cond.assessment_scope !== 'catalog_record' && e.status !== 'eligible')) return 'check'
  return 'ok'
}
function ConditionBadge({ status }: { status: unknown }) {
  const { cls, Icon } = toneMeta[conditionTone(status)]
  return <span className={`badge ${cls}`}><Icon size={13} />{conditionStatusLabel(status)}</span>
}
function ToneIcon({ tone }: { tone: Tone }) {
  const { color, Icon } = toneMeta[tone]
  return <Icon size={16} color={color} style={{ flexShrink: 0 }} />
}

function ValueRows({values,baseKind}:{values:Obj[];baseKind?:unknown}) {
  return <div className="fp-values">{values.map((m,i)=><div key={str(m.metric_id)||i} className="fp-value-row"><span>{label(m.name)}{m.value_kind&&m.value_kind!==baseKind?' · '+kindLabel(m.value_kind):''}</span><b className="num">{fmt(m.value,m.unit)}</b></div>)}</div>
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
  const detailMetrics=metrics.filter(m=>!primary.includes(m))
  const notes=separateCalculationNotes(texts(calc.assumptions),texts(calc.warnings))
  return <section className="fp-calculation"><div className="fp-calc-head"><b>{str(calc.label)||'재무 계산'}{rateBasisLabel(calc.rate_basis)?' · '+rateBasisLabel(calc.rate_basis):''}</b><span className="xs muted">{kindLabel(calc.value_kind)}{calc.as_of?' · '+str(calc.as_of):''}</span></div>
    {calc.feasible===false&&<p className="fp-warning">현재 가정에서는 실행 가능한 계획이 아닙니다.</p>}
    {primary.length>0?<div className={'fp-kpis'+(compact?' fp-compact':'')}>{primary.map((m,i)=><div key={str(m.metric_id)||i}><span className="small muted">{label(m.name)}{m.value_kind&&m.value_kind!==calc.value_kind?' · '+kindLabel(m.value_kind):''}</span><strong className={i===0?'fp-kpi-main num':'fp-kpi-sub num'}>{fmt(m.value,m.unit)}</strong></div>)}</div>:metrics.length>0?<ValueRows values={metrics} baseKind={calc.value_kind}/>:null}
    {!compact&&series.map((s,i)=><SeriesChart key={str(obj(s.ref).series_id)||i} series={s}/>)}
    <details className="fp-details"><summary>계산 조건 및 상세 결과</summary><FieldRows values={obj(calc.inputs)}/>{primary.length>0&&detailMetrics.length>0&&<ValueRows values={detailMetrics} baseKind={calc.value_kind}/>}<Notes values={notes.assumptions}/>{compact&&series.map((s,i)=><SeriesChart key={str(obj(s.ref).series_id)||i} series={s}/>)}{[...snaps,...goals,...roadmap].map((s,i)=><div key={i}><b className="small">{i<snaps.length?'예상 자산 구성':'목표별 계산'}{obj(s.ref).goal_ref?' · '+str(obj(s.ref).goal_ref):''}</b><FieldRows values={obj(s.values)}/></div>)}</details>
    <Notes values={notes.warnings}/>
  </section>
}
function SaveControls({ action, result, groups, busy, productName }: {
  action: Obj
  result: ChatResponse
  groups: CalculationGroup[]
  busy: boolean
  productName: string
}) {
  const navigate = useNavigate()
  const [pending, setPending] = useState(false)
  const [registered, setRegistered] = useState(false)
  const [error, setError] = useState('')
  const [selectedCalculation, setSelectedCalculation] = useState('')
  const saveRef = str(action.save_ref)
  const consultationId = result.consultation_id
  const canSetGoal = rows(action.plan_options).some(option =>
    groups.some(group => group.calc.calculation_id === option.calculation_id && group.calc.tool === 'calculate_savings_maturity'),
  )
  const goalPlans = rows(action.plan_options).flatMap(option =>
    groups.filter(group => group.calc.calculation_id === option.calculation_id && group.calc.tool === 'calculate_savings_maturity')
      .map(group => ({ option, group })),
  )

  if (!saveRef || !consultationId) return null

  async function saveInterest() {
    if (!consultationId || pending || busy || registered) return
    setPending(true)
    setError('')
    try {
      await saveConsultationItem(consultationId, saveRef, 'interested')
      setRegistered(true)
    } catch (error) {
      setError(error instanceof Error ? error.message : '저장 실패')
    } finally {
      setPending(false)
    }
  }

  return (
    <div className="fp-save-controls">
      <button type="button" className="btn btn-sm" disabled={busy || pending || registered} onClick={() => void saveInterest()}>
        {registered ? '관심 등록됨' : '관심 등록'}
      </button>
      {canSetGoal && (
        <>
        {goalPlans.length > 1 && <select className="select" aria-label="목표에 사용할 계산 결과" value={selectedCalculation} onChange={e => setSelectedCalculation(e.target.value)}>
          <option value="">계산 조건 선택</option>
          {goalPlans.map(({ option, group }) => <option key={str(group.calc.calculation_id)} value={str(group.calc.calculation_id)}>{str(option.label) || str(group.calc.label) || '적금 계산'}</option>)}
        </select>}
        <button type="button" className="btn btn-sm" disabled={busy || pending} onClick={() => {
          const selected = goalPlans.length === 1 ? goalPlans[0] : goalPlans.find(({ group }) => group.calc.calculation_id === selectedCalculation)
          if (!selected) return setError('목표에 사용할 계산 조건을 선택해 주세요.')
          const { group } = selected
          navigate('/goals?new=1', { state: {
            goalPlanDraft: {
              consultationId, saveRef, calculationId: str(group.calc.calculation_id),
              productName,
              inputs: obj(group.calc.inputs), metrics: group.metrics,
            },
          } })
        }}>
          목표 설정
        </button>
        </>
      )}
      {error && <p role="alert" className="fp-warning">{error}</p>}
    </div>
  )
}
const productFactRateFields: ProductFactRateField[] = ['base_rate', 'max_rate', 'min_rate', 'average_rate']
const productFactDetailLabels: Record<string, string> = {
  eligible_member: '가입 대상',
  join_method: '가입 방법',
  min_subscription_amount_krw: '최소 가입금액',
  special_condition: '우대 조건',
  early_termination_terms: '중도해지 조건',
  early_repayment_terms: '중도상환 조건',
  repayment_method: '상환 방법',
}

function ProductLookupCard({ card }: { card: ProductFactCard }) {
  const months = new Set(card.rate_options.map(option => option.disclosure_month))
  const sharedMonth = months.size === 1 ? card.rate_options[0].disclosure_month : ''
  const disclosure = (month: string) => `${month.slice(0, 4)}년 ${Number(month.slice(4))}월 공시`
  const details = card.details.filter(entry => entry.field in productFactDetailLabels)
  const note = card.details.find(entry => entry.field === 'additional_note')
  return <article className="card fp-candidate fp-product-lookup">
    <div className="fp-candidate-title">
      {card.institution_name && <span className="xs muted">{card.institution_name}</span>}
      <b>{card.name}</b>
    </div>
    {card.rate_options.length > 0 && <div className="fp-product-rates">
      <div className="fp-product-rates-title">
        <b>공시 금리</b>
        {sharedMonth && <span className="xs muted">{disclosure(sharedMonth)}</span>}
      </div>
      <div className="fp-product-rate-grid">
        {card.rate_options.map(option => {
          const types = [option.rate_type, option.saving_type, option.repayment_type].filter(Boolean).join(' · ')
          return <div key={option.rate_option_id} className="fp-rate fp-product-rate">
            {option.term_months && <b>{fmt(option.term_months, 'month')}</b>}
            {types && <span className="xs muted">{types}</span>}
            {!sharedMonth && <span className="xs muted">{disclosure(option.disclosure_month)}</span>}
            {productFactRateFields.map(field => {
              const value = option.rates[field]
              if (value === undefined) return null
              const title = field === 'average_rate' && option.rate_bases?.average_rate === 'average_new_loans'
                ? '신규 대출 평균금리' : label(field)
              return <div className="fp-value-row" key={field}><span>{title}</span><strong className="num">{fmt(value, '%/year')}</strong></div>
            })}
            {option.average_rate_status === 'not_provided' && <span className="xs muted">평균금리 미제공</span>}
          </div>
        })}
      </div>
    </div>}
    {details.length > 0 && <dl className="fp-product-details">{details.map(({field,value}) =>
      <div key={field}><dt>{productFactDetailLabels[field]}</dt><dd>{fmt(value, inferUnit(field))}</dd></div>
    )}</dl>}
    {note && <details className="fp-product-note">
      <summary>상품 공시 상세</summary>
      <p>{note.value}</p>
    </details>}
  </article>
}

function CatalogueFieldRows({fields,includeMissing=false}:{fields:unknown;includeMissing?:boolean}) {
  const values=rows(fields).filter(f=>includeMissing||f.value!=null||f.status==='unknown')
  if(!values.length)return null
  return <div>{values.map(f=>{
    const url=safeUrl(f.value), value=f.value
    const text=value==null?(f.status==='unknown'?'미확인':'공시 미기재'):Array.isArray(value)?texts(value).join(' / '):typeof value==='boolean'?(value?'예':'아니오'):typeof value==='number'&&f.unit?fmt(value,f.unit):String(value)
    return <div key={str(f.field)} className="fp-value-row" style={{alignItems:'flex-start',gap:12}}><span>{str(f.label)}</span><span style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere',textAlign:'right',maxWidth:'72%'}}>{(str(f.field).endsWith('_url')||str(f.field).startsWith('reference_url_'))&&url?<a href={url} target="_blank" rel="noopener noreferrer">링크 열기</a>:text}{f.status==='truncated'?' (일부 표시)':f.status==='unknown'&&value!=null?' (미확인)':''}</span></div>
  })}</div>
}

function CandidateCatalogueDetails({details}:{details:Obj}) {
  if(details.schema_version!=='candidate_display.v1'||details.usage!=='display_only')return null
  const options=rows(details.all_rate_options),benefits=rows(details.benefits)
  return <div className="fp-section-text">
    <b className="small">추가 공시 정보</b>
    <p className="xs muted">검색된 동일 자료의 표시 전용 정보입니다. 미기재는 제한 없음이나 확정 자격을 의미하지 않습니다.</p>
    <CatalogueFieldRows fields={details.fields}/>
    <CatalogueFieldRows fields={details.disclosure_fields}/>
    {options.length>0&&<details className="fp-details"><summary>공시 금리 옵션 ({options.length}개)</summary><p className="xs muted">선정 옵션 외 금리는 참고용입니다. 실제 계산 적용값은 재무계산 결과를 확인하세요.</p>{options.map(o=><div key={str(o.rate_option_id)} className="fp-rate-option"><b className="small">{o.selected_for_calculation===true?'검색 선정 옵션':'참고용 공시 옵션'}</b><CatalogueFieldRows fields={o.fields}/></div>)}{Number(details.options_omitted)>0&&<p className="xs muted">표시 한도 또는 유효성 검사로 일부 옵션이 생략되었습니다.</p>}</details>}
    {benefits.map(b=><div className="fp-rate-option" key={str(b.benefit_id)}><b className="small">지원 상세 원문</b><CatalogueFieldRows fields={b.fields}/></div>)}
    {Number(details.benefits_omitted)>0&&<p className="xs muted">일부 지원 정보가 생략되었습니다.</p>}
    <details className="fp-details"><summary>미기재 및 미확인 항목</summary><CatalogueFieldRows fields={rows(details.fields).filter(f=>f.value==null||f.status==='unknown')} includeMissing/><CatalogueFieldRows fields={rows(details.disclosure_fields).filter(f=>f.value==null||f.status==='unknown')} includeMissing/></details>
  </div>
}

function CandidateCard({card,result,groups,busy,registerBlocked,onRegister}:{card:Obj;result:ChatResponse;groups:CalculationGroup[];busy:boolean;registerBlocked:boolean;onRegister:(card:Obj)=>void}) {
  const { addChecklist, checklist } = useStore()
  const r=obj(result.response),a=obj(card.key_attributes),cond=obj(card.condition_assessment), url=safeUrl(card.official_url)||safeUrl(card.application_url),key=candidateKey(card.ref)
  const action=rows(r.saved_item_actions).find(x=>x.candidate_key===key)||{}
  const catalog=rows(obj(r.dashboard).candidate_catalog).find(c=>key&&candidateKey(c.ref)===key&&(c.scenario_id??null)===(card.scenario_id??null))
  const displayDetails=obj(catalog?.display_details)
  const rates=rows(a.rate_options)
  const navigate=useNavigate()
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
    {rates.length>0&&<div className="fp-rate">{rates.slice(0,3).map((rate,i)=><div key={i} className="fp-rate-preview"><span className="xs muted">{fmt(obj(rate.term_months).value,obj(rate.term_months).unit)}{rates.length>1?' · 공시 옵션 '+(i+1):''}</span>{/* 우대조건 충족 여부는 판정하지 않는다. 최고금리는 공시값 그대로 '우대조건 충족 시'로 표시한다 */}{['base_rate','max_rate','average_rate','min_rate'].filter(k=>obj(rate[k]).value!=null).map(k=><div className="fp-value-row" key={k}><span>{label(k)}{k==='max_rate'&&obj(rate.base_rate).value!=null?' (우대조건 충족 시)':''}</span><strong className="num">{fmt(obj(rate[k]).value,obj(rate[k]).unit)}</strong></div>)}</div>)}{rates.length>3&&<span className="xs muted">나머지 옵션은 상세 정보에서 확인</span>}</div>}
    {(()=>{const pref=rows(cond.conditions).find(c=>c.field==='special_condition'&&str(c.source_text).trim());if(!pref||card.agent==='policy')return null;const list=splitConditions(str(pref.source_text));return <div className="fp-pref"><b className="small">우대조건</b><ol className="pref-list">{list.slice(0,4).map((t,k)=><li key={k}><span className="n">{k+1}</span><span>{t}</span></li>)}</ol>{list.length>4&&<span className="xs muted">외 {list.length-4}개 조건은 상품 상세 정보에서 확인</span>}<span className="xs muted">조건 충족 여부와 적용 금리는 가입 금융기관에서 확인하세요.</span></div>})()}
    <div className="fp-condition small row" style={{ gap: 7, alignItems: 'flex-start' }}><ToneIcon tone={headlineTone(card)}/><span>{candidateConditionHeadline(card)}</span></div>
    {sources.length>0&&<div className="source"><FileText size={15} style={{ marginTop: 1, color: 'var(--text-3)', flexShrink: 0 }}/><div style={{ flex: 1, minWidth: 0 }}><div className="faint">출처</div><div style={{ fontWeight: 600 }}>{sources.map((name,index)=><span key={`${name}-${index}`}>
      {index>0&&' · '}{name==='금융감독원 금융상품통합비교공시'
        ? <a href="https://finlife.fss.or.kr/finlife/main/main.do?menuNo=700000" target="_blank" rel="noopener noreferrer">{name}</a>
        : name}
    </span>)}</div></div></div>}
    <div className="fp-policy-links">
      <button type="button" className="btn btn-sm btn-primary" onClick={()=>{const to=rememberCard(card);if(to)navigate(to,{state:{from:'chat'}})}}>{policy?'정책':'상품'} 상세 보기</button>
      {policy && applicationUrl && <a className="btn btn-sm" href={applicationUrl} target="_blank" rel="noopener noreferrer">신청 페이지</a>}
      {policy && !applicationUrl && url && <a className="btn btn-sm" href={url} target="_blank" rel="noopener noreferrer">공식 정보</a>}
      {policy && policyReferences.filter(href => href !== url).map((href, index, links) =>
        <a key={href} className="btn btn-sm" href={href} target="_blank" rel="noopener noreferrer">
          {links.length > 1 ? `참고 공고 ${index + 1}` : '참고 공고'}
        </a>)}
    </div>
    {groups.map(g=><Calculation key={str(g.calc.calculation_id)} group={g} dashboard={r.dashboard} compact/>)}
    <details className="fp-details"><summary>{policy ? '정책 상세 정보' : '상품 상세 정보'}</summary>
      {policy && <div className="fp-policy-original">
        {policy.benefits.map(benefit => <div key={benefit}><b>지원 원문</b><p>{benefit}</p></div>)}
        {policy.policyDescription && !policy.benefits.includes(policy.policyDescription)
          && <div><b>정책 설명</b><p>{policy.policyDescription}</p></div>}
        {policy.applicationMethod && <div><b>신청 방법</b><p>{policy.applicationMethod}</p></div>}
      </div>}
      <CandidateCatalogueDetails details={displayDetails}/>
      {rates.map((o,i)=><div key={i} className="fp-rate-option"><span className="xs muted">{str(o.rate_option_id)?'공시 옵션 '+(i+1):'금리 정보'}</span><ValueRows values={['term_months','base_rate','max_rate','min_rate','average_rate'].filter(k=>o[k]!==undefined).map(k=>({name:k,...obj(o[k])}))}/></div>)}<ValueRows values={['monthly_limit_krw','principal_limit_krw'].filter(k=>a[k]!==undefined).map(k=>({name:k,...obj(a[k])}))}/>{str(card.summary_reason)&&<p className="small">{str(card.summary_reason)}</p>}{rows(cond.conditions).map((c,i)=><div key={i} className="fp-condition-line"><div className="row between small" style={{ gap: 8 }}><span className="row" style={{ gap: 7 }}><ToneIcon tone={conditionTone(c.status)}/><b>{str(c.label)||str(c.field)}</b></span><ConditionBadge status={c.status}/></div>{str(c.source_text)&&<p className="small">{str(c.source_text)}</p>}</div>)}{str(cond.note)&&<p className="xs muted">{str(cond.note)}</p>} {!policy&&url&&<a className="btn btn-sm" href={url} target="_blank" rel="noopener noreferrer">공식 정보 확인</a>}<button type="button" className="btn btn-sm" disabled={busy||registerBlocked} onClick={()=>onRegister(card)}>이미 가입·수혜 중이라면 등록 상담</button></details>
    <div className="fp-card-actions fp-policy-actions">
      <SaveControls action={action} result={result} groups={groups} busy={busy} productName={str(card.name)}/>
      {policy && (() => {
        const group = policyChecklistGroup(card)
        if (!group) return null
        const exists = checklist.some(item => item.id === group.id)
        // 상담 화면에서는 자동으로 체크리스트가 만들어지므로 옆 패널을 연다(페이지 이동 없음)
        return <button type="button" className="btn btn-sm fp-checklist-action" onClick={() => { if (!exists) addChecklist(group); window.dispatchEvent(new Event('finpath:open-checklist')) }}>
          {exists ? '체크리스트에 추가됨' : '체크리스트 만들기'}
        </button>
      })()}
    </div>
  </article>
}
function Comparison({comparisons}:{comparisons:Obj[]}) {
  if(!comparisons.length)return null
  return <section className="fp-more-section"><h4>상세 후보·시나리오 비교</h4>{comparisons.map((c,i)=><section key={i}><b>{c.kind==='candidate'?'후보 비교':'시나리오 비교'}</b><p className="xs muted">{c.status==='side_by_side_only'||c.status==='not_comparable'?'비교 조건이 달라 직접 순위 또는 차액을 산정하지 않습니다.':'동일 기준과 검증된 비교 자료만 표시합니다.'}</p>{(c.kind==='candidate'?rows(c.groups):[c]).map((g,j)=><div key={j} className="fp-table"><table><thead><tr><th>항목</th>{rows(g.columns).map((col,k)=><th key={k}>{str(col.name)||str(col.label)}<div className="xs muted">{str(col.as_of)}</div></th>)}</tr></thead><tbody>{rows(g.rows).map((r,k)=><tr key={k}><th scope="row">{label(r.name)}</th>{rows(r.cells).map((cell,l)=><td key={l}>{fmt(obj(cell.metric).value,obj(cell.metric).unit)}</td>)}</tr>)}</tbody></table>{!rows(g.rows).length&&<p className="small muted">동일 기준의 비교 지표가 없습니다.</p>}</div>)}</section>)}</section>
}
function CoverageDetails({coverage,dashboard}:{coverage:Obj;dashboard:unknown}) {
  if(coverage.status!=='partial')return null
  const tasks=rows(coverage.tasks).filter(t=>t.status!=='covered')
  return <section className="fp-more-section"><h4>상담 확인 범위 · 일부 미완료</h4><p className="small muted">전체 요청이 완료된 것은 아닙니다. 확인되지 않은 정보는 확정 결과로 표시하지 않습니다.</p>{tasks.map((t,i)=><div className="fp-condition-line" key={str(t.task_id)||i}><b className="small">{agentNames[str(t.agent)]||'작업'}{t.scenario_id?' · '+scenarioName(t.scenario_id,dashboard):''}</b><p className="small muted">{coverageReasons(t.reason_codes).join(' · ')}</p></div>)}</section>
}
function VerifiedComparisons({dashboard}:{dashboard:unknown}) {
  const d=obj(dashboard),view=obj(d.verified_comparison_view),groups=verifiedComparisonRows(dashboard)
  const verifiedGroups=rows(view.groups)
  if(!groups.length&&!verifiedGroups.length)return null
  const catalog=rows(d.candidate_catalog)
  const name=(key:string)=>{const c=catalog.find(x=>candidateKey(x.ref)===key);return c?[str(c.institution_name),str(c.name)].filter(Boolean).join(' · '):'검증 후보'}
  const calculationGroups=groupCalculations(dashboard).groups
  return <section className="fp-more-section"><h4>검증된 독립 계산 및 동일 기준 비교</h4>{groups.map((g,i)=><section key={i} className="fp-section-text"><b className="small">{label(g.group.name)} · {scenarioName(g.group.scenario_id,dashboard)} · {fmt(g.group.term_months,'month')} · {str(g.group.as_of)}</b><FieldRows values={obj(g.group.contribution_basis)}/>{g.cells.map((cell,j)=><div className="fp-value-row" key={j}><span>{name(cell.candidateKey)} · {kindLabel(cell.metric.value_kind)}</span><b className="num">{fmt(cell.metric.value,cell.metric.unit)}</b></div>)}</section>)}{verifiedGroups.map((g,i)=>{const calc=calculationGroups.find(c=>c.calc.calculation_id===g.calculation_id&&(c.calc.scenario_id??null)===(g.scenario_id??null));if(!calc)return null;const ids=texts(g.metric_ids),metrics=calc.metrics.filter(m=>ids.includes(str(m.metric_id)));if(!metrics.length)return null;return <section className="fp-section-text" key={str(g.calculation_id)||i}><b className="small">{str(calc.calc.label)||'검증된 계산'} · {scenarioName(g.scenario_id,dashboard)}</b><p className="xs muted">{texts(calc.calc.candidate_refs).map(name).join(' / ')} {str(calc.calc.as_of)}</p><ValueRows values={metrics}/></section>})}<p className="xs muted">{str(view.note)||'서로 다른 기준의 수치를 직접 비교하지 않습니다.'}</p></section>
}
// 가입일~만기일의 꽉 찬 개월 수. 날짜가 없거나 순서가 맞지 않으면 null.
function contractMonths(start:string,end:string){
  const a=/^(\d{4})-(\d{2})-(\d{2})/.exec(start),b=/^(\d{4})-(\d{2})-(\d{2})/.exec(end)
  if(!a||!b)return null
  const m=(+b[1]-+a[1])*12+(+b[2]-+a[2])-(+b[3]<+a[3]?1:0)
  return m>0?m:null
}

export function ContractSuggestion({suggestion,busy,receipt,onApprove}:{suggestion:Obj;busy:boolean;receipt?:string;onApprove:(id:string,action:'approve'|'reject')=>void}){
  const id=str(suggestion.change_id)
  if(!/^suggestion_[0-9a-f]{32}$/.test(id)||suggestion.blocking!==false||suggestion.status!=='suggested'||suggestion.operation!=='create')return null
  const fields=['product_name','policy_name','institution_name','product_type','liability_type','status','principal_krw','original_principal_krw','balance_krw','monthly_contribution_krw','monthly_payment_krw','annual_rate_pct','amount_krw','opened_at','maturity_date','start_date','end_date']
  const enums:Record<string,string>={active:'이용 중',receiving:'수령 중',savings:'적금',deposit:'예금',rent_loan:'전세대출',credit_loan:'신용대출',mortgage:'주택담보대출'}
  const values=Object.fromEntries(Object.entries(obj(suggestion.proposed_value)).filter(([k])=>fields.includes(k)).map(([k,v])=>[k,enums[str(v)]||v]))
  const missing=texts(suggestion.missing_fields).map(label)
  const v=(k:string)=>values[k]==null||values[k]===''?undefined:values[k]
  const title=str(v('product_name')??v('policy_name'))||'보유 계약'
  const badges=[v('product_type')??v('liability_type'),v('status')].filter(x=>x!==undefined).map(str)
  const start=str(v('opened_at')??v('start_date')),end=str(v('maturity_date')??v('end_date'))
  const meta=[v('institution_name')&&str(v('institution_name')),start&&`${start} ${v('opened_at')?'가입':'시작'}`,end&&`${end} ${v('maturity_date')?'만기':'종료'}`].filter(Boolean)
  const months=contractMonths(start,end)
  // 금액·금리·기간만 큰 숫자로 강조하고 나머지는 제목 아래 한 줄로 둔다.
  const figures=[...['monthly_contribution_krw','monthly_payment_krw','principal_krw','original_principal_krw','balance_krw','amount_krw'].filter(k=>v(k)!==undefined).map(k=>({k,label:label(k),value:fmt(v(k),inferUnit(k))})),
    ...(v('annual_rate_pct')!==undefined?[{k:'rate',label:'약정금리',value:typeof v('annual_rate_pct')==='number'?`연 ${v('annual_rate_pct')}%`:fmt(v('annual_rate_pct'),'%')}]:[]),
    ...(months?[{k:'months',label:'기간',value:`${months}개월`}]:[])]
  return <section className="card-flat contract-suggestion">
    <div className="cs-head"><span className="cs-eyebrow">보유 계약 등록 제안</span>{!receipt&&<span className="badge b-gray">승인 전</span>}</div>
    <div className="cs-hero">
      <div className="cs-title"><b>{title}</b>{badges.map(b=><span key={b} className="badge b-blue">{b}</span>)}</div>
      {meta.length>0&&<div className="cs-meta">{meta.join(' · ')}</div>}
    </div>
    {figures.length>0&&<dl className="cs-figures">{figures.map(f=><div key={f.k}><dt>{f.label}</dt><dd>{f.value}</dd></div>)}</dl>}
    <div className="cs-foot">
      <p className="cs-note">{receipt
        ?<b role="status">{receipt==='approved'?'프로필에 저장했습니다.':'등록하지 않았습니다.'}</b>
        :<>말씀하신 내용 기준이며, 승인해야 프로필에 저장됩니다.{missing.length>0&&<> 미확인: {missing.join(', ')}</>}</>}</p>
      <div className="cs-actions">{receipt
        ?receipt==='approved'&&<Link className="btn btn-sm" to="/profile">프로필에서 확인</Link>
        :<><button type="button" className="btn btn-sm" disabled={busy} onClick={()=>onApprove(id,'reject')}>등록하지 않기</button><button type="button" className="btn btn-sm btn-primary" disabled={busy} onClick={()=>onApprove(id,'approve')}>프로필에 등록</button></>}</div>
    </div>
  </section>
}

// 상담 결과 후보를 웹 방식 비교표로 보여 준다(카드 여러 장 대신 표 한 장, 줄을 펼치면 기존 상세 카드).
// 레퍼런스: 금융상품한눈에 비교 목록, NerdWallet 비교표
const toneText: Record<Tone, string> = { ok: '확인됨', check: '확인 필요', fail: '조건 불충족', unknown: '정보 없음' }
function CandidateGroup({ list, title, lead, result, groups, busy, registerBlocked, onRegister }: { list: Obj[]; title: string; lead: string; result: ChatResponse; groups: CalculationGroup[]; busy: boolean; registerBlocked: boolean; onRegister: (card: Obj) => void }) {
  const [open, setOpen] = useState<Record<string, boolean>>({})
  const isPolicy = list[0]?.agent === 'policy'
  const keyOf = (c: Obj, i: number) => candidateKey(c.ref) || String(i)
  const toggle = (k: string) => setOpen(o => ({ ...o, [k]: !o[k] }))
  const mentioned = mentionedCandidate(lead, list.map(c => str(c.name)))
  const basis = isPolicy ? '' : sharedBasis(list.map(c => groups.filter(g => linkedToCard(g, c)).map(g => obj(g.calc.inputs))))
  return <section className="fp-candidate-group">
    <h3>{title} <span className="xs muted" style={{ fontWeight: 500 }}>{list.length}건</span></h3>
    {basis && <p className="fp-table-basis">예상 금액 계산 기준: {basis}</p>}
    <div className="fp-table-wrap">
      <table className="fp-table">
        <thead><tr>
          <th>{isPolicy ? '정책' : '상품'}</th>
          {isPolicy ? <><th>지원 내용</th><th>신청기간</th></> : <><th className="r">금리</th><th className="r">예상 금액</th></>}
          <th>조건</th><th className="r" aria-label="동작" />
        </tr></thead>
        <tbody>{list.map((c, i) => {
          const k = keyOf(c, i), linked = groups.filter(g => linkedToCard(g, c)), tone = headlineTone(c)
          const amounts = candidateAmounts(linked)
          const policy = isPolicy ? policyCardDetails(c) : null
          const rate = isPolicy ? null : candidateRate(c)
          const to = cardInfoId(c) ? detailPath(cardInfoId(c)) : ''
          return <tr key={k} className={open[k] ? 'on' : ''}>
            <td className="name">
              {to ? <Link to={to} state={{ from: 'chat' }} onClick={() => rememberCard(c)}>{str(c.name)}</Link> : <b>{str(c.name)}</b>}
              {i === mentioned && <span className="fp-mention-badge">답변에 언급</span>}
              <span className="xs muted">{str(c.institution_name) || agentNames[str(c.agent)]}</span>
            </td>
            {policy ? <>
              <td><div className="clip2">{policy.support || '-'}</div></td>
              <td className="num nowrap">{policy.applicationPeriod || '-'}</td>
            </> : <>
              <td className="r num"><b>{rate?.main}</b>{rate?.sub && <span className="xs muted">{rate.sub}</span>}</td>
              <td className="r num">{amounts.length ? amounts.map((a, j) => <div key={j}><b>{fmt(a.metric.value, a.metric.unit)}</b><span className="xs muted">{a.basis ? `${a.basis} · ${label(a.metric.name)}` : label(a.metric.name)}</span></div>) : <span className="muted">-</span>}</td>
            </>}
            <td className="nowrap"><span className="row" style={{ gap: 6 }}><ToneIcon tone={tone} /><span className={`small tone-${tone}`}>{toneText[tone]}</span></span></td>
            <td className="r nowrap"><button type="button" className="btn btn-sm" aria-expanded={!!open[k]} onClick={() => toggle(k)}>{open[k] ? '접기' : '상세 보기'}</button></td>
          </tr>
        })}</tbody>
      </table>
    </div>
    {list.map((c, i) => open[keyOf(c, i)] && <div key={keyOf(c, i)} className="fp-row-detail"><CandidateCard card={c} result={result} groups={groups.filter(g => linkedToCard(g, c))} busy={busy} registerBlocked={registerBlocked} onRegister={onRegister} /></div>)}
  </section>
}

export default function ConsultationResult({result,busy,activeSession,registerBlocked,onRegister,handled,onApprove,profileSaveCard,conditions}:{result:ChatResponse;busy:boolean;activeSession:boolean;registerBlocked:boolean;onRegister:(card:Obj)=>void;handled:Record<string,string>;onApprove:(id:string,action:'approve'|'reject')=>void;profileSaveCard?:ReactNode;conditions?:ReactNode}){
  const r=obj(result.response),dashboard=r.dashboard,cards=rows(r.candidate_cards),{groups,unlinked,invalid}=groupCalculations(dashboard)
  const coveredLinks=cards.filter(c=>c.agent==='policy'&&safeUrl(c.application_url)).map(c=>`- ${str(c.name)}: ${str(c.application_url)}`)
  const narrative=adviceNarrative(r,coveredLinks)
  const productFacts = result.response.product_fact_cards ?? []
  const coverage=obj(r.objective_coverage||obj(dashboard).objective_coverage)
  const grouped=new Map<string,Obj[]>()
  for(const card of cards){const key=JSON.stringify([card.scenario_id??null,card.agent]);grouped.set(key,[...(grouped.get(key)||[]),card])}
  const standalone=dedupeCalculations(groups.filter(g=>!cards.some(c=>linkedToCard(g,c))))
  // 기존 계약 유지·해지 상담이면 비교 요약을 먼저 보이고, 개별 계산 카드는 '자세히 보기'로 옮긴다.
  const decision=contractDecision(groups.map(g=>g.calc))
  const calcSection=standalone.length>0&&<section className={decision?'fp-more-section':undefined}>{decision?<h4>개별 계산</h4>:<h3>검증된 재무 계산</h3>}<div className="fp-grid fp-grid-auto">{standalone.map(({group:g,scenarioIds})=><div key={str(g.calc.calculation_id)} className="card fp-general"><span className="xs muted">{scenarioIds.map(id=>scenarioName(id,dashboard)).filter(Boolean).join(' · ')}{texts(g.calc.candidate_refs).length>1?' · 복합 계산':''}</span><Calculation group={g} dashboard={dashboard}/></div>)}</div></section>
  const partial=result.status==='partial'||coverage.status==='partial'
  // 답변 확인 사항 뒤에 대시보드 제한 문구(완료되지 않은 작업, 제외된 미검증 데이터)를 붙인다. 같은 문장은 한 번만.
  const warnings=compactWarnings([...narrative.warnings,...texts(obj(dashboard).limitations)])
  const more=<>
    {decision&&calcSection}
    {narrative.sections.map((s,i)=><NarrativeSection key={i} title={s.title} body={s.body}/>)}
    <Comparison comparisons={rows(r.comparisons)}/>
    <CoverageDetails coverage={coverage} dashboard={dashboard}/>
    <VerifiedComparisons dashboard={dashboard}/>
  </>
  const hasMore=(!!decision&&standalone.length>0)||narrative.sections.length>0||rows(r.comparisons).length>0||coverage.status==='partial'||rows(obj(obj(dashboard).verified_comparison_view).candidate_metric_rows).length>0||rows(obj(obj(dashboard).verified_comparison_view).groups).length>0
  return <div className="fp-result">
    <div className="card fp-summary">{conditions}{partial&&<span className="fp-status-badge">부분 완료 · 확인된 범위만 표시</span>}<div className="fp-summary-text">{narrative.lead}</div>{partial&&!narrative.structured&&<div className="fp-warning">일부 요청 또는 조건은 확인되지 않았습니다. 검증된 범위만 표시합니다.</div>}</div>
    {profileSaveCard}
    {decision&&<DecisionCard d={decision}/>}
    {productFacts.length > 0 && <section className="fp-candidate-group">
      <h3>상품 정보</h3>
      <div className="fp-grid">{productFacts.map(card =>
        <ProductLookupCard key={`${card.source_task_id}/${card.product_id}`} card={card}/>
      )}</div>
    </section>}
    {!activeSession&&cards.length>0&&<p className="xs muted">이전 상담 결과입니다. 저장하거나 등록하려면 현재 상담에서 다시 확인해 주세요.</p>}
    {Array.from(grouped.entries()).map(([key,list])=><CandidateGroup key={key} list={list} lead={narrative.lead} title={(agentNames[str(list[0].agent)]||'후보')+(list[0].scenario_id?' · '+scenarioName(list[0].scenario_id,dashboard):'')} result={result} groups={groups} busy={busy||!activeSession} registerBlocked={registerBlocked} onRegister={onRegister}/>)}
    {!decision&&calcSection}
    {invalid.length>0&&<div className="fp-warning" role="status">계산 참조 또는 시나리오가 일치하지 않는 일부 지표는 표시에서 제외했습니다.</div>}
    {unlinked.length>0&&<details className="card fp-details" open={!groups.length}><summary>추가 검증 지표</summary>{unlinked.map((m,i)=><div key={str(m.metric_id)||i} className="fp-value-row"><span>{label(m.name)} · {scenarioName(m.scenario_id,dashboard)} · {kindLabel(m.value_kind)}</span><b>{fmt(m.value,m.unit)}</b></div>)}</details>}
    {narrative.extras.map((extra,i)=><div className="card fp-narrative-extra" key={i}>{extra}</div>)}
    {warnings.length>0&&<Cautions values={warnings}/>}
    {activeSession&&rows(result.profile_registration_suggestions||r.profile_registration_suggestions).map((s,i)=><ContractSuggestion key={str(s.change_id)||i} suggestion={s} busy={busy} receipt={handled[str(s.change_id)]} onApprove={onApprove}/>)}
    {hasMore&&<details className="card fp-details fp-more"><summary>자세히 보기 <span className="xs muted">계산 해석 · 후보 목록 · 비교 · 확인 범위</span></summary>{more}</details>}
  </div>
}
function DecisionCard({d}:{d:ContractDecision}){
  const months=d.remainingMonths!==null?`남은 ${d.remainingMonths}개월`:'남은 기간'
  return <section className="card fp-decision" aria-label="유지와 해지 비교">
    <h3>유지 vs 해지 한눈에 보기</h3>
    <div className="fp-decision-grid">
      <div><span className="small muted">끝까지 유지하면</span><strong className="num">{d.keepMaturity!==null?`만기 ${fmt(d.keepMaturity,'KRW')}`:d.keepInterest!==null?`이자 ${fmt(d.keepInterest,'KRW')}`:'-'}</strong><span className="small muted">{d.keepMaturity!==null&&d.keepInterest!==null?`이자 ${fmt(d.keepInterest,'KRW')} 포함 · `:''}{months} 더 넣어요</span></div>
      <div><span className="small muted">지금 해지하면</span><strong className="num">{d.refund!==null?`${fmt(d.refund,'KRW')} 환급`:'-'}</strong><span className="small muted">{months}은 다른 상품에 넣어요</span></div>
    </div>
    <p className="fp-decision-rule">갈아탈 상품 금리가 <b className="num">연 {d.breakEven}%</b>보다 높아야 해지가 유리해요.{d.currentRate!==null&&<span className="muted"> (지금 금리 연 {d.currentRate}%)</span>}</p>
    <p className="xs muted">{kindLabel(d.valueKind)} 기준 계산이에요. 계산 조건은 아래 '자세히 보기'에서 확인할 수 있어요.</p>
  </section>
}
function Pieces({pieces}:{pieces:TextPiece[]}){
  return <>{pieces.map((p,i)=>p.tag?<span key={i} className="fp-src-tag">{p.tag}</span>:<span key={i}>{p.text}</span>)}</>
}
function NarrativeSection({title,body}:{title:string;body:string}){
  const lines=bodyLines(body)
  return <section className="fp-section-text fp-narrative-section"><h3>{title}</h3>{lines.map((l,i)=>l.kind==='row'
    ?<div key={i} className="fp-value-row fp-text-row"><span>{l.label}</span><b className="num">{l.value}{l.tag&&<span className="fp-src-tag">{l.tag}</span>}</b></div>
    :<p key={i}><Pieces pieces={l.pieces}/></p>)}</section>
}
const CAUTION_PREVIEW=3
function Cautions({values}:{values:string[]}){
  const [all,setAll]=useState(false)
  const shown=all?values:values.slice(0,CAUTION_PREVIEW)
  return <div className="card fp-cautions"><b>확인 사항</b><ul className="fp-notes">{shown.map((v,i)=><li key={i}><Pieces pieces={splitTags(v)}/></li>)}</ul>{values.length>CAUTION_PREVIEW&&<button type="button" className="btn btn-sm fp-cautions-more" onClick={()=>setAll(a=>!a)}>{all?'접기':`${values.length-CAUTION_PREVIEW}개 더 보기`}</button>}</div>
}
