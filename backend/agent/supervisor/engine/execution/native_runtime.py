"""Native runtime adapter. Native Plan/Finalize and parent Graph remain authoritative.

A semantic classification never authorizes a write, scenario, or executable task.
This module runs only in a fresh unbranched consultation. Existing approval,
continuation, comparison, and recovery routes retain their native behavior.
"""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, replace
import os

from agent.supervisor.engine.semantic_contracts import ContractError, Route, Turn, Requirement
from agent.supervisor.engine.decision.selector import OpenAIDecision
from agent.supervisor.services.llm.model_settings import model_for, semantic_routing_enabled
from agent.supervisor.context.continuity.session import (
    active_snapshot, decision_view, CONTEXTUAL_TEMPLATES, resolve_template_context,
)
from agent.supervisor.engine.execution.recipe_runtime import validate_recipe_plan
from agent.supervisor.engine.execution.scenario_options import Option, attach_options, option_view, resolve_options
from agent.supervisor.planning.scenarios.composition import composition_view
from agent.supervisor.context.continuity.relation import validate_relation, FOLLOWUPS
from agent.supervisor.planning.semantic.catalog import from_native
from agent.supervisor.planning.semantic.composer import compose, scope_fields
from agent.supervisor.context.profile.resolver import validate_response, public_questions
from agent.supervisor.planning.scenarios.registry import is_strategy, draft_only

# Only these existing recipes may be promoted from semantic classification.
# Other selections guide the native planner; no new scenario or approval path.
PERSONAL = frozenset({'saving_recommendation', 'deposit_allocation',
                      'policy_eligibility', 'policy_portfolio', 'loan_eligibility'})
LEGACY_PROTECTED = frozenset({'profile_update', 'context_correction',
    'maintain_and_add', 'contract_switch', 'deposit_switch', 'policy_switch',
    'loan_repayment', 'loan_refinance', 'debt_vs_savings', 'contract_maturity',
    'budget_reallocation', 'liquidity_crisis', 'multi_goal_planning', 'financial_goal'})


@dataclass
class Selected:
    route: Route
    request: dict | None
    template_id: str | None = None
    public_slots: dict | None = None
    guided_only: bool = True
    resolved_guidance: dict | None = None
    prepared_context: dict | None = None
    scope_collision: bool = False
    blueprints: list | None = None
    allowed_agents: frozenset | None = None
    scenario_template: str | None = None
    active_context: dict | None = None
    template_context: dict | None = None
    scenario_options: tuple[Option, ...] = ()

    def guidance(self):
        return {
            'route': self.route.kind,
            **({'continuity': deepcopy(self.route.continuity)} if self.route.continuity else {}),
            'templates': [{'id': s.template_id, 'quote': s.quote, 'purpose': s.purpose,
                           'constraints': list(s.constraints), 'reference': s.reference}
                          for s in self.route.selections],
            'excluded_agents': list(self.route.excluded_agents),
            'reference': self.route.reference,
            **({'template_context': deepcopy(self.template_context)} if self.template_context else {}),
            'execution_blueprints': deepcopy(self.blueprints or []),
            'scenario_template': self.scenario_template,
            'scenario_composition': composition_view(self.scenario_template),
            'scenario_options': option_view(self.scenario_options),
            'scenario_execution_policy': ('guidance_only' if draft_only(self.scenario_template) else 'native_validated') if self.scenario_template else None,
            'allowed_agents': sorted(self.allowed_agents) if self.allowed_agents is not None else None,
            'memory_opt_out': bool(self.route.memory_opt_out),
            'requirements': ({k: deepcopy(self.request[k]) for k in
                 ('required_information', 'optional_information', 'conditional_information', 'memory')}
                 if self.request else {}),
            **({'resolved_context': deepcopy(self.resolved_guidance)} if self.resolved_guidance is not None else {}),
            'instruction': ('서버 검증과 사용자 원문이 우선. 분류와 템플릿은 실행 명세 초안이다. '
                '각 업무의 금액·기간·목표를 구분하고 명시적 제외를 지킨다. '
                '정보가 없는 선택정보는 질문하거나 실행을 중단하지 않는다. '
                '기억은 이전 상담 문맥에만 사용하며 현재 추천 필터·리랭킹·금리·계약·자격으로 자동 반영하지 않는다. '
                '전문 Agent 검색어·내부 도구는 담당 Agent에 위임한다. '
                '기존 승인·시나리오·실행계획·재실행 계약을 지킨다. '
                'scenario_options가 있으면 등록 분기 ID와 필수 업무를 유지한다. 선정 공개 조회는 서버가 별도 결합하므로 직접 생성하거나 계산 선행 작업으로 사용하지 않는다. '
                'guidance_only 분기는 미검증 배분/부족액 전달 계약이므로 그대로 발행하지 않는다. '
                '이미 지원되는 실제 원문·인증 프로필 기반 계산만 독립적으로 수행하고 미지원 부분은 한계를 안내한다.')}


