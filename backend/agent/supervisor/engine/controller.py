"""Active template-first Supervisor under the original production import paths.

Production uses the strict staged selector and deterministic compiler.
Legacy injected test fixtures and native Reason/Tools/Plan/Finalize publishers remain.
No parallel v2 application, no extra MainState keys, no DB writes here.
"""
from copy import deepcopy
from agent.supervisor.engine.contract_support import ContractAwareSupervisor as ContractSupport
from agent.supervisor.engine.state import copy_main_source, create_working_state
from agent.supervisor.services.profile_fields import FIELDS, READ_FIELDS, validate_profile, source_with_reads
from agent.supervisor.services.memory import latest_user_text
from agent.supervisor.engine.adaptive_decision import fast_decision, safe_new_turn
from agent.supervisor.planning.tasks.registry import REGISTRY
from agent.supervisor.planning.tasks.router import select_rule
from agent.supervisor.planning.tasks.calculation_catalog import CALCULATIONS,parse_calculation
from agent.supervisor.planning.tasks.lookup_catalog import LOOKUPS,parse_lookup
from agent.supervisor.planning.tasks.info_catalog import INFO,verify_info
from agent.supervisor.planning.tasks.flows import flow_for
from agent.supervisor.planning.engine import PlanningEngine
from agent.supervisor.engine.nodes.context_load import load
from agent.supervisor.engine.nodes.template_gate import direct_decision
from agent.graph.execution_policy import budget_scope
from agent.supervisor.engine.execution import native_runtime as semantic_runtime

# Rule routes an information request may hide behind (no personal data was needed to
# pick them). Personal consultation keeps its route: the classifier says so.
INFO_ELIGIBLE=frozenset({'custom','public_rate','saving_recommendation','deposit_allocation','loan_eligibility','policy_eligibility','policy_portfolio'})

