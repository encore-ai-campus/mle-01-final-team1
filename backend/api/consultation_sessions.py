"""Authenticated bounded in-process consultation continuation.
No browser-provided MainState; no saved DB profile snapshot replay across turns.
Persisting across restarts/workers requires a separate durable owner-scoped store.
"""
from __future__ import annotations
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, field
from threading import RLock
from time import monotonic
from uuid import uuid4
import json
import re

MAX_STATE_BYTES=750_000

class SessionError(RuntimeError):
    pass


def _bounded(value):
    # Server state may contain dates; use JSON-safe values provided by the API.
    return len(json.dumps(value,ensure_ascii=False,default=str).encode())<=MAX_STATE_BYTES


def _note_snapshot(code,**fields):
    """Value-free development note on whether a historical explanation is possible."""
    try:
        from agent.dev_evaluation.local_trace import trace_for_config
        trace=trace_for_config()
        if trace is not None:trace.emit('session.snapshot','event',{'code':code,**fields})
    except Exception:
        pass


def _verified_snapshot(result,response):
    advice=result.get('final_advice')
    if not isinstance(advice,dict) or advice.get('validation')!='passed' or not advice.get('advice_id'):
        _note_snapshot('SNAPSHOT_ADVICE_NOT_VERIFIED')
        return None
    snapshot={'advice_ref':advice['advice_id'],'scenario_state':deepcopy(result.get('scenario_state')),
              'candidate_cards':deepcopy(response.get('candidate_cards') or []),'summary':advice.get('summary')}
    plan=result.get('execution_plan') or {}; tasks=plan.get('tasks') or []
    outputs=result.get('agent_results') or {}; reviews=result.get('review_results') or {}
    # For a historical explanation, retain only current terminal, reviewed results.
    # No cross-turn reuse of a live contract or branch simulation. Complex followups
    # still receive the snapshot summary and plan through the normal planner.
    safe=True; accepted={}; checked={}; reason=None; blocker={}
    for t in tasks:
        tid=t['task_id']; out=outputs.get(tid); review=reviews.get(tid)
        blocker={'agent':t.get('agent'),'status':t.get('status')}
        if t.get('status')!='completed' or not isinstance(out,dict) or not isinstance(review,dict):
            safe=False;reason='SNAPSHOT_TASK_NOT_TERMINAL';break
        if (any(out.get(k)!=t.get(k) for k in ('task_id','run_id','scenario_id'))
                or out.get('plan_revision')!=plan.get('revision') or out.get('status')!='completed'):
            safe=False;reason='SNAPSHOT_TASK_OUTPUT_MISMATCH';break
        if (review.get('target_run_id')!=t.get('run_id')
                or any((review.get(k) or {}).get('status')!='passed' for k in ('acceptance',))):
            safe=False;reason='SNAPSHOT_REVIEW_NOT_PASSED';break
        # Contract facts and prior branch comparisons are not automatically replayed.
        if any(f.get('source_kind') in ('contract_snapshot','user_report') for f in (out.get('data') or {}).get('facts',[])):
            safe=False;reason='SNAPSHOT_CONTRACT_FACT';break
        accepted[tid]=deepcopy(out);checked[tid]=deepcopy(review)
    if safe and tasks and not snapshot['scenario_state']:
        snapshot['verified_state']={'execution_plan':deepcopy(plan),'agent_results':accepted,
                                    'review_results':checked,'intent':deepcopy(result.get('intent'))}
    elif safe:
        reason='SNAPSHOT_SCENARIO_STATE' if snapshot['scenario_state'] else 'SNAPSHOT_NO_TASKS';blocker={}
    # Keep compact verified public references even if full historical state is too large.
    if not _bounded(snapshot):
        if 'verified_state' in snapshot:reason='SNAPSHOT_TOO_LARGE';blocker={}
        snapshot.pop('verified_state',None)
    if not _bounded(snapshot): snapshot['candidate_cards']=[]
    _note_snapshot(reason or 'SNAPSHOT_VERIFIED',count=len(tasks),
                   compact_snapshot_retained=True, verified_state_retained='verified_state' in snapshot, **blocker)
    return snapshot