def make_selector(budget):
    """Use the existing request-wide budget, not a second execution budget."""
    from agent.graph.execution_policy import budget_scope, model_open, apply_reasoning, env_int
    model = model_for('decision')
    key = os.getenv('OPENAI_API_KEY', '').strip()
    if not model or not key:
        return None
    @contextmanager
    def opener(req, *, timeout):
        with budget_scope(budget):
            with model_open(req, timeout=timeout, role='decision') as response:
                yield response
    return OpenAIDecision(model=model, key=key,
                         timeout=env_int('SUPERVISOR_DECISION_TIMEOUT_SECONDS', 20, 1, 120),
                         opener=opener, apply_reasoning=apply_reasoning, budget=budget)


def configured_selector(supervisor, explicit, enabled, injected_planner):
    if enabled is False or (enabled is None and not semantic_routing_enabled()):
        return None
    if explicit is not None:
        return explicit
    # Only the live factory or explicit injection can opt into a real selector.
    # An ambient environment flag must not turn a fixture into a paid API call.
    if injected_planner and enabled is not True:
        return None
    return make_selector(supervisor.budget)


def _requirements(selection, template):
    from agent.supervisor.context.requirements import requirements
    return tuple(Requirement(r.field, r.label, r.kind, r.stage, r.required, r.source)
                 for r in requirements(template.id, selection.quote))


