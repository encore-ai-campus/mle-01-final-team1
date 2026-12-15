"""Production supervisor: bounded context intake and safe single-strategy plans.
Legacy Supervisor contracts/validators remain the execution authority.
"""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from agent.graph.execution_policy import budget_scope, enabled, env_int, measured
from agent.consultation.context import guided_plan
from agent.supervisor.engine.adaptive_decision import fast_decision
from agent.supervisor.engine.executor import Supervisor
from agent.supervisor.engine.state import copy_main_source, create_working_state
from agent.supervisor.engine.state_policy import checked_node_update
from agent.supervisor.engine.contracts import SupervisorContractError, validate_decision
from agent.supervisor.engine.nodes import reason as reason_node
from agent.supervisor.services.profile_fields import FIELDS, READ_FIELDS, validate_profile, profile_availability
from agent.supervisor.services.memory import call_memory, latest_user_text, merge_memory
from agent.supervisor.services.ports import MEMORY_TYPES, select_memory_items, memory_request_key
from agent.supervisor.services.advice import prior_advice_observation

GUIDED_FIELDS=("basic_profile.birth_date","basic_profile.employment_status","financial_profile.monthly_net_income_krw","financial_profile.available_assets_krw")

class AdaptiveSupervisor(Supervisor):
    def __init__(self,*,budget=None,context_model=None,adaptive=None,**kwargs):
        if adaptive is None: adaptive=enabled('SUPERVISOR_ADAPTIVE_ENABLED',True) and kwargs.get('decide') is None
        kwargs.setdefault('max_reason_calls',env_int('SUPERVISOR_MAX_REASON_CALLS',6,1,12))
        kwargs.setdefault('max_tool_calls',env_int('SUPERVISOR_MAX_TOOL_CALLS',4,0,6))
        super().__init__(**kwargs);self.budget=budget;self.adaptive=adaptive;self.context_model=context_model;self._first_decision=None

    def _route(self,route,reason):
        if self.budget is not None:self.budget.choose_route(route,reason)
        self._emit('decision_route',{'route':route,'code':reason})

    def _note(self,code,**fields):
        if self.budget is not None:self.budget.note(code,**fields)

    @staticmethod
    def _skip_memory(source):
        previous=source.get('memory') or {}; result={'retrieval_turn_id':source.get('turn_id'),'retrieval_consultation_id':source.get('consultation_id'),'prefetch_status':'not_requested','retrieval_status':'not_requested','retrieved':[]}
        if previous.get('last_advice_ref'):result['last_advice_ref']=previous['last_advice_ref']
        return result

    def _memory_for_query(self,source,query):
        args={'query':query,'limit':10,'memory_types':list(MEMORY_TYPES)}
        port=self.ports.retrieve_memory or self.ports.load_memory_context
        result=call_memory(port,args) if port else {'retrieval_status':'not_requested','retrieved':[]}
        mem=self._skip_memory(source);mem.update(prefetch_status=result['retrieval_status'],retrieval_status=result['retrieval_status'],retrieved=select_memory_items(result['retrieved'],10))
        self._note('MEMORY_READ',status=result['retrieval_status'],count=len(mem['retrieved']))
        return mem,{'name':'retrieve_memory','request':args,'result':result} if port else None

    def _profile_observation(self,state,fields):
        if not fields or self.max_tool_calls==0 or self.ports.get_profile_fields is None:return None
        local=deepcopy(state);args={'operation':'inspect','instruction':'이번 상담에 필요한 필드 일괄 조회','is_temporary':True,'fields':list(fields)}
        local['decision']={'kind':'call_tool','reason':'필요 정보 조회','tool_name':'profile_agent','tool_input':args}
        with measured(self.budget,'context.profile'),budget_scope(self.budget):result=super().tools(local)
        obs=result['observations'][-1];statuses=obs['result'].get('field_status',{})
        self._note('PROFILE_READ',statuses={k:sum(v==k for v in statuses.values()) for k in set(statuses) if k in ('available','missing','failed','access_denied','unavailable','not_loaded','unknown')})
        return obs

    @staticmethod
    def _memory_query(question,previous):
        # Use one bounded topic read instead of 5 sequential speculative queries.
        if previous.get('last_advice_ref'):return question[:300]
        for topic in ('전세','적금','예금','청년정책','정책','대출','저축','독립','비상금'):
            if topic in question:return topic
        return question[:300]

    def _batch(self,source,fields,query):
        state=create_working_state(source); profile_obs=memory_obs=None
        def read_memory():
            with measured(self.budget,'context.memory'),budget_scope(self.budget):
                return self._memory_for_query(source,query) if query else (self._skip_memory(source),None)
        if fields and query and self.max_tool_calls>0:
            with ThreadPoolExecutor(max_workers=2,thread_name_prefix='context-read') as pool:
                pf=pool.submit(self._profile_observation,state,fields);mf=pool.submit(read_memory)
                profile_obs=pf.result();memory,memory_obs=mf.result()
        else:
            profile_obs=self._profile_observation(state,fields);memory,memory_obs=read_memory()
        source['memory']=memory;state['source']=source
        # Preflight reads have their own fixed cap. Do not charge the planner's
        # dynamic tool slots twice for server-initiated observations.
        for obs in (profile_obs,memory_obs):
            if obs is not None:state['observations'].append(obs)
        prior=prior_advice_observation(source,self.ports.load_advice_snapshot)
        if prior is not None:state['observations'].append(prior)
        return state

    def initial(self,main_state):
        self._first_decision=None
        if not self.adaptive:
            with budget_scope(self.budget):return super().initial(main_state)
        for domain in FIELDS:
            if domain in main_state:validate_profile(domain,main_state[domain])
        source=copy_main_source(main_state);question=latest_user_text(source) or '';ctx=source.get('consultation_context') or {};previous=source.get('memory') or {}
        # Historical explanations use the same original run IDs and verified sources.
        if ctx.get('historical_advice_ref') and source.get('execution_plan') and not source.get('scenario_state'):
            self._first_decision={'kind':'compose','reason':'직전 검증 자료의 조건부 설명','intent':{'purpose':'직전 상담 자료 기준의 적용 조건 및 오해 정정; 새로운 공시 조회 아님','operation':'continue','target_advice_ref':ctx['historical_advice_ref']}}
            validate_decision(self._first_decision);self._route('followup','verified_historical_explanation');source['memory']=self._skip_memory(source);return create_working_state(source)
        route,decision=fast_decision(source,question)
        if decision is not None:
            validate_decision(decision);self._first_decision=decision;self._route(route,'explicit_whole_question');source['memory']=self._skip_memory(source);return create_working_state(source)
        # Same-turn replan: retain previous observations in MainState/cache, no second preflight.
        if source.get('phase')=='executing' or (source.get('execution_plan') and source.get('phase')!='waiting_for_user'):
            self._route('advanced','existing_plan_or_replan')
            if previous.get('retrieval_turn_id')==source.get('turn_id'):
                return create_working_state(source)
            with budget_scope(self.budget):return super().initial(main_state)
        guided=ctx.get('guided_kind')
        if guided in ('deposit','savings') and not source.get('scenario_state') and not source.get('execution_plan') and not any(source.get(k) for k in ('basic_profile_changes','financial_profile_changes')):
            state=self._batch(source,GUIDED_FIELDS,'적금' if guided=='savings' else '예금')
            # If relevant long-term preferences are found, let the full planner use them.
            decision=guided_plan(guided,ctx)
            if (decision and decision['kind']=='ask_user') or (state['source'].get('memory') or {}).get('retrieval_status')!='found':
                if decision is not None:
                    # All pending questions must be resolved before a plan is issued.
                    pending=[q for q in source.get('pending_input') or [] if q.get('status')=='pending']
                    if decision['kind']=='submit_plan' and pending:decision=None
                    if decision is not None:
                        validate_decision(decision);self._first_decision=decision;self._route('guided_'+guided,'validated_intake');return state
            self._route('advanced','guided_requires_full_planning');return state
        self._route('advanced','full_planner');context=None
        try:
            # The decision override is classification-only. Do not create a second
            # preflight call simply because that deployment setting is present.
            model=self.context_model
            if model is not None and (self.budget is None or self.budget.can_work(min_seconds=8,min_calls=2)):
                with budget_scope(self.budget):
                    context=model(question=question,recent=reason_node._messages(source)[-4:],available=profile_availability(source),allowed_fields=READ_FIELDS)
        except Exception:
            self._note('CONTEXT_DECISION_FAILED');context=None
        fields=context.profile_fields if context else ()
        query=(context.memory_query or (question[:300] if previous.get('last_advice_ref') else '')) if context else self._memory_query(question,previous)
        return self._batch(source,fields,query)

    def _allowed_tool(self,state,decision):
        name=decision.get('tool_name');args=decision.get('tool_input') or {};obs=state.get('observations',[])
        if name=='profile_agent' and args.get('operation')=='inspect':
            attempted={f for o in obs if o.get('name')==name and (o.get('request') or {}).get('operation')=='inspect' for f in (o.get('request') or {}).get('fields',[])}
            if set(args.get('fields') or [])<=attempted:return False
        if name=='retrieve_memory':
            if merge_memory(state['source'],obs).get('retrieval_status') in ('failed','access_denied'):return False
            try:
                key=memory_request_key(args)
                if any(o.get('name')==name and o.get('request') and memory_request_key(o['request'])==key for o in obs):return False
            except SupervisorContractError:return False
        return not any(o.get('name')==name and o.get('request')==args for o in obs)

    def reason(self,state):
        with budget_scope(self.budget):
            if self._first_decision is not None and state.get('reason_calls',0)==0:
                decision=self._first_decision;self._first_decision=None
                update=checked_node_update('reason',{'decision':deepcopy(decision),'reason_calls':1,'retry':False});self._emit('reason',update,route=reason_node.route({**state,**update}));return update
            if not self.adaptive:return super().reason(state)
            if self.budget is not None and self.budget.route not in ('advanced','followup'):
                self._route('advanced','fast_plan_escalated')
            count=state.get('reason_calls',0)+1
            if count>self.max_reason_calls:raise SupervisorContractError('SUPERVISOR_REASON_LIMIT')
            context=reason_node.build_context(self,state,count)
            ctx=(state.get('source') or {}).get('consultation_context') or {}
            context['consultation_inputs']=deepcopy(ctx.get('facts') or {})
            slots=max(0,self.max_tool_calls-state.get('tool_calls',0));left=self.max_reason_calls-count
            allow_tools=slots>0 and left>0 and (self.budget is None or self.budget.can_work(min_seconds=8,min_calls=2))
            context['execution_policy']={'allow_tools':allow_tools,'remaining_tool_calls':slots,'remaining_reason_calls':left,**(self.budget.planning_capacity() if self.budget else {})}
            if not allow_tools:context['execution_policy']['instruction']='도구 추가 호출 금지. 확보한 정보로 계획/조건부 답변을 제출하거나 실제 필수 누락만 질문하고 종료.'
            try:
                decision=self.decider(context);validate_decision(decision)
                if decision['kind']=='call_tool' and (not allow_tools or not self._allowed_tool(state,decision)):
                    self._note('SUPERVISOR_REDUNDANT_OR_LIMITED_TOOL');raise SupervisorContractError('중복/한도 도구 호출 금지. 현재 정보로 submit_plan 또는 ask_user를 반환하세요.')
            except SupervisorContractError as exc:
                decision={'kind':'invalid','reason':str(exc)}
            update=checked_node_update('reason',{'decision':deepcopy(decision),'reason_calls':count,'retry':False});self._emit('reason',update,route=reason_node.route({**state,**update}));return update

    def run(self,main_state,*,use_graph=True):
        with budget_scope(self.budget),measured(self.budget,'supervisor'):return super().run(main_state,use_graph=use_graph)