class TemplateSupervisor(ContractSupport):
    """Request-local, backwards-compatible constructor for production, CLI and tests.

    info_classifier: optional semantic classifier for simple information templates
    (info_catalog). None keeps the rule routes only (tests, no model configured).
    """
    def __init__(self,decide=None,ports=None,*,budget=None,context_model=None,adaptive=None,info_classifier=None,semantic_selector=None,semantic_enabled=None,strict_runtime=None,**kwargs):
        self.strict_runtime = (decide is None) if strict_runtime is None else bool(strict_runtime)
        if self.strict_runtime:
            from agent.supervisor.engine.execution.strict_runtime import disabled_planner
            # Strict mode never creates a planning model. Explicitly injected
            # compatibility fixtures may still opt into the historical engine.
            if decide is None:
                decide = disabled_planner
                if semantic_enabled is None:
                    semantic_enabled = True
            kwargs['max_repairs'] = 0
            context_model = None
            info_classifier = None
            adaptive = True
        super().__init__(decide=decide,ports=ports,budget=budget,context_model=context_model,adaptive=adaptive,**kwargs)
        self.info_classifier=info_classifier
        self.semantic_selection=None
        self.locked_active=False
        self.continuity_guidance=None
        self.semantic_selector=semantic_runtime.configured_selector(self,semantic_selector,semantic_enabled,decide is not None)
        self.last_template_id=None;self.last_template_preview=None;self.template_gate=None
        real=self.decider
        def guided(context):
            if self.strict_runtime or self.locked_active:
                from agent.supervisor.engine.contracts import SupervisorContractError
                raise SupervisorContractError('LOCKED_PLAN_REPAIR_FORBIDDEN')
            if self.semantic_selection is not None:
                context={**context,"semantic_selection":self.semantic_selection.guidance()}
            if self.continuity_guidance is not None:
                context={**context,'consultation_continuity':deepcopy(self.continuity_guidance)}
            p=self.last_template_preview
            if p is not None and self.adaptive:
                # A guidance blueprint is not a trusted fact, result, approval, or
                # authority to publish a plan. Legacy validation remains mandatory.
                view={k:deepcopy(p[k]) for k in ('template_id','analysis_mode','status','checks','scenario_state','execution_plan')}
                view['instructions']='템플릿은 노드 연결 및 필수 계산의 초안. 현재 실제 State/근거/사용자 의도와 대조해 조정. 가정과 확인값 구분. 미확인 계약 ID·금리·자격·승인 생성 금지. 후보별 독립성과 기존 validator 준수.'
                if p['template_id'] in {'saving_recommendation','deposit_allocation','policy_eligibility','product_policy_combination'}:
                    tid=p['template_id']
                    # Use the preview's already-resolved requirement rows (e.g. deposit
                    # versus savings in a mixed request). They remain guidance only.
                    rows=p.get('requirements') or []
                    fields=[r['field'] for r in rows if r.get('required') and r.get('stage')=='intake']
                    view['minimum_intake_fields']=list(dict.fromkeys(fields))
                    view['preview_missing_intake_fields']=[r['field'] for r in rows if r.get('blocking') and r['field'] in fields]
                    view['optional_profile_read_fields']=list(REGISTRY[tid].reads)
                    view['instructions']+=' minimum_intake_fields는 해당 템플릿의 최소 입력 계약이다. preview_missing_intake_fields는 참고용으로 실제 현재 상태와 검증된 입력을 먼저 확인한다. optional_profile_read_fields는 확보되면 관련 조건·선호·납입 여력에 활용하되 누락 또는 조회 실패만으로 계획을 보류하거나 재질문하지 않는다. 정책 후보 검색의 사전 공통 필수 프로필은 없다. 실제 후보 자격, 명시적 추가 목표, 계약/승인 및 전문 Agent의 필수 입력 검증은 기존 계약대로 처리한다. 검색/계산 방법과 후보 선택은 담당 Agent의 기존 권한을 유지한다.'
                context={**context,'template_guidance':view}
            decision=semantic_runtime.enforce_exclusions(self.semantic_selection,real(context))
            if self.continuity_guidance and isinstance(decision,dict) and decision.get('kind')=='submit_plan':
                rel=self.continuity_guidance['relation']
                sid=rel.get('scenario_id')
                if sid and decision.get('selected_scenario_id')!=sid:
                    from agent.supervisor.engine.contracts import SupervisorContractError
                    raise SupervisorContractError('CONTINUITY_SCENARIO_MISMATCH: 인증된 이전 선택 분기만 사용하세요.')
            return decision
        self.decider=guided

    @classmethod
    def from_env(cls, *, ports=None, budget=None, planner=None, **kwargs):
        """Shared real web/CLI factory; direct injected constructors remain offline.

        Load the existing dotenv directly before resolving settings.
        No model name or extra deployment flag is required by this factory.
        """
        from pathlib import Path
        from dotenv import load_dotenv
        from agent.supervisor.engine.execution.strict_runtime import disabled_planner
        load_dotenv(Path(__file__).resolve().parents[3] / '.env', override=False)
        kwargs['strict_runtime'] = True
        kwargs['adaptive'] = True
        kwargs['semantic_enabled'] = True
        kwargs['info_classifier'] = None
        return cls(decide=planner or disabled_planner, ports=ports, budget=budget, **kwargs)

    def _preview(self,work,question,tid):
        """Generate only local guidance using already obtained observations."""
        self.last_template_id=tid
        try:
            src=source_with_reads(work);ctx=src.get('consultation_context') or {}
            profile={d:deepcopy(src.get(d,{})) for d in FIELDS}
            memory=(src.get('memory') or {}).get('retrieved') or []
            p,_=PlanningEngine.from_fixture(profile,memory).run(question,template_id=tid,seed_facts=ctx.get('facts') or {},prefer_seed=True)
            self.last_template_preview=p
            self._emit('template_compile',{'template_id':tid,'runtime_mode':flow_for(tid).mode,'draft_tasks':len(p['execution_plan']['tasks']),'missing_count':len(p['pending_input'])},route='requirements')
        except Exception:self._note('TEMPLATE_PREVIEW_UNAVAILABLE')

    def _gate(self,tid,decision,reason):
        # Why this turn did or did not take its prepared template: bounded codes only.
        self.template_gate={'template_id':tid,'decision':'direct' if decision is not None else 'guided',
                            **({} if decision is not None else {'reason':reason})}
        self._note('TEMPLATE_GATE',**self.template_gate)

    def _contract_intake(self,work,*,statement=None,contract_name=None):
        # Equivalent to the existing contract-aware read-only hook, but run once
        # after this pipeline's preflight. Do not use catalogue data as personal terms.
        # A completed statement is read instead of the latest short answer.
        if self.budget is None or work['source'].get('phase')=='executing':return
        try:
            from agent.supervisor.services.contract_intake import prepare_contract_context
            with budget_scope(self.budget):intake=prepare_contract_context(
                self,work,latest_text_fn=(lambda _:statement) if statement else None,contract_name=contract_name)
            if intake is not None:
                ctx=deepcopy(work['source'].get('consultation_context') or {})
                ctx.pop('reported_contracts_v2',None)
                if intake.get('records'):ctx['reported_contracts_v2']=intake
                work['source']['consultation_context']=ctx;self.phase2_context=intake
        except Exception:self._note('CONTRACT_INTAKE_FAILED')

    def _classify_info(self,question):
        """Semantic information route: the model proposes, verify_info grounds every slot."""
        if self.info_classifier is None or len(question)>300:return None
        if self.budget is not None and not self.budget.can_work(min_seconds=4,min_calls=1):return None
        try:
            with budget_scope(self.budget):raw=self.info_classifier(question)
        except Exception:self._note('INFO_CLASSIFIER_FAILED');return None
        label=raw.get('template_id') if isinstance(raw,dict) else None
        accepted=verify_info(question,raw)
        self._note('INFO_CLASSIFIED',label=label if isinstance(label,str) else None,accepted=accepted is not None)
        return accepted

    def _direct_public(self,tid,d,source,continuing,agents):
        # Single-purpose public/computation route: no Profile, Memory or dynamic planning.
        self.last_template_id=tid
        self._first_decision=d
        source['memory']=self._skip_memory(source)
        work=create_working_state(source)
        label=agents[0] if len(agents)==1 else 'search'
        self._route('advanced',label+'_only_'+d['kind'])
        self._emit('template_route',{'template_id':tid,'runtime_mode':flow_for(tid).mode,'resumed':continuing},route='requirements')
        self._emit('requirements_gate',{'template_id':tid,'decision':d['kind'],'questions':len(d.get('pending_input',[])), 'profile_reads':0,'memory_reads':0,'search_tasks':len([t for t in (d.get('execution_plan') or {}).get('tasks',[]) if t['agent'] in ('product','policy')])},route='reason')
        if d['kind']=='submit_plan':
            self._emit('template_compile',{'template_id':tid,'task_ids':[t['task_id'] for t in d['execution_plan']['tasks']],'agents':sorted({t['agent'] for t in d['execution_plan']['tasks']})},route='plan')
        return work

    def run(self,main_state,*,use_graph=True):
        # Request-local port overrides (memory opt-out) never leak to another turn.
        original_ports=self.ports
        try:
            outcome=super().run(main_state,use_graph=use_graph)
            # The parent already copies template_gate into its server-only workflow
            # report. Record IDs, not private values or newly invented MainState keys.
            ids=[]
            if self.semantic_selection is not None:
                ids=[s.template_id for s in self.semantic_selection.route.selections]
            elif self.continuity_guidance and self.continuity_guidance['relation']['kind']=='select_scenario':
                ids=self.continuity_guidance['active']['template_ids']
            elif self.template_gate and self.template_gate.get('decision')=='direct' and self.last_template_id:
                ids=self.template_gate.get('continuity_template_ids') or [self.last_template_id]
            if ids and outcome.next_node=='plan_validator':
                self.template_gate={**(self.template_gate or {'template_id':ids[0],'decision':'guided'}),
                                    'continuity_template_ids':list(ids)}
            from agent.supervisor.context.memory_metadata import attach_memory_candidates
            return attach_memory_candidates(outcome, main_state, self.semantic_selection)
        finally:
            self.ports=original_ports
            self.locked_active=False
            self.semantic_selection=None
            self.continuity_guidance=None

    def reason(self, state):
        if (self.strict_runtime or self.locked_active) and self._first_decision is None:
            from agent.supervisor.engine.contracts import SupervisorContractError
            raise SupervisorContractError('LOCKED_PLAN_REPAIR_FORBIDDEN')
        return super().reason(state)

    def initial(self,main_state):
        self.semantic_selection=None
        self.locked_active=False
        self.continuity_guidance=None
        self.last_template_id=None;self.last_template_preview=None;self.phase2_context=None;self._first_decision=None;self.template_gate=None
        # Server-owned, request-local nonblocking Profile action. Never a model output.
        self.profile_action=None
        if self.strict_runtime:
            from agent.supervisor.engine.execution.strict_runtime import initial
            return initial(self, main_state)
        if not self.adaptive:return super().initial(main_state)
        source=copy_main_source(main_state)
        latest=latest_user_text(source) or '';ctx=source.get('consultation_context') or {}
        continuing=source.get('phase')=='waiting_for_user'
        question=(ctx.get('original_query') or latest) if continuing else latest
        tid=select_rule(question)
        # Preserve old authoritative paths: historical advice, existing execution
        # plans/retries, profile approval, explicit custom or unresolved changes.
        busy=bool(ctx.get('historical_advice_ref') or source.get('execution_plan') or source.get('scenario_state') or source.get('phase')=='executing'
                  or any(source.get(k) for k in ('basic_profile_changes','financial_profile_changes','agent_results','review_results'))
                  or (source.get('intent') or {}).get('profile_update_status') in {'waiting','pending'})
        protected=busy or tid in {'custom','context_correction','profile_update'}
        # Validate any preloaded authenticated snapshot before entering a direct route.
        for domain in FIELDS:
            if domain in source:validate_profile(domain,source[domain])
        # Exact user-specified calculations and public facts are independent of account data.
        # Bypass Profile, Memory, prior advice and dynamic planning entirely.
        # Keep the existing publisher/validator and all approval/replan guards.
        if not protected and ((tid in CALCULATIONS and parse_calculation(question)) or (tid in LOOKUPS and parse_lookup(question))):
            try:
                d=direct_decision(tid,question,source)
                if d is not None:
                    return self._direct_public(tid,d,source,continuing,(LOOKUPS[tid].agent,) if tid in LOOKUPS else ('fund',))
            except Exception:self._note('CALCULATION_PROMOTION_REJECTED')
        # General/public direct only under the original exact-match safe boundary.
        from agent.supervisor.engine.execution.prepared_resume import restore_selection
        selected=restore_selection(self,source,question,busy=busy) if continuing else None
        if selected is not None:
            self.semantic_selection=selected
            self._note('PROFILE_CONTEXT_RESUMED', template_ids=selected.request['template_ids'])
            return semantic_runtime.enter(self,source,question,selected)
        fast_route,fast=fast_decision(source,latest)
        selected=semantic_runtime.choose(self,source,question,tid,busy=busy,continuing=continuing,fast=fast,scenario_aware=True)
        if selected is not None and selected.request is None and selected.template_id in {'profile_update','context_correction','custom'}:
            # A semantic control route returns to its existing protected native path.
            # It is not a profile write authorization or an executable plan.
            tid = selected.template_id
            protected = True
            selected = None
        if selected is not None:
            self.semantic_selection=selected
            return semantic_runtime.enter(self,source,question,selected)
        if self.continuity_guidance and self.continuity_guidance['relation'].get('scenario_id'):
            # Resolve the old branch through the authenticated advice port and
            # existing planner; do not fall into an unrelated direct recipe.
            work=super().initial(main_state)
            if self._first_decision and self._first_decision.get('kind')=='submit_plan':
                self._first_decision=None
            return work
        # Simple information requests (product/policy lookup, search, comparison):
        # semantic classification, grounded slots, agent and order only. An
        # unmatched ('custom') question is eligible; existing work never is.
        if fast is None and not busy and not continuing and tid in INFO_ELIGIBLE:
            info=self._classify_info(question)
            if info is not None:
                itid,slots=info
                try:
                    d=direct_decision(itid,question,source,slots=slots)
                    if d is not None:
                        self._gate(itid,d,None)
                        return self._direct_public(itid,d,source,continuing,INFO[itid].agents)
                except Exception:self._note('INFO_PROMOTION_REJECTED')
        if fast is not None or protected or tid in {'general','public_rate'}:
            self._gate(tid,None,'PROTECTED_STATE' if protected else 'FAST_ROUTE')
            work=super().initial(main_state)
            if tid not in {'general','public_rate','custom','profile_update','context_correction'} and self._first_decision is None:self._preview(work,question,tid)
            return work
        # New standalone or clarification-only continuation. Do not use old
        # original intent when the latest message explicitly changes the plan.
        if continuing and select_rule(latest) not in {'custom',tid}:
            self._gate(tid,None,'CONTINUATION_CHANGED_REQUEST')
            return super().initial(main_state)
        template=REGISTRY[tid]
        fields=tuple(f for f in dict.fromkeys(template.reads) if f in READ_FIELDS)
        # A zero dynamic-tool budget is not an authorization to make extra reads.
        allow_prefetch=self.max_tool_calls>0 and (self.budget is None or self.budget.can_work(min_seconds=4,min_calls=1))
        if not allow_prefetch:fields=()
        self.last_template_id=tid
        self._emit('template_route',{'template_id':tid,'runtime_mode':flow_for(tid).mode,'resumed':continuing},route='context_read')
        with budget_scope(self.budget):
            work=load(self,source,fields,question if template.memory and allow_prefetch else '')
        if tid in {'contract_switch','deposit_switch','policy_switch','maintain_and_add','contract_maturity','loan_refinance','loan_repayment','debt_vs_savings'}:
            self._contract_intake(work)
        if tid=='product_policy_combination':self._preview(work,question,tid)
        # Direct promotion only for narrowly proven simple first/resumed routes.
        guided_kind=(work['source'].get('consultation_context') or {}).get('guided_kind')
        plain=(safe_new_turn(source) or (continuing and not source.get('execution_plan')))
        simple_proven=plain and ((tid=='saving_recommendation' and guided_kind=='savings') or (tid=='deposit_allocation' and guided_kind=='deposit') or (tid=='product_policy_combination' and not continuing and self.last_template_preview is not None and self.last_template_preview['status']=='ready'))
        if not plain:self._gate(tid,None,'NOT_NEW_TURN')
        if plain:
            why=[]
            try:
                d=direct_decision(tid,question,source_with_reads(work),simple_proven=simple_proven,why=why)
                self._gate(tid,d,why[-1] if why else 'NOT_DIRECT_TEMPLATE')
                if d is not None:
                    self._first_decision=d
                    self._route('advanced','template_'+d['kind'])
                    self._emit('requirements_gate',{'template_id':tid,'decision':d['kind'],'questions':len(d.get('pending_input',[]))},route='reason')
                    return work
            except Exception:
                self._note('TEMPLATE_PROMOTION_REJECTED');self._gate(tid,None,'TEMPLATE_PROMOTION_REJECTED')
        if self.last_template_preview is None:self._preview(work,question,tid)
        self._route('advanced','template_guided_reason')
        return work