def choose(supervisor, source, question, rule_id, *, busy, continuing, fast, scenario_aware=False):
    """Return a semantic proposal, or None to retain the native controller."""
    from agent.supervisor.planning.tasks.info_catalog import INFO, verify_info
    ctx = source.get('consultation_context') or {}
    scoped = ctx.get('scoped_registry') or {}
    active = active_snapshot(source)
    followup=False
    # Keep existing verified contract/independent multi-goal paths authoritative.
    # A single goal may select a new comparison, but never reinterpret a reported contract.
    if scoped.get('reported_holding') or ctx.get('reported_contracts_v2') or len(scoped.get('goals') or [])>1:
        return None
    scoped_existing=bool(scoped.get('goals'))
    scenario_candidate=scenario_aware and (is_strategy(rule_id) or rule_id=='financial_goal' or (scoped_existing and rule_id not in LEGACY_PROTECTED))
    if scoped_existing and not scenario_candidate and active is None:
        return None
    if (supervisor.semantic_selector is None or busy or continuing or fast is not None
            or (rule_id in LEGACY_PROTECTED and not scenario_candidate and (active is None or rule_id in {'profile_update','context_correction'})) or source.get('phase') != 'planning'
            or any(q.get('status') == 'pending' for q in source.get('pending_input') or [])):
        return None
    if supervisor.budget is not None and not supervisor.budget.can_work(min_seconds=8, min_calls=2):
        return None
    try:
        catalog = from_native()
        recent = []
        for msg in (source.get('messages') or [])[-6:]:
            role = msg.get('type', msg.get('role')) if isinstance(msg, dict) else getattr(msg, 'type', None)
            content = msg.get('content') if isinstance(msg, dict) else getattr(msg, 'content', None)
            if role in {'human','user','ai','assistant'} and isinstance(content,str): recent.append({'role':role,'content':content})
        turn = Turn(source['consultation_id'], source['turn_id'], question, tuple(recent), active_context=decision_view(active) if active is not None else None)
        route = supervisor.semantic_selector(turn, catalog)
        if not isinstance(route, Route):
            raise ContractError('DECISION_CONTRACT')
        if active is not None:
            # A caller-injected model is held to the same relation contract.
            rel=validate_relation(route.continuity, question, turn.active_context,
                                  [s.template_id for s in route.selections], route.kind)
            # A same-session continuation is not a long-term Memory request.
            if rel['kind'] in FOLLOWUPS and (route.reference or any(c.reference for c in route.selections)):
                raise ContractError('CONTINUITY_REFERENCE_CONFLICT')
            followup=rel['kind'] in FOLLOWUPS
            supervisor.continuity_guidance={'relation':rel,
                **({'active':turn.active_context,'advice_ref':active['advice_ref']} if rel['kind']!='new' else {}),
                'instruction':'현재 질문이 우선. 이전 상태는 실행 승인 또는 확정값이 아님. 이전 시나리오는 인증된 advice snapshot을 확인. 신규 상담에는 이전 상담 조건을 승계하지 않음. 기존 질문/승인 및 실행 검증을 유지.'}
            # Branch mutation/reuse still requires the existing authenticated
            # prior-advice path. Do not publish a replacement branch directly.
            if rel['kind']=='select_scenario' or (active.get('scenarios') and rel['kind']!='new'):
                supervisor._note('CONTINUITY_SCENARIO_NATIVE');return None
            if rel['kind'] in FOLLOWUPS and getattr(supervisor.ports,'prepare_context',None) is None:
                supervisor._note('CONTINUITY_PROFILE_PORT_REQUIRED');return None
        elif route.continuity is not None:
            raise ContractError('CONTINUITY_WITHOUT_ACTIVE_CONTEXT')
        if route.kind != 'template':
            # Out-of-scope and ambiguity remain the native guard/planner's responsibility.
            supervisor._note('SEMANTIC_DEFERRED', route_kind=route.kind)
            return None
        ids = [s.template_id for s in route.selections]
        if not 1 <= len(ids) <= 4 or len(ids) != len(set(ids)) or any(t not in catalog for t in ids):
            raise ContractError('INVALID_SELECTION')
        strategy=[t for t in ids if is_strategy(t)]
        scenario_tid=strategy[0] if scenario_aware and len(strategy)==1 else None
        options=resolve_options(route.selections, excluded_agents=route.excluded_agents,
                                reference=route.reference, allow=scenario_aware and not followup)
        # Do not create a Cartesian product of alternative families. An existing
        # protected contract, multi-goal or approval route is never reinterpreted.
        if strategy and scenario_tid is None and (scenario_aware or any(draft_only(t) for t in strategy)):
            supervisor._note('SEMANTIC_SCENARIO_COMBINATION_DEFERRED');return None
        if any((t in LEGACY_PROTECTED and t!=scenario_tid) or t == 'custom' for t in ids):
            supervisor._note('SEMANTIC_PROTECTED_SELECTION');return None
        if rule_id in LEGACY_PROTECTED and not scenario_candidate and not followup:return None
        if scenario_candidate and scenario_tid is None and not followup:
            return None
        if is_strategy(rule_id) and scenario_tid!=rule_id and not followup and not (
                rule_id=='debt_vs_savings' and scenario_tid=='goal_debt_allocation'):
            return None
        if scoped_existing and scenario_tid!=rule_id and not followup and not (
                draft_only(scenario_tid) and len(scoped.get('goals') or [])<=1):
            return None
        # Validate grounded selections even for a caller-injected selector.
        if any(not s.quote or s.quote not in question or (s.reference and s.reference not in question)
               or any(not c.get('quote') or c['quote'] not in question for c in s.constraints)
               for s in route.selections):
            raise ContractError('UNSUPPORTED_USER_QUOTE')
        if any(not e.get('quote') or e['quote'] not in question for e in route.excluded_agents):
            raise ContractError('UNSUPPORTED_EXCLUSION')
        if any(x and x not in question for x in (route.reference, route.memory_opt_out)):
            raise ContractError('UNSUPPORTED_REFERENCE')
        request = compose(turn, route, catalog, requirement_resolver=_requirements)
        chosen = Selected(route, request, allowed_agents=frozenset(a for tid in ids for a in catalog[tid].agents), scenario_template=scenario_tid,
                          active_context=active if route.continuity and route.continuity['kind'] in FOLLOWUPS and not route.memory_opt_out else None,
                          scenario_options=options)
        if scenario_tid is not None:chosen.template_id=scenario_tid
        constrained = bool(route.reference or route.excluded_agents or any(s.reference or s.constraints for s in route.selections)
                           or (len(ids) == 1 and route.selections[0].quote.strip() != question.strip()))
        if len(ids) == 1 and ids[0] in INFO and not constrained:
            verified = verify_info(question, {'template_id': ids[0], **(route.selections[0].info or {})})
            if verified and verified[0] == ids[0]:
                chosen.template_id, chosen.public_slots = verified
                chosen.guided_only = False
        elif len(ids) == 1 and ids[0] in CONTEXTUAL_TEMPLATES:
            # Context-dependent recipes remain bounded planner guidance.
            chosen.template_id = ids[0]
        elif len(ids) == 1 and ids[0] in PERSONAL:
            chosen.template_id = ids[0]
            chosen.guided_only = constrained
        # Multi-template, non-exact calculation and unverified public slots are
        # guided, not published as a draft. The native validator owns execution.
        supervisor._note('SEMANTIC_SELECTED', template_ids=ids, guided=chosen.guided_only)
        supervisor._emit('semantic_selection', {'template_ids': ids, 'guided_only': chosen.guided_only,
            'required_count': len(request['required_information']),
            'optional_count': len(request['optional_information']),
            'memory_policy': request['memory']['policy']}, route='context_read')
        return chosen
    except Exception as exc:
        supervisor._note('SEMANTIC_SELECTION_FAILED', error_type=type(exc).__name__)
        return None


