import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Activity, ArrowUp, Loader2, Square, UserRound } from 'lucide-react'
import { Finy } from '../components/Finy'
import { chatApi, approveChatChange, profileMeApi, type ChatResponse, type Answers, type Question, type Change } from '../api/chat'

type Obj=Record<string,unknown>
type Msg={id:string;role:'user'|'bot';text:string;result?:ChatResponse;error?:boolean;request?:{text:string;answers?:Answers}}
const obj=(v:unknown):Obj=>v!==null&&typeof v==='object'&&!Array.isArray(v)?v as Obj:{}
const rows=(v:unknown):Obj[]=>Array.isArray(v)?v.filter(x=>x!==null&&typeof x==='object'&&!Array.isArray(x)) as Obj[]:[]
const str=(v:unknown)=>typeof v==='string'?v:''
const amount=(v:unknown)=>typeof v==='number'&&Number.isFinite(v)?v.toLocaleString('ko-KR')+'원':typeof v==='string'&&v.trim()?v:'미확인'
const fmt=(v:unknown,unit?:unknown)=>typeof v==='number'&&Number.isFinite(v)?`${v.toLocaleString('ko-KR')}${unit==='KRW'?'원':unit==='KRW/month'?'원/월':unit==='month'?'개월':unit==='%/year'?'% (연)':typeof unit==='string'?' '+unit:''}`:str(v)||'미확인'
const names:Record<string,string>={base_rate:'기본금리',max_rate:'최고금리',min_rate:'최저금리',average_rate:'평균금리',term_months:'기간',monthly_limit_krw:'월 납입한도',principal_limit_krw:'예치 한도',principal_krw:'원금',gross_interest_krw:'세전 이자',gross_maturity_krw:'세전 만기금',funding_gap_krw:'부족액',projected_goal_amount_krw:'예상 목표금액',monthly_contribution_krw:'월 납입액',monthly_budget_krw:'월 저축 예산',monthly_net_income_krw:'월 실수령액',annual_gross_income_krw:'세전 연소득',available_assets_krw:'가용 자산',emergency_reserve_krw:'비상금',fixed_principal_krw:'적립 원금',additional_liquid_savings_krw:'별도 유동 저축',target_amount_krw:'목표 금액',monthly_allocation_krw:'월 배정액',estimated_refund_krw:'조건부 예상 환급액'}
const agentNames:Record<string,string>={product:'금융상품',policy:'청년정책',fund:'재무 계산'}
const statusNames:Record<string,string>={completed:'완료',partial:'부분 완료',waiting_for_user:'추가 확인',failed:'실패',needs_input:'정보 필요',pending:'대기',skipped:'생략',running:'실행 중'}
const stageNames:Record<string,string>={supervisor:'Supervisor','context.profile':'프로필 조회','context.memory':'기억 조회','llm.decision':'사전 판단','llm.planner':'계획 수립','agent.product':'금융상품 검색','agent.policy':'정책 검색','agent.fund':'재무 분석',evidence:'근거 검증',reflection:'분석 검수',final_advice:'답변 구성'}
const safeUrl=(v:unknown)=>{try{const u=new URL(str(v));return ['https:','http:'].includes(u.protocol)&&!u.username&&!u.password?u.href:undefined}catch{return undefined}}
const suggestions=['취업한 지 얼마 안 됐는데, 앞으로 목돈을 좀 모으고 싶어요. 저한테 맞는 적금 상품을 추천해 줄 수 있나요?','금리 높은 적금 3개 추천해줘','내 조건으로 받을 수 있는 청년 정책을 알아보고 싶어요.']
const uid=()=>Math.random().toString(36).slice(2)
function Cards({result}:{result:ChatResponse}) {
  const r=result.response
  return <div className="stack" style={{gap:10,marginTop:8}}>
    {rows(r.candidate_cards).map((c,i)=>{const a=obj(c.key_attributes),e=obj(c.eligibility),url=safeUrl(c.official_url)||safeUrl(c.application_url);return <div className="card" key={i} style={{padding:12}}>
      <div className="row between"><b>{str(c.name)}</b><span className="xs muted">{agentNames[str(c.agent)]||str(c.category)}{c.scenario_id?' · '+str(c.scenario_id):''}</span></div>
      <div className="small muted">{e.status==='eligible'?'확인된 조건 충족': '가입·신청 조건 확인 필요'} · {c.availability==='active'?'공시상 유효': '판매·모집 상태 확인 필요'}{c.as_of?' · 자료 기준 '+str(c.as_of):''}</div>
      {rows(a.rate_options).map((o,j)=><div key={j} style={{marginTop:8}}>{['term_months','base_rate','max_rate','min_rate','average_rate'].filter(k=>o[k]!==undefined).map(k=><div className="row between small" key={k}><span>{names[k]}</span><b>{fmt(obj(o[k]).value,obj(o[k]).unit)}</b></div>)}</div>)}
      {['monthly_limit_krw','principal_limit_krw'].filter(k=>a[k]!==undefined).map(k=><div key={k} className="row between small"><span>{names[k]}</span><b>{fmt(obj(a[k]).value,obj(a[k]).unit)}</b></div>)}
      {str(c.summary_reason)&&<p className="small">{str(c.summary_reason)}</p>}
      {url&&<a className="btn btn-sm" href={url} target="_blank" rel="noopener noreferrer">공식 정보 확인</a>}
      {Array.isArray(c.evidence_refs)&&c.evidence_refs.length>0&&<details className="xs muted"><summary>근거 참조 ({c.evidence_refs.length})</summary>{c.evidence_refs.filter(x=>typeof x==='string').map((x,j)=><div key={j} style={{overflowWrap:'anywhere'}}>{String(x)}</div>)}</details>}
    </div>})}
    {rows(obj(r.dashboard).metrics).length>0&&<div className="card" style={{padding:12}}><b>검증된 재무 계산</b>{rows(obj(r.dashboard).metrics).map((m,i)=><div key={i} className="row between small"><span>{names[str(m.name)]||str(m.name)}{m.scenario_id?' · '+str(m.scenario_id):''}</span><b>{fmt(m.value,m.unit)}</b></div>)}</div>}
    {rows(obj(r.dashboard).roadmap).length>0&&<div className="card" style={{padding:12}}><b>목표별 저축 계획</b>{rows(obj(r.dashboard).roadmap).map((r,i)=>{const values=obj(r.values);return <div key={i} style={{marginTop:8}}><b className="small">{str(obj(r.ref).goal_ref)}</b>{Object.entries(values).filter(([k,v])=>k.endsWith('_krw')&&typeof v==='number').map(([k,v])=><div className="row between small" key={k}><span>{names[k]||k}</span><b>{amount(v)}</b></div>)}</div>})}</div>}
    {rows(r.comparisons).length>0&&<div className="card" style={{padding:12}}><b>시나리오 비교</b><p className="small muted">검증된 비교 결과는 위 상담 답변과 재무 계산에 표시됩니다. 비교 기준이 불일치하면 우열을 확정하지 않습니다.</p></div>}
  </div>
}
function Clarifications({questions,busy,onSubmit}:{questions:Question[];busy:boolean;onSubmit:(a:Answers)=>void}) {
  const [a,setA]=useState<Answers>({})
  useEffect(()=>setA({}),[questions])
  const editable=questions.filter(q=>Array.isArray(q.field_specs)&&q.field_specs.length>0&&q.field_specs.every(f=>f.kind!=='unsupported'))
  const filled:Answers={}
  for(const [id,v] of Object.entries(a)){const f=Object.fromEntries(Object.entries(v).filter(([,value])=>String(value).trim()!==''));if(Object.keys(f).length)filled[id]=f}
  return editable.length>0?<div className="card stack" style={{padding:12,marginTop:8,gap:8}}><b className="small">추가 정보 입력</b>{editable.map(q=><div key={q.id}><div className="small">{q.question}{q.scenario_id?' ('+q.scenario_id+')':''}</div>{q.field_specs?.map(f=><label key={f.key} className="small" style={{display:'block',marginTop:5}}>{f.label}{f.kind==='money'?' (원)':f.kind==='months'?' (개월)':''}
      {f.kind==='bool'?<select className="input" value={String(a[q.id]?.[f.key]??'')} onChange={e=>setA(p=>({...p,[q.id]:{...p[q.id],[f.key]:e.target.value}}))}><option value="">선택</option><option value="true">예</option><option value="false">아니요</option></select>:<input className="input" type={f.kind==='date'?'date':'text'} inputMode={['money','months','age','rate'].includes(f.kind)?'decimal':'text'} value={String(a[q.id]?.[f.key]??'')} onChange={e=>setA(p=>({...p,[q.id]:{...p[q.id],[f.key]:e.target.value}}))} placeholder={f.kind==='money'?'예: 500000 또는 50만 원':f.kind==='months'?'예: 24 또는 2년':''}/>}</label>)}</div>)}<button className="btn btn-primary" disabled={busy||!Object.keys(filled).length} onClick={()=>onSubmit(filled)}>입력한 정보 전달</button><span className="xs muted">한 번에 모두 답하지 않아도 됩니다. 자연어로 답해도 됩니다.</span></div>:null
}
export default function Chat(){
  const [msgs,setMsgs]=useState<Msg[]>([]),[input,setInput]=useState(''),[busy,setBusy]=useState(false),[profile,setProfile]=useState<Obj|null>(null),[profileError,setProfileError]=useState(false),[handled,setHandled]=useState<Record<string,string>>({}),[approvalError,setApprovalError]=useState('')
  const [params,setParams]=useSearchParams(); const sentQ=useRef<string|null>(null)
  const active=useRef<AbortController|null>(null),session=useRef<string|null>(null),scroll=useRef<HTMLDivElement>(null)
  const last=[...msgs].reverse().find(m=>m.role==='bot'&&m.result)?.result
  const pending=session.current&&last?.status==='waiting_for_user'?last.pending_input||[]:[]
  const changes=session.current&&last?.status==='waiting_for_user'?[...(last.basic_profile_changes||[]),...(last.financial_profile_changes||[])].filter(c=>!handled[c.change_id]):[]
  async function refresh(signal?:AbortSignal){try{const p=await profileMeApi(signal);if(!signal?.aborted){setProfile(p);setProfileError(false)}}catch{if(!signal?.aborted){setProfile(null);setProfileError(true)}}}
  useEffect(()=>{const c=new AbortController();void refresh(c.signal);return()=>{c.abort();active.current?.abort();active.current=null}},[])
  useEffect(()=>{scroll.current?.scrollTo({top:scroll.current.scrollHeight})},[msgs,busy])
  async function run(text:string,answers?:Answers,retry=false){
    if(active.current||busy||!text.trim()||changes.length)return
    const c=new AbortController();active.current=c;setBusy(true);setApprovalError('');const id=uid()
    if(!retry)setMsgs(p=>[...p,{id:uid(),role:'user',text:answers?'추가 질문에 답변했습니다.':text}]);setInput('')
    try{const r=await chatApi(text,session.current,c.signal,answers);if(active.current!==c)return;if(r.consultation_id)session.current=r.consultation_id;setMsgs(p=>[...p,{id,role:'bot',text:r.response.answer,result:r,error:r.status==='failed',request:{text,answers}}])}
    catch(e){if(active.current!==c||c.signal.aborted)return;setMsgs(p=>[...p,{id,role:'bot',text:e instanceof Error?e.message:'상담 요청 오류',error:true,request:{text,answers}}])}
    finally{if(active.current===c){active.current=null;setBusy(false)}}
  }
  useEffect(()=>{const q=params.get('q');if(!q||sentQ.current===q)return;sentQ.current=q;setParams({}, {replace:true});void run(q)},[params])
  function stop(){if(!active.current)return;active.current.abort();active.current=null;session.current=null;setBusy(false);setMsgs(p=>[...p,{id:uid(),role:'bot',text:'응답 표시를 중단했습니다. 숨은 서버 결과와 섞이지 않도록 다음 질문은 새 상담에서 시작합니다.'}])}
  function reset(){active.current?.abort();active.current=null;session.current=null;setMsgs([]);setInput('');setBusy(false);setHandled({});setApprovalError('')}
  async function approve(c:Change,action:'approve'|'reject'){
    if(!session.current||busy)return;const sid=session.current;setBusy(true);setApprovalError('')
    try{const r=await approveChatChange(sid,c.change_id,action);if(session.current!==sid)return;setHandled(p=>({...p,[c.change_id]:r.status}));setMsgs(p=>[...p,{id:uid(),role:'bot',text:r.status==='approved'?'프로필 변경이 승인되어 저장되었습니다.':'프로필 변경 요청을 취소했습니다.'}]);if(r.status==='approved')void refresh()}
    catch(e){if(session.current===sid)setApprovalError(e instanceof Error?e.message:'승인 실패')}
    finally{if(session.current===sid)setBusy(false)}
  }
  const b=obj(profile?.basic_profile),f=obj(profile?.financial_profile)
  return <div className="chat-layout" style={{maxWidth:1240,margin:'0 auto'}}>
    <section className="chat-main" aria-label="상담 대화"><header className="chat-head"><div className="row"><Finy size={40} mood={busy?'thinking':'idle'}/><div><b>피니 · 청년 금융상담</b><div className="xs muted">검증된 상담 결과 기반</div></div></div><button className="btn btn-sm" disabled={busy&&!active.current} onClick={reset}>새 대화</button></header>
      <div className="chat-scroll" ref={scroll} aria-live="polite">{msgs.length===0&&<div style={{margin:'auto 0',textAlign:'center'}}><Finy size={90} mood="float" hello/><h2>무엇을 도와드릴까요?</h2><p className="muted">저축·목표·금융상품과 청년 정책을 상담해 보세요.</p><div className="chips">{suggestions.map(s=><button key={s} className="chip" onClick={()=>void run(s)}>{s}</button>)}</div></div>}
        {msgs.map(m=>m.role==='user'?<div className="msg user" key={m.id}><div className="bubble-user">{m.text}</div></div>:<div className="msg" key={m.id} style={{alignItems:'flex-start',gap:8}}><Finy size={30} mood="idle"/><div style={{minWidth:0,flex:1}}><div className="card" style={{padding:12,whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{m.text}{m.result&&<div className="xs muted" style={{marginTop:8}}>{statusNames[m.result.status]}{m.result.error_code?' · '+m.result.error_code:''}</div>}</div>{m.result&&['completed','partial'].includes(m.result.status)&&<Cards result={m.result}/>} {m.error&&m.request&&m===msgs[msgs.length-1]&&<button className="btn btn-sm" disabled={busy} onClick={()=>void run(m.request!.text,m.request!.answers,true)}>다시 시도</button>}</div></div>)}
        {busy&&<div className="row small muted"><Loader2 size={16}/>상담 요청을 처리하고 있습니다.</div>}
        {pending.length>0&&!changes.length&&<Clarifications questions={pending} busy={busy} onSubmit={a=>void run('추가 질문에 대한 답변입니다.',a)}/>}
        {changes.length>0&&<div className="card stack" style={{padding:12}}><b>프로필 변경 확인</b>{changes.map(c=><div key={c.change_id}><div className="small">{names[c.field]||c.field}: {typeof c.value==='number'?amount(c.value):'프로필 화면에서 확인'}</div><div className="row"><button className="btn btn-primary btn-sm" disabled={busy||!c.supported} onClick={()=>void approve(c,'approve')}>승인 및 저장</button><button className="btn btn-sm" disabled={busy} onClick={()=>void approve(c,'reject')}>취소</button>{!c.supported&&<Link to="/profile" className="small">프로필 관리</Link>}</div></div>)}{approvalError&&<p className="small" role="alert">{approvalError}</p>}</div>}
      </div><div className="composer"><div className="composer-box"><textarea value={input} rows={1} maxLength={6000} disabled={!!changes.length} aria-label="질문 입력" placeholder="질문 또는 추가 답변을 입력해 주세요" onChange={e=>setInput(e.target.value)} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();void run(input)}}}/>{busy?<button className="btn btn-primary btn-icon" aria-label="응답 표시 중단" onClick={stop} disabled={!active.current}><Square size={15}/></button>:<button className="btn btn-blue btn-icon" aria-label="전송" disabled={!input.trim()||!!changes.length} onClick={()=>void run(input)}><ArrowUp size={18}/></button>}</div><div className="xs muted" style={{textAlign:'center',marginTop:8}}>상담 결과는 참고용입니다. 최종 가입 및 승인 조건은 공식 기관에서 확인하세요.</div></div>
    </section><aside className="side-panel"><div className="card" style={{padding:16}}><div className="row between"><b><UserRound size={15}/> 내 금융 프로필</b><Link to="/profile" className="btn btn-sm">관리</Link></div>{profileError?<p className="small muted">프로필 조회 실패 · 상담은 별도 확인 후 진행됩니다.</p>:!profile?<p className="small muted">조회 중</p>:<>{[['월 실수령액',amount(f.monthly_net_income_krw)],['세전 연소득',amount(f.annual_gross_income_krw)],['가용 자산',amount(f.available_assets_krw)],['지역',[str(b.region_sido),str(b.region_sigungu)].filter(Boolean).join(' ')||'미확인']].map(([k,v])=><div key={k} className="row between small"><span>{k}</span><b>{v}</b></div>)}</>}</div><div className="card stack" style={{padding:16,gap:8}}><b><Activity size={15}/> Agent 실행 로그</b>{last?.execution?<><div className="small">{last.execution.route} · {(last.execution.elapsed_ms/1000).toFixed(1)}초 · LLM {last.execution.llm_calls}회</div>{(last.execution.tasks||[]).map(t=><div key={t.task_id} className="small" style={{borderTop:'1px solid var(--border)',paddingTop:5}}>{agentNames[t.agent]||t.agent} · {t.scenario_id||'공통/단일'} · {statusNames[t.status]||t.status}</div>)}{last.execution.events?.filter(e=>stageNames[e.name]).map((e,i)=><div key={i} className="row between xs muted"><span>{stageNames[e.name]}{e.status==='failed'?' (실패)':''}</span><span>{(e.elapsed_ms/1000).toFixed(1)}초</span></div>)}</>:<span className="small muted">실제 실행 결과가 여기에 표시됩니다.</span>}</div></aside></div>
}
