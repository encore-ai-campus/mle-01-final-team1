import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Activity, ArrowUp, Loader2, Square, UserRound } from 'lucide-react'
import { Finy } from '../components/Finy'
import { chatApi, approveChatChange, profileMeApi, type ChatResponse, type Answers, type Question, type Change } from '../api/chat'
import ConsultationResult from '../components/ConsultationResult'
import SavedConsultations from '../components/SavedConsultations'
import { obj, str, amount, names, agentNames, type Obj } from '../components/consultationView'

type Msg={id:string;role:'user'|'bot';text:string;result?:ChatResponse;error?:boolean;request?:{text:string;answers?:Answers;clarificationReply?:boolean;displayText?:string}}
const statusNames:Record<string,string>={completed:'완료',partial:'부분 완료',waiting_for_user:'추가 확인',failed:'실패',needs_input:'정보 필요',pending:'대기',skipped:'생략',running:'실행 중'}
const stageNames:Record<string,string>={supervisor:'Supervisor','context.profile':'프로필 조회','context.memory':'기억 조회','llm.decision':'사전 판단','llm.planner':'계획 수립','agent.product':'금융상품 검색','agent.policy':'정책 검색','agent.fund':'재무 분석',evidence:'근거 검증',reflection:'분석 검수',final_advice:'답변 구성'}
const suggestions=['취업한 지 얼마 안 됐는데, 앞으로 목돈을 좀 모으고 싶어요. 저한테 맞는 적금 상품을 추천해 줄 수 있나요?','금리 높은 적금 3개 추천해줘','내 조건으로 받을 수 있는 청년 정책을 알아보고 싶어요.']
const uid=()=>Math.random().toString(36).slice(2)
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
  const active=useRef<AbortController|null>(null),session=useRef<string|null>(null),scroll=useRef<HTMLDivElement>(null),composer=useRef<HTMLTextAreaElement>(null)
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
  useEffect(()=>{const q=params.get('q');if(!q){sentQ.current=null;return}if(sentQ.current===q)return;sentQ.current=q;setParams({}, {replace:true});void run(q)},[params])
  function stop(){if(!active.current)return;active.current.abort();active.current=null;session.current=null;setBusy(false);setMsgs(p=>[...p,{id:uid(),role:'bot',text:'응답 표시를 중단했습니다. 숨은 서버 결과와 섞이지 않도록 다음 질문은 새 상담에서 시작합니다.'}])}
  function reset(){active.current?.abort();active.current=null;session.current=null;setMsgs([]);setInput('');setBusy(false);setHandled({});setApprovalError('')}
  async function approve(c:Pick<Change,'change_id'>,action:'approve'|'reject'){
    if(!session.current||busy)return;const sid=session.current;setBusy(true);setApprovalError('')
    try{const r=await approveChatChange(sid,c.change_id,action);if(session.current!==sid)return;setHandled(p=>({...p,[c.change_id]:r.status}));setMsgs(p=>[...p,{id:uid(),role:'bot',text:r.status==='approved'?'프로필 변경이 승인되어 저장되었습니다.':'프로필 변경 요청을 취소했습니다.'}]);if(r.status==='approved')void refresh()}
    catch(e){if(session.current===sid)setApprovalError(e instanceof Error?e.message:'승인 실패')}
    finally{if(session.current===sid)setBusy(false)}
  }
  function prepareRegistration(card:Obj){
    if(busy||changes.length||(pending.length>0&&last?.status==='waiting_for_user'))return
    const name=[str(card.institution_name),str(card.name)].filter(Boolean).join(' ')
    // Explicit user review before sending. Do not assert that the user owns a
    // recommended product, and do not copy forecast rates into the actual contract.
    const question=card.agent==='policy'?`${name} 실제 수혜 정보를 프로필에 등록하고 싶어요. 실제 상태, 지원금과 시작일: `:`${name} 실제 가입 정보를 프로필에 등록하고 싶어요. 실제 계약 상태, 가입금액과 적용금리: `
    if(input.trim()&&!window.confirm('작성 중인 질문을 실제 계약 등록 상담 초안으로 바꿀까요?'))return
    setInput(question);composer.current?.focus()
  }
  const b=obj(profile?.basic_profile),f=obj(profile?.financial_profile)
  return <div className="chat-layout" style={{maxWidth:1240,margin:'0 auto'}}>
    <section className="chat-main" aria-label="상담 대화"><header className="chat-head"><div className="row"><Finy size={40} mood={busy?'thinking':'idle'}/><div><b>피니 · 청년 금융상담</b><div className="xs muted">검증된 상담 결과 기반</div></div></div><button className="btn btn-sm" disabled={busy&&!active.current} onClick={reset}>새 대화</button></header>
      <div className="chat-scroll" ref={scroll} aria-live="polite">{msgs.length===0&&<div style={{margin:'auto 0',textAlign:'center'}}><Finy size={90} mood="float" hello/><h2>무엇을 도와드릴까요?</h2><p className="muted">저축·목표·금융상품과 청년 정책을 상담해 보세요.</p><div className="chips">{suggestions.map(s=><button key={s} className="chip" onClick={()=>void run(s)}>{s}</button>)}</div></div>}
        {msgs.map(m=>m.role==='user'?<div className="msg user" key={m.id}><div className="bubble-user">{m.text}</div></div>:<div className="msg" key={m.id} style={{alignItems:'flex-start',gap:8}}><Finy size={30} mood="idle"/><div style={{minWidth:0,flex:1}}>{m.result&&['completed','partial'].includes(m.result.status)?<ConsultationResult result={m.result} busy={busy||!!changes.length} activeSession={!!m.result.consultation_id&&m.result.consultation_id===session.current} registerBlocked={pending.length>0&&last?.status==='waiting_for_user'} onRegister={prepareRegistration} handled={handled} onApprove={(change_id,action)=>void approve({change_id},action)}/>:<div className="card" style={{padding:12,whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{m.text}{m.result&&<div className="xs muted" style={{marginTop:8}}>{statusNames[m.result.status]}</div>}</div>}{m.error&&m.request&&m===msgs[msgs.length-1]&&<button className="btn btn-sm" disabled={busy} onClick={()=>void run(m.request!.text,m.request!.answers,true,m.request!.clarificationReply,m.request!.displayText)}>다시 시도</button>}</div></div>)}
        {busy&&<div className="row small muted"><Loader2 size={16}/>상담 요청을 처리하고 있습니다.</div>}
        {pending.length>0&&!changes.length&&<Clarifications questions={pending} busy={busy} onSubmit={(a,natural,display)=>run(natural||'추가 질문에 대한 답변입니다.',a,false,true,display)}/>}
        {changes.length>0&&<div className="card stack" style={{padding:12}}><b>프로필 변경 확인</b>{changes.map(c=><div key={c.change_id}><div className="small">{names[c.field]||c.field}: {typeof c.value==='number'?amount(c.value):'프로필 화면에서 확인'}</div><div className="row"><button className="btn btn-primary btn-sm" disabled={busy||!c.supported} onClick={()=>void approve(c,'approve')}>승인 및 저장</button><button className="btn btn-sm" disabled={busy} onClick={()=>void approve(c,'reject')}>취소</button>{!c.supported&&<Link to="/profile" className="small">프로필 관리</Link>}</div></div>)}</div>}
        {approvalError&&<p className="small" role="alert">{approvalError}</p>}
        {pending.length>0&&last?.status==='partial'&&<p className="xs muted">위 항목에 답하면 미완료 계산을 다시 검토합니다. 다른 질문은 아래 채팅창에서 입력하세요.</p>}
      </div><div className="composer"><div className="composer-box"><textarea ref={composer} value={input} rows={1} maxLength={6000} disabled={!!changes.length} aria-label="질문 입력" placeholder="질문 또는 추가 답변을 입력해 주세요" onChange={e=>setInput(e.target.value)} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();void run(input)}}}/>{busy?<button className="btn btn-primary btn-icon" aria-label="응답 표시 중단" onClick={stop} disabled={!active.current}><Square size={15}/></button>:<button className="btn btn-blue btn-icon" aria-label="전송" disabled={!input.trim()||!!changes.length} onClick={()=>void run(input)}><ArrowUp size={18}/></button>}</div><div className="xs muted" style={{textAlign:'center',marginTop:8}}>상담 결과는 참고용입니다. 최종 가입 및 승인 조건은 공식 기관에서 확인하세요.</div></div>
    </section><aside className="side-panel"><div className="card" style={{padding:16}}><div className="row between"><b><UserRound size={15}/> 내 금융 프로필</b><Link to="/profile" className="btn btn-sm">관리</Link></div>{profileError?<p className="small muted">프로필 조회 실패 · 상담은 별도 확인 후 진행됩니다.</p>:!profile?<p className="small muted">조회 중</p>:<>{[['월 실수령액',amount(f.monthly_net_income_krw)],['세전 연소득',amount(f.annual_gross_income_krw)],['가용 자산',amount(f.available_assets_krw)],['지역',[str(b.region_sido),str(b.region_sigungu)].filter(Boolean).join(' ')||'미확인']].map(([k,v])=><div key={k} className="row between small"><span>{k}</span><b>{v}</b></div>)}</>}</div><SavedConsultations compact disabled={busy||!!changes.length||(pending.length>0&&last?.status==='waiting_for_user')}/><div className="card stack" style={{padding:16,gap:8}}><details><summary className="small"><Activity size={15}/> 개발자용 실행 정보</summary>{last?.execution?<><div className="small">{last.execution.route} · {(last.execution.elapsed_ms/1000).toFixed(1)}초 · LLM {last.execution.llm_calls}회</div>{(last.execution.tasks||[]).map(t=><div key={t.task_id} className="small" style={{borderTop:'1px solid var(--border)',paddingTop:5}}>{agentNames[t.agent]||t.agent} · {t.scenario_id||'공통/단일'}{t.candidate_scope?' · 후보 '+t.candidate_scope.candidate_id:''} · {statusNames[t.status]||t.status}</div>)}{last.execution.events?.filter(e=>stageNames[e.name]).map((e,i)=><div key={i} className="row between xs muted"><span>{stageNames[e.name]}{e.status==='failed'?' (실패)':''}</span><span>{(e.elapsed_ms/1000).toFixed(1)}초</span></div>)}</>:<span className="small muted">실제 실행 결과가 여기에 표시됩니다.</span>}</details></div></aside></div>
}