def legacy_read_scope(selection, read_fields):
    req = selection.request or {}
    allowed = set(read_fields)
    fields = tuple(dict.fromkeys(r['field'] for group in ('required_information', 'optional_information')
                  for r in req.get(group, []) if r.get('scope') == 'authenticated_profile' and r['field'] in allowed))
    query = req.get('user_query', '')[:300] if req.get('memory', {}).get('policy') != 'none' and req.get('memory', {}).get('allow_long_term') else ''
    return fields, query


def apply_memory_opt_out(supervisor, selection, source):
    if selection.route.memory_opt_out or (selection.request or {}).get('memory', {}).get('policy') == 'none':
        supervisor.ports = replace(supervisor.ports, retrieve_memory=None, load_memory_context=None, load_advice_snapshot=None)
        source['memory'] = supervisor._skip_memory(source)


class _ValueValidator:
    def validate_value(self, field, value):
        from agent.consultation.context import checked_answer
        from agent.supervisor.services.profile_fields import validate_profile
        if field.startswith(('basic_profile.', 'financial_profile.')):
            domain, name = field.split('.', 1)
            validate_profile(domain, {name: value})
            return deepcopy(value)
        return checked_answer(field, value)


def _seed_facts(request, source, compiler):
    """Reuse existing server facts only for an unambiguous single template."""
    if len(request['template_ids']) != 1:
        return {}
    result = {}
    facts = (source.get('consultation_context') or {}).get('facts') or {}
    for scope, field in scope_fields(request):
        if scope == 'authenticated_profile':
            domain, name = field.split('.', 1)
            value = (source.get(domain) or {}).get(name)
            origin = 'authenticated_profile'
        else:
            row = facts.get(field) or {}
            if row.get('source') not in {'user_reported', 'derived'}:
                continue
            value = row.get('value')
            origin = 'derived' if row.get('source') == 'derived' else 'current_message'
        if value is None:
            continue
        try:
            result[(scope, field)] = {'scope': scope, 'field': field,
                  'value': compiler.validate_value(field, value), 'source': origin,
                  'source_ref': source['turn_id']}
        except (ValueError, TypeError, KeyError):
            continue
    return result


