"""Clean single-consultation orchestration. Parent owns execution and persistence.

New scenario splitting is intentionally PASS. Real profile/memory access is
available only through one injected resolve_context port. No fallback directly
calls a memory service or fabricates context.
"""
from __future__ import annotations
from copy import deepcopy
from dataclasses import replace
from uuid import uuid4
from threading import RLock
from agent.supervisor.testing.standalone.binding import build_binding
from agent.supervisor.engine.semantic_contracts import ContractError, Outcome, Route, Turn
from agent.supervisor.planning.semantic.composer import compose, request_for_unresolved
from agent.supervisor.context.profile.resolver import validate_response, empty_response, json_context
from agent.supervisor.engine.semantic_contracts import LegacyRouteRequired

class Supervisor:
    def __init__(self, catalog, decision, compiler, profile=None, *, can_work=None):
        self.catalog=catalog
        self.decision=decision
        self.compiler=compiler
        self.profile=profile
        self.can_work=can_work or (lambda: True)
        # Preview-local authoritative continuation store. Production must use owner-scoped session storage.
        self._tickets = {}
        self._ticket_lock = RLock()

    def start(self, turn: Turn):
        """A new consultation unit. Existing approval/recovery state must be routed by parent first."""
        with self._ticket_lock:
            for token, old in list(self._tickets.items()):
                if old['turn'].consultation_id==turn.consultation_id:
                    self._tickets.pop(token)
        if not self.can_work():
            return Outcome('unavailable',reason='BUDGET_EXCEEDED')
        try:
            route=self.decision(turn,self.catalog)
        except Exception as e:
            return Outcome('legacy_adaptive_required',reason='DECISION_FAILED:'+type(e).__name__)
        return self._route(turn,route)

    def _route(self, turn, route, *, ref_attempted=False):
        if not isinstance(route,Route):
            return Outcome('unavailable',reason='DECISION_CONTRACT')
        if route.kind=='resolve_reference':
            if ref_attempted:
                return Outcome('clarification_required',route,reason='REFERENCE_STILL_UNRESOLVED')
            try:
                request=compose(turn,route,self.catalog,reference_only=True)
            except Exception as e:
                return Outcome('unavailable',route,reason='CONTEXT_REQUEST_INVALID:'+type(e).__name__)
            return self._resolve(turn,route,request,{},reference_only=True)
        if route.kind=='clarify':
            return Outcome('clarification_required',route,reason='PURPOSE_AMBIGUOUS')
        if route.kind=='out_of_scope':
            return Outcome('guardrail_review_required',route,reason='MODEL_PROPOSED_OUT_OF_SCOPE')
        if route.kind!='template':
            return Outcome('legacy_adaptive_required',route,reason='NO_SAFE_TEMPLATE')
        if not route.selections or len(route.selections)>4 or len({s.template_id for s in route.selections})!=len(route.selections):
            return Outcome('unavailable',route,reason='INVALID_SELECTION')
        if any(s.template_id not in self.catalog for s in route.selections):
            return Outcome('unavailable',route,reason='UNKNOWN_TEMPLATE')
        # These retain legacy approval/comparison/followup routes until their native
        # publishing adapter is integrated. Do not silently reinterpret the request.
        if any(s.template_id in {'profile_update','custom','product_policy_combination','public_rate'} for s in route.selections):
            return Outcome('legacy_adaptive_required',route,reason='PROTECTED_OR_LEGACY_RECIPE')
        try:
            request=compose(turn,route,self.catalog,requirement_resolver=getattr(self.compiler,"requirements_for",None))
            seed={}
            for s in route.selections:
                public=self.compiler.extract_public(s,turn.question) or {}
                requested={(r['scope'],r['field']) for r in request['required_information']+request['optional_information']}
                for field,row in public.items():
                    key=(s.scope,field)
                    if key not in requested:
                        continue
                    value=self.compiler.validate_value(field,row['value'])
                    seed[key]={'scope':key[0],'field':field,'value':value,'source':'current_message','source_ref':turn.turn_id}
            if not request_for_unresolved(request,seed):
                ctx=validate_response(request,empty_response(request),self.compiler,seed=seed)
                return self._plan(turn,route,request,ctx,seed)
        except Exception as e:
            return Outcome('legacy_adaptive_required',route,reason='COMPOSITION_OR_EXTRACTION_FAILED:'+type(e).__name__)
        return self._resolve(turn,route,request,seed)

    def _resolve(self,turn,route,request,seed,*,answers=None,reference_only=False,prior_questions=None):
        if self.profile is None:
            return Outcome('profile_integration_required',route,request,reason='RESOLVE_CONTEXT_PORT_NOT_BOUND')
        if not self.can_work():
            return Outcome('unavailable',route,request,reason='BUDGET_EXCEEDED')
        try:
            raw=self.profile(deepcopy(request),answers=deepcopy(answers))
            ctx=validate_response(request,raw,self.compiler,seed=seed)
            # Every structured answer must agree with the returned canonical value.
            # A reference answer is not a scalar financial fact; its resolution stays with Profile.
            for q in prior_questions or []:
                for field,value in (answers or {}).get(q['id'],{}).items():
                    key=(q['scope'],field)
                    if field=='context_reference':
                        continue
                    if value is None:
                        if key in ctx['resolved'] or ctx['missing'].get(key)!='declined':
                            raise ContractError('DECLINE_NOT_HONORED')
                    else:
                        expected=self.compiler.validate_value(field,value)
                        if key not in ctx['resolved'] or ctx['resolved'][key]['value']!=expected:
                            raise ContractError('ANSWER_VALUE_MISMATCH')
            # A resume may keep the existing question, but cannot repurpose an ID.
            if prior_questions:
                old={q['id']:(q['scope'],tuple(q['fields'])) for q in prior_questions}
                for q in ctx['questions']:
                    if q['id'] in old and old[q['id']]!=(q['scope'],tuple(q['fields'])):
                        raise ContractError('QUESTION_ID_REASSIGNED')
                # A direct decline must not reappear as the same blocking field.
                for q in prior_questions:
                    reply=(answers or {}).get(q['id'],{})
                    declined={f for f,v in reply.items() if v is None}
                    if any(n['scope']==q['scope'] and declined.intersection(n['fields']) for n in ctx['questions']):
                        raise ContractError('DECLINED_FIELD_REASKED')
        except Exception as e:
            return Outcome('context_unavailable',route,request,reason='PROFILE_PORT_OR_CONTRACT_FAILED:'+type(e).__name__)
        if ctx['status']=='intent_changed':
            return Outcome('new_intent_required',route,request,json_context(ctx),reason='PROFILE_REPORTED_INTENT_CHANGE')
        if ctx['status']=='confirmation_required':
            return Outcome('native_confirmation_required',route,request,json_context(ctx),reason='EXISTING_APPROVAL_FLOW')
        if reference_only:
            mem=ctx['memory'].get('reference_resolution',{})
            if mem.get('reference_status')=='resolved':
                if not self.can_work():
                    return Outcome('unavailable',route,request,json_context(ctx),reason='BUDGET_EXCEEDED')
                try:
                    new=self.decision(turn,self.catalog,reference_context={'reference':route.reference,'summary':mem['reference_summary']})
                except Exception as e:
                    return Outcome('legacy_adaptive_required',route,request,json_context(ctx),reason='REFERENCE_CLASSIFICATION_FAILED:'+type(e).__name__)
                # Never lose the user's explicit memory opt-out on reclassification.
                if isinstance(new,Route) and route.memory_opt_out:
                    new=replace(new,memory_opt_out=route.memory_opt_out)
                # Retain the grounded reference obligation after classification.
                if new.kind=='template' and not any(s.reference for s in new.selections):
                    if len(new.selections)!=1:
                        return Outcome('legacy_adaptive_required',new,request,json_context(ctx),reason='REFERENCE_SCOPE_UNRESOLVED')
                    new=replace(new,reference=route.reference,selections=(replace(new.selections[0],reference=route.reference),))
                # The next profile call must reuse this reference using its own authenticated
                # request-local cache. Never send prior raw memory as an asserted current fact.
                return self._route(turn,new,ref_attempted=True)
            return self._waiting_or_unavailable(turn,route,request,ctx,seed,reference_only=True)
        return self._plan(turn,route,request,ctx,seed)

    def _ticket(self,turn,route,request,ctx,seed,reference_only=False):
        # Internal only: no browser-supplied ticket or IDs. Parent must persist it
        # owner-scoped and bound to the actual consultation/revision.
        token=uuid4().hex
        ticket={'token':token,'turn':turn,'route':route,'request':deepcopy(request),'seed':deepcopy(ctx['resolved']),
                'questions':deepcopy(ctx['questions']),'reference_only':reference_only}
        # Only one live continuation per consultation in this preview instance.
        with self._ticket_lock:
            for k,v in list(self._tickets.items()):
                if v['turn'].consultation_id==turn.consultation_id:
                    self._tickets.pop(k)
            if len(self._tickets)>=128:
                self._tickets.pop(next(iter(self._tickets)))
            self._tickets[token]=deepcopy(ticket)
        return deepcopy(ticket)

    def _waiting_or_unavailable(self,turn,route,request,ctx,seed,*,reference_only=False):
        if ctx['questions']:
            return Outcome('waiting_for_user',route,request,json_context(ctx),questions=ctx['questions'],
                           ticket=self._ticket(turn,route,request,ctx,seed,reference_only),reason='REQUIRED_REFERENCE_UNRESOLVED')
        return Outcome('context_unavailable',route,request,json_context(ctx),reason='REQUIRED_REFERENCE_UNRESOLVED')

    def resume(self,ticket,*,consultation_id,answers):
        """Resume trusted server-owned continuation. No new Decision Model call for a normal answer.

        answers maps pending question IDs to field/value maps. Null means an explicit
        decline; the Profile service must validate and record the user's choice.
        A new objective must enter start() through the parent intent-change route.
        """
        with self._ticket_lock:
            return self._resume_locked(ticket,consultation_id=consultation_id,answers=answers)

    def _resume_locked(self,ticket,*,consultation_id,answers):
        try:
            ticket=self._tickets.get(ticket['token'])
            if ticket is None:
                raise ContractError('STALE_CONTINUATION')
            turn=ticket['turn']
            route=ticket['route']
            request=ticket['request']
            if turn.consultation_id!=consultation_id:
                raise ContractError('CONTINUATION_OWNER_MISMATCH')
            active={q['id']:set(q['fields']) for q in ticket['questions']}
            if not isinstance(answers,dict) or not answers:
                raise ContractError('EMPTY_ANSWERS')
            for qid,fields in answers.items():
                if qid not in active or not isinstance(fields,dict) or not fields or not set(fields)<=active[qid]:
                    raise ContractError('STALE_OR_WRONG_ANSWER_SCOPE')
                for field,value in fields.items():
                    if value is not None and field!='context_reference':
                        self.compiler.validate_value(field,value)
            if not self.can_work():
                return Outcome('unavailable',route,reason='BUDGET_EXCEEDED')
            result=self._resolve(turn,route,request,ticket['seed'],answers=answers,
                                 reference_only=ticket['reference_only'],prior_questions=ticket['questions'])
            if result.status not in {'context_unavailable','unavailable','profile_integration_required'}:
                self._tickets.pop(ticket['token'],None)
            return result
        except (KeyError,TypeError,AttributeError,ValueError):
            return Outcome('unavailable',reason='INVALID_CONTINUATION')

    def _plan(self,turn,route,request,ctx,seed):
        tasks=[]
        blocked=[]
        legacy=[]
        general=False
        bindings={}
        deferred=[]
        excluded={x['agent'] for x in route.excluded_agents}
        for s in route.selections:
            self.catalog[s.template_id]  # Preserve template lookup validation.
            scope=s.scope
            reqs=[r for r in request['required_information'] if scope in r['consumers']]
            missing=[r for r in reqs if (r['scope'],r['field']) not in ctx['resolved']]
            policy=next((m for m in request['memory']['scopes'] if m['scope']==scope),None)
            if policy and policy['policy']=='required' and ctx['memory'].get(scope,{}).get('reference_status')!='resolved':
                blocked.append(scope)
                continue
            # Only known savings/deposit recipes safely expose a search-only partial
            # draft before exact amount/time is available. Never execute incomplete Fund.
            partial_search=bool(missing) and s.template_id in {'saving_recommendation','deposit_allocation'} and all(r['stage']=='calculation' for r in missing)
            if missing and not partial_search:
                blocked.append(scope)
                continue
            facts={}
            for (rs,field),row in ctx['resolved'].items():
                # A shared profile fact cannot overwrite a consultation scalar.
                if rs==scope:
                    facts[field]={'value':row['value'],'source':'user_reported' if row['source'] in {'current_message','user_confirmation'} else row['source']}
            try:
                draft=self.compiler.compile(s,s.quote,facts)
                if draft.get('scenario_state'):
                    raise LegacyRouteRequired('EXISTING_SCENARIO_ROUTE_REQUIRED')
                local=deepcopy(draft.get('execution_plan',{}).get('tasks',[]))
                if partial_search:
                    local=[x for x in local if x.get('agent')=='product' and not x.get('depends_on')]
                    blocked.append(scope)
                if not local and not partial_search:
                    if s.template_id=='general':
                        general=True
                    else:
                        raise LegacyRouteRequired('NO_NATIVE_TASKS')
                # Scope task IDs and dependent candidate source IDs, without fabricating
                # run IDs or revisions. Existing native compiler owns search methods.
                prefix=s.template_id+'__'
                mapping={x['task_id']:prefix+x['task_id'] for x in local}
                local_bindings={}
                for task in local:
                    if task['agent'] in excluded:
                        raise ContractError('EXCLUDED_AGENT_IN_PLAN')
                    task['task_id']=mapping[task['task_id']]
                    task['depends_on']=[mapping[d] for d in task.get('depends_on',[])]
                    if task.get('candidate_source_task_id'):
                        task['candidate_source_task_id']=mapping[task['candidate_source_task_id']]
                    # Pass the original scoped user's language, not model-generated search queries.
                    quotes=[c['quote'] for c in s.constraints]
                    task['objective']+= '\n상담 요청 범위: '+s.quote+ ('\n사용자 명시 조건: '+' / '.join(quotes) if quotes else '')
                    local_bindings[task['task_id']]=build_binding(s,request,ctx,task)
                tasks.extend(local)
                bindings.update(local_bindings)
            except LegacyRouteRequired as e:
                legacy.append(str(e))
                deferred.append({'scope':scope,'reason':str(e)})
                blocked.append(scope)
            except Exception as e:
                return Outcome('legacy_adaptive_required',route,request,json_context(ctx),reason='PLAN_CONTRACT_FAILED:'+type(e).__name__)
        if legacy and not tasks:
            return Outcome('legacy_adaptive_required',route,request,json_context(ctx),reason=';'.join(dict.fromkeys(legacy)))
        try:
            if tasks:
                self.compiler.validate(tasks)
        except Exception as e:
            return Outcome('legacy_adaptive_required',route,request,json_context(ctx),reason='COMBINED_DAG_REJECTED:'+type(e).__name__)
        questions=ctx['questions']
        ticket=self._ticket(turn,route,request,ctx,seed) if questions else None
        status=('partial_plan' if tasks and (blocked or questions) else 'plan_ready' if tasks else
                'waiting_for_user' if questions else 'context_unavailable' if blocked else 'compose_ready' if general else 'context_unavailable')
        return Outcome(status,route,request,json_context(ctx),tasks=tasks,questions=questions,blocked_scopes=blocked,
                       reason='PREVIEW_ONLY_NATIVE_PUBLISH_REQUIRED',ticket=ticket,task_bindings=bindings,deferred_scopes=deferred)