def _historical_question(question,snapshot):
    """Narrow, explicit explanation of the last answer; never a new financial action."""
    if not snapshot or not snapshot.get('verified_state'): return False
    q=question.strip()
    if len(q)>400 or not re.match(r'^(?:그럼|그러면|아까|방금|앞서|이전)',q): return False
    if re.search(r'새로|다른\s*상품|변경|해지|재가입|다시\s*검색|오늘|현재\s*금리|최신|지금\s*신청|저장|등록|계산해|추천해|신청해|가입해',q): return False
    if not re.search(r'무조건|보장|확정|같이\s*받|합산|같은\s*날|맞는\s*거|맞나요|맞죠',q): return False
    if not re.search(r'(?:죠|나요|까요|인가요|건가요|맞아|맞습니다)\s*\??$',q): return False
    names=[c.get('name') for c in snapshot.get('candidate_cards',[]) if isinstance(c,dict)]
    return any(isinstance(n,str) and len(n)>1 and n in q for n in names)


@dataclass
class _Session:
    owner: str
    consultation_id: str
    touched: float
    messages: list[dict]=field(default_factory=list)
    snapshot: dict|None=None
    active: dict|None=None
    continuation: dict|None=None
    partial_answers: dict=field(default_factory=dict)
    approval_ids: dict=field(default_factory=dict)
    profile_save_offers: dict=field(default_factory=dict)

    # 상담 입력 확인 전용 상태
    # 실제 프로필 DB 변경과는 별개
    input_confirmation: dict|None=None
    busy: bool=False
    # Consultation-only is a server-owned choice for this session, not a turn flag.
    profile_consult_only: bool=False

    def input_state(self):
        state={'consultation_id':self.consultation_id,'messages':deepcopy(self.messages)}
        if self.snapshot: state['memory']={'last_advice_ref':self.snapshot['advice_ref']}
        return state

    def load_advice(self,ref):
        if not self.snapshot or self.snapshot['advice_ref']!=ref: return {'advice_ref':ref,'status':'unavailable'}
        # Do not give the planner full raw calculation records through this port.
        return {'status':'found',**deepcopy({k:v for k,v in self.snapshot.items() if k!='verified_state'})}

    def prepare_turn(self,question,*,answers=None,budget=None):
        from agent.supervisor.runtime import make_input
        from agent.consultation.context import collect_context, resolve_questions, canonical
        from agent.consultation.clarification import ClarificationInputError
        from agent.consultation.resume_search import restore
        from agent.supervisor.clarification import resolve_validated_answers
        from agent.supervisor.tools.profile_fields import READ_FIELDS,validate_profile
        state=make_input(self.input_state(),question)
        continuation=deepcopy(self.continuation or {})
        if answers and not continuation: raise ClarificationInputError('NO_PENDING_QUESTIONS','현재 답변할 추가 질문이 없습니다. 새 질문을 입력해 주세요.')
        if continuation:
            # Profile approval is resolved only by the authenticated approval endpoint,
            # never by interpreting a natural-language "yes" as a database write.
            if any(continuation.get(k) for k in ('basic_profile_changes','financial_profile_changes')):
                raise SessionError('PROFILE_APPROVAL_PENDING')
            # Preserve exact question IDs/scopes and plan identity, not stale DB profile.
            for k in ('intent','scenario_state','execution_plan','pending_input'):
                if k in continuation: state[k]=deepcopy(continuation[k])
            state['phase']='waiting_for_user'
        context=collect_context(continuation.get('consultation_context'),question,state['turn_id'],
                                first=not self.messages,resume=bool(continuation))
        old_context=continuation.get('consultation_context') or {}
        if continuation and (state.get('scenario_state') or any(q.get('status')=='pending' and (q.get('scenario_id') is not None or q.get('target') not in ('supervisor','profile')) for q in state.get('pending_input',[]))):
            # Scoped input must not become a shared consultation fact.
            context['facts']=deepcopy(old_context.get('facts') or {})
        if continuation and not state.get('scenario_state'):
            from agent.consultation.template_inputs import question_scopes
            owned=question_scopes(old_context)
            # Do not silently retain a contradictory resolved answer and a new fact.
            for q in state.get('pending_input',[]):
                if q.get('status')!='resolved' or q.get('target')!='supervisor' or q.get('scenario_id') is not None or q['id'] in owned:continue
                for f,val in q.get('answers',{}).items():
                    fact=(context.get('facts') or {}).get(canonical(f))
                    if isinstance(fact,dict) and fact.get('value')!=val:
                        raise ClarificationInputError('PREVIOUS_ANSWER_CONFLICT','이미 확인된 조건과 새로운 답변이 다릅니다. 이전 조건을 유지하거나 새 상담에서 변경된 조건으로 시작해 주세요.',q['id'],f)
        partial={}
        if continuation and state.get('pending_input'):
            if 'profile_preparation' in old_context:
                context['profile_preparation'] = deepcopy(old_context['profile_preparation'])
            done,partial=resolve_questions(state['pending_input'],context,question,state['turn_id'],
                                           explicit=answers,previous_partial=self.partial_answers,budget=budget,
                                           scenario_state=state.get('scenario_state'))
            if done:
                try:state.update(resolve_validated_answers(state,done))
                except ValueError:
                    raise ClarificationInputError('INVALID_PROFILE_OR_QUESTION_VALUE','프로필 또는 추가 질문에 해당하는 값의 형식을 확인해 주세요.') from None
                intent=deepcopy(state.get('intent') or {})
                supplied=deepcopy(intent.get('supplied_values') or {})
                for q in state['pending_input']:
                    if q.get('status')!='resolved' or q.get('scenario_id') is not None or q.get('target') not in ('profile','supervisor'): continue
                    for f,val in q.get('answers',{}).items():
                        path=f if f in READ_FIELDS else next((p for p in READ_FIELDS if p.rsplit('.',1)[1]==f),None)
                        if path:
                            d,k=path.split('.',1);validate_profile(d,{k:val});supplied[k]=val
                        elif canonical(f)=='age': supplied['age']=val
                if supplied:
                    intent['supplied_values']=supplied;state['intent']=intent
            restore(continuation.get('search_resume'),state,done,old_context,context)
        elif answers: raise ClarificationInputError('NO_PENDING_QUESTIONS','현재 답변할 추가 질문이 없습니다.')
        # An explicit historical clarification of a verified answer can reuse its exact
        # original evidence. It is not a new search or a fresh profile/contract read.
        if not continuation and _historical_question(question,self.snapshot):
            state.update(deepcopy(self.snapshot['verified_state']))
            state['phase']='planning'; context={'facts':{},'historical_advice_ref':self.snapshot['advice_ref']}
        if not continuation and not self.input_confirmation:
            from agent.supervisor.context.continuity.session import attach_active
            context=attach_active(context,self.active,state)
        state['consultation_context']=context
        return state,partial

    def commit(self,question,result,response,*,partial_answers=None):
        report=result.get('workflow_report') or {}
        from agent.profile.explicit_registration import NONBLOCKING_ACTIONS
        # A contract suggestion uses the existing optional approval store, not
        # the blocking scalar approval/clarification continuation. The result
        # is still awaiting user confirmation, never a verified advice result.
        nonblocking_profile = (report.get('status') == 'waiting_for_user'
                               and report.get('profile_action') in NONBLOCKING_ACTIONS
                               and not any(q.get('status') == 'pending' for q in result.get('pending_input') or [])
                               and not any(result.get(k) for k in ('basic_profile_changes', 'financial_profile_changes', 'execution_plan')))
        if not nonblocking_profile and (report.get('status')=='waiting_for_user' or result.get('phase')=='waiting_for_user'):
            saved={k:deepcopy(result[k]) for k in ('intent','scenario_state','execution_plan','pending_input','consultation_context','basic_profile_changes','financial_profile_changes') if k in result}
            from agent.consultation.resume_search import snapshot
            cached=snapshot(result)
            if cached is None and report.get('intake_only') and (self.continuation or {}).get('execution_plan')==saved.get('execution_plan'):
                cached=deepcopy((self.continuation or {}).get('search_resume'))
            if cached is not None: saved['search_resume']=cached
            # Optional reuse data never makes an otherwise valid waiting turn fail.
            if not _bounded(saved): saved.pop('search_resume',None)
            # If context is too large, fail visibly rather than silently lose question IDs.
            if not _bounded(saved): raise SessionError('CONSULTATION_STATE_TOO_LARGE')
            self.continuation=saved;self.partial_answers=deepcopy(partial_answers or {})
        else:
            self.continuation=None;self.partial_answers={}
            snapshot=_verified_snapshot(result,response)
            if snapshot:self.snapshot=snapshot

        from agent.supervisor.context.continuity.session import capture_active
        self.active=capture_active(result) if not self.continuation and report.get('status') in ('completed','partial') else None
        self.messages.extend([{'type':'human','content':question},{'type':'ai','content':response['answer']}])
        self.messages=self.messages[-8:]
        while len(self.messages)>2 and sum(len(m['content']) for m in self.messages)>32_000:self.messages=self.messages[2:]

    def pending_changes(self):
        c=self.continuation or {}
        return {x['change_id']:(k,x) for k in ('basic_profile_changes','financial_profile_changes')
                for x in c.get(k) or [] if isinstance(x,dict) and x.get('status')=='needs_confirmation' and x.get('change_id')}

    def resolve_change(self,change_id,status):
        found=self.pending_changes().get(change_id)
        if not found: raise SessionError('UNKNOWN_PROFILE_CHANGE')
        key,_=found; c=self.continuation
        c[key]=[x for x in c.get(key,[]) if x.get('change_id')!=change_id]
        self.approval_ids.pop(change_id,None)
        if not self.pending_changes():
            # Approval questions are not free-form user answers. Other unresolved
            # financial input questions remain pending for the next turn.
            c['pending_input']=[q for q in c.get('pending_input',[]) if not any('approval' in str(f).lower() or 'confirm' in str(f).lower() or '승인' in str(f) for f in q.get('fields',[]))]
            if isinstance(c.get('intent'),dict):c['intent']['profile_update_status']='not_needed'
        self.messages.append({'type':'ai','content':'프로필 변경이 승인되었습니다.' if status=='approved' else '프로필 변경 요청을 취소했습니다.'})
        self.messages=self.messages[-8:]