def unified_preflight(supervisor, source, selection, fields):
    """Optional authenticated Profile v1 bridge. Return native working State or None.

    Missing port => old native read path. Only single-scope, fresh requests are
    admitted here. Existing API owns question resume and permanent changes.
    No raw memory record is forged from a reference or written to MainState.
    """
    port = getattr(supervisor.ports, 'resolve_context', None)
    request = selection.request
    if port is None or not request or len(request['template_ids']) != 1:
        return None
    if not (request['required_information'] or request['optional_information'] or request['memory']['scopes']):
        return None
    from agent.supervisor.engine.state import create_working_state
    from agent.supervisor.services.profile_fields import source_with_reads, READ_FIELDS
    from agent.supervisor.engine.contracts import validate_questions
    from agent.graph.execution_policy import measured, budget_scope
    validator = _ValueValidator()
    try:
        seed = _seed_facts(request, source, validator)
        with budget_scope(supervisor.budget), measured(supervisor.budget, 'context.resolve'):
            raw = port(deepcopy(request), answers=None)
        ctx = validate_response(request, raw, validator, seed=seed)
        if ctx['status'] not in {'ready', 'ready_with_gaps', 'needs_user_input'}:
            raise ContractError('NATIVE_CONTEXT_STATUS_UNSUPPORTED')
        if any(row['value'] is None for row in ctx['resolved'].values()):
            raise ContractError('NULL_RESOLVED_VALUE')
        # Native consultation facts cannot be overwritten or newly invented by
        # a Profile result. New extracted values must enter via the API parser.
        extra = [key for key in ctx['resolved'] if key[0] != 'authenticated_profile' and key not in seed]
        if extra:
            raise ContractError('NATIVE_FACT_PROVENANCE_REQUIRED')
        selected_fields = set(fields) & set(READ_FIELDS)
        profile, statuses = {}, {}
        for key, row in ctx['resolved'].items():
            scope, field = key
            if scope != 'authenticated_profile':
                continue
            if field not in selected_fields or row['source'] != 'authenticated_profile':
                raise ContractError('NATIVE_PROFILE_READ_REQUIRED')
            domain, name = field.split('.', 1)
            profile.setdefault(domain, {})[name] = deepcopy(row['value'])
            statuses[field] = 'available'
        # Mark requested optional fields as attempted without turning unavailable
        # values into DB facts. This prevents duplicate same-scope reads.
        native_missing = {'missing', 'invalid', 'ambiguous', 'conflict', 'failed', 'access_denied', 'unavailable'}
        for (scope, field), status in ctx['missing'].items():
            if scope == 'authenticated_profile' and field in selected_fields:
                statuses[field] = status if status in native_missing else 'unavailable'
        for mem in ctx['memory'].values():
            if any(item['memory_type'] not in {'consultation_summary', 'recommendation', 'user_decision', 'user_preference'} for item in mem['items']):
                raise ContractError('UNKNOWN_MEMORY_TYPE')
        # Native read-snapshot hydration uses explicit verified fields only.
        work = create_working_state(deepcopy(source))
        work['source']['memory'] = supervisor._skip_memory(source)
        if statuses:
            work['observations'].append({'name': 'profile_agent',
                'request': {'operation': 'inspect', 'instruction': '템플릿 기반 통합 사용자 문맥 조회',
                            'is_temporary': True, 'fields': list(statuses)},
                'result': {'status': 'completed', 'profile': deepcopy(profile), 'verified_read': True,
                           'verified_fields': deepcopy(profile), 'field_status': statuses, 'missing_info': []}})
        source_with_reads(work)  # Validate the exact native hydration contract before promotion.
        selection.resolved_guidance = {
            'status': ctx['status'],
            'missing_information': [{'scope': s, 'field': f, 'status': v} for (s, f), v in ctx['missing'].items()],
            'memory_context': list(ctx['memory'].values()),
        }
        # Reference answers and multiple scopes need a dedicated API contract.
        # Single-scope ordinary questions reuse the native pending_input owner.
        questions = public_questions(ctx['questions']) if ctx['questions'] else []
        if questions:
            qs = validate_questions(questions)
            # A question must not overwrite a previously available native fact.
            if any(any((q['scope'], f) in seed for f in q['fields']) for q in ctx['questions']):
                raise ContractError('ALREADY_ANSWERED_QUESTION')
            # Do not block independent search or calculations on Profile's own
            # proposal. Native planner receives the exact verified question drafts.
            selection.resolved_guidance['pending_questions'] = qs
        # Force guided mode whenever this bridge is used, so memory preference,
        # conditional gaps, and question drafts are visible to the native planner.
        selection.guided_only = True
        # A successfully resolved unified request owns memory for this turn.
        # Do not allow the legacy planner to repeat a long-term retrieval.
        supervisor.ports = replace(supervisor.ports, retrieve_memory=None, load_memory_context=None)
        supervisor._note('UNIFIED_CONTEXT_ACCEPTED', profile_fields=len(statuses), questions=len(questions))
        supervisor._emit('context_resolved', {'profile_fields': len(statuses),
            'question_count': len(questions), 'status': ctx['status']}, route='requirements')
        return work
    except Exception as exc:
        # Explicitly fail the new bridge. The old read-only path remains available
        # for a migration mismatch; it may not persist changes or use stale data.
        selection.resolved_guidance = None
        supervisor._note('UNIFIED_CONTEXT_REJECTED', error_type=type(exc).__name__)
        return None


