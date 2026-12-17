"""Template-first Supervisor: classify, read, merge, clarify, compile, validate.

This engine is independent of LangGraph/LLM and never writes a financial profile.
The bridge converts only supported drafts to the existing execution contract.
"""
from dataclasses import dataclass, field
from copy import deepcopy
from uuid import uuid4
import re
from agent.supervisor.planning.tasks.registry import REGISTRY
from agent.supervisor.planning.tasks.router import select_rule
from agent.supervisor.planning.tasks.calculation_catalog import CALCULATIONS,parse_calculation
from agent.supervisor.planning.tasks.lookup_catalog import LOOKUPS,parse_lookup
from agent.supervisor.context.intake import extract, fact, parse_single, check_value
from agent.supervisor.context.collector import collect, fixture_ports, merge_context
from agent.supervisor.planning.tasks.compiler import compile_template, value
from agent.supervisor.context.requirements import requirements, derive, conflicts

@dataclass
class Session:
    consultation_id: str = field(default_factory=lambda: 'consultation_'+uuid4().hex)
    template_id: str|None = None
    original_query: str = ''
    user_facts: dict = field(default_factory=dict)
    profile: dict = field(default_factory=dict)
    memory: dict = field(default_factory=lambda:{'retrieval_status':'not_requested','retrieved':[]})
    pending: list = field(default_factory=list)
    turn: int = 0
    previous_template: str|None = None
    completed: bool = False
    requested_fields: set = field(default_factory=set)
    memory_attempted: bool = False