class ConsultationSessions:
    def __init__(self,*,max_sessions=256,ttl_seconds=1800):
        self.max_sessions=max_sessions;self.ttl_seconds=ttl_seconds;self._lock=RLock();self._sessions={}
    def _prune(self,now):
        for sid in [sid for sid,s in self._sessions.items() if not s.busy and now-s.touched>=self.ttl_seconds]:del self._sessions[sid]
    def remove_owner(self, owner):
        with self._lock:
            removed = 0
            for sid in [sid for sid, session in self._sessions.items() if session.owner == str(owner)]:
                del self._sessions[sid]
                removed += 1
            return removed
    @contextmanager
    def checkout(self,owner,consultation_id=None):
        with self._lock:
            now=monotonic();self._prune(now)
            if consultation_id:
                session=self._sessions.get(consultation_id)
                if session is None or session.owner!=owner:raise SessionError('CONSULTATION_UNAVAILABLE')
                if session.busy:raise SessionError('CONSULTATION_BUSY')
            else:
                if len(self._sessions)>=self.max_sessions:
                    idle=[s for s in self._sessions.values() if not s.busy]
                    if not idle:raise SessionError('CONSULTATION_CAPACITY')
                    del self._sessions[min(idle,key=lambda s:s.touched).consultation_id]
                consultation_id='consultation_'+uuid4().hex
                session=_Session(str(owner),consultation_id,now);self._sessions[consultation_id]=session
            session.busy=True
        try:yield session
        finally:
            with self._lock:session.busy=False;session.touched=monotonic()

sessions=ConsultationSessions()