def enter(supervisor, source, question, selection):
    """Use only native publication paths; preserve the old validators and budget."""
    from agent.supervisor.engine.nodes.template_gate import direct_decision
    from agent.supervisor.engine.nodes.context_load import load
    from agent.supervisor.planning.tasks.info_catalog import INFO
    from agent.supervisor.planning.tasks.flows import flow_for
    from agent.supervisor.services.profile_fields import READ_FIELDS, source_with_reads
    from agent.supervisor.engine.adaptive_decision import safe_new_turn
    from agent.graph.execution_policy import budget_scope
    tid = selection.template_id
    # Capture only the authenticated advice port, not a long-term Memory port.
    needs_template_context = any(c.template_id in CONTEXTUAL_TEMPLATES for c in selection.route.selections)
    prior_port = getattr(supervisor.ports, 'load_advice_snapshot', None) if needs_template_context else None
    prior_source = {**source, 'memory': deepcopy(source.get('memory') or {})} if needs_template_context else None
    apply_memory_opt_out(supervisor, selection, source)
    if tid in INFO and selection.public_slots is not None and not selection.guided_only:
        try:
            decision = direct_decision(tid, question, source, slots=selection.public_slots)
            if decision is not None:
                supervisor._gate(tid, decision, None)
                return supervisor._direct_public(tid, decision, source, False, INFO[tid].agents)
        except Exception:
            supervisor._note('SEMANTIC_INFO_PROMOTION_REJECTED')
        selection.guided_only = True
    allow_reads = supervisor.max_tool_calls > 0 and (supervisor.budget is None or supervisor.budget.can_work(min_seconds=4, min_calls=1))
    fields, query = legacy_read_scope(selection, READ_FIELDS) if allow_reads else ((), '')
    from agent.supervisor.engine.execution.prepared_runtime import prepare
    from agent.supervisor.engine.execution.recipe_runtime import build_blueprints, build_direct_decision
    work = prepare(supervisor, source, selection, fields, _ValueValidator()) if allow_reads else None
    if work is None and getattr(supervisor.ports, 'prepare_context', None) is None:
        work = unified_preflight(supervisor, source, selection, fields) if allow_reads else None
    if work is None:
        with budget_scope(supervisor.budget):
            work = load(supervisor, source, fields, query)
    # Profile owns user-information questions. Route them directly before a
    # planner or contract intake can regenerate questions or execute work.
    questions=(selection.resolved_guidance or {}).get('pending_questions') or []
    if selection.prepared_context is not None and questions and not selection.scope_collision:
        from agent.supervisor.engine.contracts import validate_decision
        decision={'kind':'ask_user','reason':'통합 Profile의 필수 정보 확인',
                  'intent':{'purpose':question,'operation':'new','supplied_values':{}},
                  'pending_input':questions}
        validate_decision(decision);enforce_exclusions(selection,decision)
        supervisor.last_template_id=tid or selection.request['template_ids'][0]
        supervisor._first_decision=decision
        supervisor._route('advanced','profile_context_questions')
        return work
    if selection.scenario_template in {'contract_switch','deposit_switch','policy_switch','loan_refinance','loan_repayment','debt_vs_savings','contract_maturity'}:
        supervisor._contract_intake(work)
    checked_source = source_with_reads(work)
    if needs_template_context:
        # Reuse a verified active advice reference only on explicit follow-up.
        # No new State keys, long-term lookup, profile writes, or LLM calls.
        selection.template_context = resolve_template_context(
            selection, prior_source, work, prior_port=prior_port,
            allow_reads=allow_reads and (supervisor.budget is None or supervisor.budget.can_work(min_seconds=4, min_calls=1)))
    try:
        selection.blueprints = build_blueprints(selection, checked_source)
    except Exception as exc:
        supervisor._note('SEMANTIC_BLUEPRINT_UNAVAILABLE', error_type=type(exc).__name__)
        selection.blueprints = []
    # The new compiler route is conservative about common-input scope. Preserve
    # the old resolve_context behavior when only that legacy port was supplied.
    if (selection.prepared_context is not None or getattr(supervisor.ports, 'resolve_context', None) is None):
        try:
            direct = build_direct_decision(selection, checked_source, question)
            if direct is not None:
                enforce_exclusions(selection, direct)
                supervisor.last_template_id = tid or 'product_policy_combination'
                supervisor._first_decision = direct
                supervisor._route('advanced','semantic_recipe_'+direct['kind'])
                supervisor._emit('template_recipe_bound',{'template_ids':selection.request['template_ids'],'decision':direct['kind'],'tasks':len((direct.get('execution_plan') or {}).get('tasks',[]))},route='plan')
                return work
        except Exception as exc:
            supervisor._note('SEMANTIC_RECIPE_REJECTED',error_type=type(exc).__name__)
    if selection.scenario_template:
        supervisor.last_template_id=tid
        # Reuse existing proven native gates for contract comparisons, never
        # publish a structural preview as a production plan.
        if not draft_only(tid):
            try:
                d=direct_decision(tid,question,checked_source)
                if d is not None:
                    enforce_exclusions(selection,d)
                    supervisor._gate(tid,d,None)
                    supervisor._first_decision=d
                    supervisor._route('advanced','semantic_native_scenario_'+d['kind'])
                    return work
            except Exception:
                supervisor._note('SCENARIO_NATIVE_PROMOTION_REJECTED')
        if not draft_only(tid):supervisor._preview(work,question,tid)
        supervisor._emit('scenario_recipe_selected',{'template_id':tid,'promotion':'guidance_only' if draft_only(tid) else 'native_validated'},route='requirements')
        supervisor._route('advanced','semantic_scenario_guided_reason')
        return work
    if tid in PERSONAL:
        supervisor.last_template_id = tid
        supervisor._emit('template_route', {'template_id': tid, 'runtime_mode': flow_for(tid).mode,
                         'resumed': False}, route='context_read')
        if not selection.guided_only and selection.prepared_context is None:
            guided_kind = (work['source'].get('consultation_context') or {}).get('guided_kind')
            simple = safe_new_turn(source) and ((tid == 'saving_recommendation' and guided_kind == 'savings') or
                                               (tid == 'deposit_allocation' and guided_kind == 'deposit'))
            try:
                why = []
                decision = direct_decision(tid, question, source_with_reads(work), simple_proven=simple, why=why)
                supervisor._gate(tid, decision, why[-1] if why else 'SEMANTIC_GUIDED')
                if decision is not None:
                    supervisor._first_decision = decision
                    supervisor._route('advanced', 'semantic_template_' + decision['kind'])
                    return work
            except Exception:
                supervisor._note('SEMANTIC_PROMOTION_REJECTED')
        supervisor._preview(work, question, tid)
    if tid in CONTEXTUAL_TEMPLATES:
        supervisor.last_template_id = tid
        supervisor._emit('template_route', {'template_id': tid, 'runtime_mode': flow_for(tid).mode,
                         'resumed': False}, route='context_read')
    supervisor._route('advanced', 'semantic_guided_reason')
    return work