class PlanningEngine:
    def __init__(self,read_profile=None,read_memory=None,selector=None,timeout=12):
        self.read_profile=read_profile;self.read_memory=read_memory;self.selector=selector;self.timeout=timeout

    @classmethod
    def from_fixture(cls,profile=None,memory=None,**kwargs):
        return cls(*fixture_ports(profile,memory),**kwargs)

    requirements = staticmethod(requirements)
    derive = staticmethod(derive)
    conflicts = staticmethod(conflicts)

    def run(self,question,session=None,*,answers=None,template_id=None,seed_facts=None,force_new=False,prefer_seed=False):
        if not isinstance(question,str) or len(question)>6000:raise ValueError('질문은 6000자 이내 문자열이어야 합니다.')
        if not question.strip() and not answers:raise ValueError('질문 또는 추가 답변을 입력해 주세요.')
        session=deepcopy(session) if session is not None else Session();prior=session.template_id
        is_resume=bool(session.pending and not force_new and not template_id)
        if is_resume:
            selected=select_rule(question,prior) if question else 'custom'
            # A new explicit unrelated intent is not a clarification answer.
            if selected not in ('custom',prior) and not answers:
                is_resume=False
        if not is_resume:
            if answers:raise ValueError('no active clarification to answer')
            selected=template_id or select_rule(question,prior)
            source='explicit_template' if template_id else 'rule'
            if selected=='custom' and self.selector and not template_id:
                try:selected=self.selector(question,prior);source='model'
                except Exception:source='model_failed_safe_fallback';selected='custom'
            if selected not in REGISTRY:raise ValueError('unknown template')
            session.previous_template=prior;session.template_id=selected;session.original_query=question;session.user_facts={};session.profile={};session.memory={'retrieval_status':'not_requested','retrieved':[]};session.pending=[];session.requested_fields=set();session.memory_attempted=False;session.completed=False
        else:source='resume';selected=prior
        session.turn+=1;t=REGISTRY[selected];reqs=self.requirements(selected,session.original_query)
        if seed_facts:
            for k,v in seed_facts.items():
                if isinstance(v,dict) and 'value' in v:session.user_facts[k]=deepcopy(v)
        fresh=extract(question,selected) if question else {}
        if is_resume and not answers and re.search(r'아니라|아니고|정정|잘못\s*말|수정할',question) and not fresh:
            raise ValueError('정정할 항목과 최종 값을 명확히 입력해 주세요. 이전 값은 변경하지 않았습니다.')
        # A bare confirmation is only bound to the unique pending field. Never
        # broadcast one amount/duration to multiple scopes.
        if is_resume and len(session.pending)==1 and not answers:
            f=session.pending[0]['fields'][0];r=next((r for r in reqs if r.field==f),None)
            if r and f not in fresh:
                single=parse_single(r,question)
                if single is not None:fresh[f]=single
        if is_resume and not answers and re.search(r'모르겠|미정|건너뛰',question) and len(session.pending)>1:
            # Multi-field unknown reply is ambiguous; don't mark all declined.
            pass
        if answers:
            active={q['id']:q['fields'][0] for q in session.pending}
            for qid,raw in answers.items():
                if qid not in active:raise ValueError('unknown or stale question ID')
                f=active[qid];r=next((x for x in reqs if x.field==f),None)
                if r is None:raise ValueError('unsupported field')
                if isinstance(raw,dict):
                    if set(raw)!={f}:raise ValueError('answer field mismatch')
                    raw=raw[f]
                if raw is None:incoming=fact(None,'사용자 확인 불가','user_declined')
                elif not check_value(r,raw):raise ValueError(f'invalid {f}')
                else:incoming=fact(raw,'structured input','user_reported')
                if f in fresh and fresh[f]['value']!=incoming['value']:raise ValueError(f'conflicting structured and natural answer: {f}')
                fresh[f]=incoming
        # Old derived values are not sticky. No invented correction from an unlabelled reply.
        session.user_facts.update(fresh)
        if prefer_seed and seed_facts:
            session.user_facts.update({k:deepcopy(v) for k,v in seed_facts.items() if isinstance(v,dict) and 'value' in v})
        fields=tuple(f for f in dict.fromkeys(t.reads) if f not in session.requested_fields and f not in session.user_facts)
        query=(session.original_query[:300] if t.memory and not session.memory_attempted else '')
        if fields or query:
            read=collect(self.read_profile,self.read_memory,fields,query,self.timeout);session.profile.update(read['profile']);session.requested_fields.update(fields)
            if query:session.memory=read['memory'];session.memory_attempted=True
            calls=read['calls']
        else:calls={'profile':0,'memory':0}
        facts,conflicts=merge_context(session.user_facts,session.profile,session.memory)
        self.derive(facts,selected,session.original_query+' '+question)
        bad=self.conflicts(facts,selected)
        old={q['fields'][0]:q for q in session.pending};pending=[];requirements=[]
        for r in reqs:
            f=facts.get(r.field);val=f.get('value') if f else None;state='available' if f and check_value(r,val) else 'declined' if f and f.get('source')=='user_declined' else 'missing' if f is None else 'invalid'
            message=None
            for k,msg in bad:
                if k==r.field:state='conflict';message=msg
            if state=='available' and r.field in ('monthly_contribution_krw','additional_monthly_krw','deposit_principal_krw') and val==0:state='zero_budget'
            blocking=r.required and r.source=='user' and state in ('missing','invalid','conflict')
            resolution='ask_user' if blocking else 'continue' if state=='available' else 'conditional_or_defer' if state in ('declined','zero_budget') else 'retrieve_evidence' if r.source=='catalog' else 'optional'
            requirements.append({'field':r.field,'label':r.label,'kind':r.kind,'stage':r.stage,'status':state,'required':r.required,'blocking':blocking,'resolution':resolution})
            if blocking:
                q=deepcopy(old.get(r.field) or {'id':f'ask_{uuid4().hex[:12]}','question':message or f'{r.label}을(를) 알려주세요.','fields':[r.field],'target':'supervisor','scenario_id':None,'status':'pending'})
                if message:q['question']=message
                pending.append(q)
        session.pending=pending
        compiled=compile_template(selected,session.original_query,facts)
        status='waiting_for_user' if pending else 'conditional' if any(r['required'] and r['status']!='available' for r in requirements) else 'ready'
        if selected=='custom':status='adaptive_required'
        if not pending and any(r['status']=='declined' for r in requirements if r['required']):status='conditional'
        if selected in ('context_correction','profile_update'):status='requires_existing_service'
        if selected=='deposit_allocation' and value(facts,'deposit_principal_krw')==0:status='conditional'
        if selected=='loan_eligibility' and value(facts,'loan_amount_krw')==0:status='conditional'
        if not pending:session.completed=True
        result={'schema_version':'supervisor.template.preview.v2','consultation_id':session.consultation_id,'turn':session.turn,'template_id':selected,'template_version':t.version,'template_title':t.title,'selection':source,'analysis_mode':t.mode,'status':status,'next_node':'ask_user' if pending else 'plan_validator' if status=='ready' and compiled['execution_plan']['tasks'] and not session.memory['retrieved'] else 'final_advice' if selected=='general' else 'review_or_adaptive','profile_reads':list(fields),'memory_query':query,'context_calls':calls,'profile_status':{k:v['status'] for k,v in session.profile.items()},'memory_status':session.memory['retrieval_status'],'memory_count':len(session.memory['retrieved']),'memory_review_required':bool(session.memory['retrieved']),'memory_references':[{'memory_type':item.get('memory_type'),'source_ref':item.get('source_ref'),'target_ref':item.get('target_ref')} for item in session.memory['retrieved'] if isinstance(item,dict)],'facts':facts,'conflicts':conflicts,'requirements':requirements,'pending_input':pending,**compiled,'execution_allowed':status=='ready' and bool(compiled['execution_plan']['tasks']) and not bool(session.memory['retrieved']),'preview_only':True}
        if selected in CALCULATIONS or selected in LOOKUPS:
            match=(parse_calculation(session.original_query) if selected in CALCULATIONS else parse_lookup(session.original_query))
            result['direct_template_match']=bool(match and match[0]==selected)
            if not result['direct_template_match']:
                result['control_flow']['runtime_mode']='recipe_guided_only_for_this_input'
        if compiled.get('scenario_execution_policy')=='guidance_only' or compiled.get('execution_blocker'):
            result['execution_allowed']=False
            if not pending:result['next_node']='review_or_adaptive'
        result['template_sources']={'scenario':'scenario_planning/registry.py','node':'node_planning/compiler.py','recipe':'node_planning/recipes/'}
        return result,session