def enforce_exclusions(selection, decision):
    """A semantic exclusion cannot be silently lost by the guided planner."""
    if selection is None or not isinstance(decision, dict):
        return decision
    from agent.supervisor.engine.contracts import SupervisorContractError
    if selection.prepared_context is not None:
        if decision.get('kind') == 'call_tool' and decision.get('tool_name') in {'profile_agent','retrieve_memory'}:
            raise SupervisorContractError('UNIFIED_PROFILE_ALREADY_PREPARED: 현재 문맥을 사용하고 중복 조회하지 마세요.')
        if decision.get('kind') == 'ask_user':
            allowed={f for q in (selection.resolved_guidance or {}).get('pending_questions',[]) for f in q['fields']}
            if any(f not in allowed for q in decision.get('pending_input',[]) for f in q.get('fields',[])):
                raise SupervisorContractError('UNIFIED_PROFILE_QUESTION_NOT_AUTHORIZED: 이미 확보했거나 부가·실패 상태인 정보는 질문하지 마세요.')
    if decision.get('kind') != 'submit_plan': return decision
    excluded = {e['agent'] for e in selection.route.excluded_agents}
    tasks = (decision.get('execution_plan') or {}).get('tasks') or []
    if draft_only(selection.scenario_template) and (decision.get('scenario_state') or decision.get('selected_scenario_id') or any(t.get('scenario_id') is not None for t in tasks)):
        raise SupervisorContractError('SCENARIO_AMOUNT_BINDING_NOT_VERIFIED: 신규 배분 비교는 실행 미지원. 검증된 단일 범위 계산/정보만 발행하고 나머지는 조건부 한계로 안내하세요.')
    if selection.prepared_context is not None:
        ctx=selection.prepared_context
        if ctx['questions']:
            raise SupervisorContractError('REQUIRED_CONTEXT_QUESTIONS_PENDING: 해결되지 않은 Profile 질문이 있습니다.')
        if any(m['policy']=='required' and ctx['memory'].get(m['scope'],{}).get('reference_status')!='resolved'
               for m in selection.request['memory']['scopes']):
            raise SupervisorContractError('HISTORICAL_REFERENCE_UNRESOLVED: 이전 대상을 확인하지 못한 상태로 비교하지 마세요.')
        if selection.scope_collision and not decision.get('scenario_state') and not decision.get('selected_scenario_id'):
            raise SupervisorContractError('SCOPED_INPUT_NOT_REPRESENTABLE: 서로 다른 상담 조건을 공통 입력에 합치지 마세요.')
        gaps=[r for r in selection.request['required_information'] if (r['scope'],r['field']) not in ctx['resolved']]
        if gaps and any(t.get('agent')=='fund' for t in tasks):
            raise SupervisorContractError('REQUIRED_CONTEXT_UNRESOLVED: 확인되지 않은 필수 계산 입력으로 계산 계획을 발행하지 마세요.')
    if selection.allowed_agents is not None and any(isinstance(t,dict) and t.get('agent') not in selection.allowed_agents for t in tasks):
        raise SupervisorContractError('TEMPLATE_AGENT_OUT_OF_SCOPE: 선택 템플릿에 없는 전문 업무를 임의로 추가하지 마세요.')
    if excluded and any(isinstance(t, dict) and t.get('agent') in excluded for t in tasks):
        raise SupervisorContractError('SEMANTIC_EXCLUDED_AGENT: 명시적으로 제외한 전문 업무를 계획에서 제거하세요.')
    try:
        attach_options(selection, decision)
        tasks = (decision.get('execution_plan') or {}).get('tasks') or []
        validate_recipe_plan(selection, tasks)
    except (ValueError, TypeError, KeyError) as exc:
        raise SupervisorContractError(f'FOLLOWUP_PLAN_INVALID: {exc}. 지정 대상 및 검증된 선행 결과를 확인하세요.') from exc
    return decision
