"""Native runtime adapter. Native Plan/Finalize and parent Graph remain authoritative.

A semantic classification never authorizes a write, scenario, or executable task.
Fresh confirmed template selections compile to deterministic native plans.
Existing approval, protected historical state and recovery paths retain their native behavior.
"""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, replace
import os
import re

from agent.supervisor.engine.semantic_contracts import SUMMARY_ROUTE, ContractError, Route, Turn, Requirement
from agent.supervisor.engine.decision.selector import OpenAIDecision
from agent.supervisor.services.llm.model_settings import model_for, semantic_routing_enabled, decision_mode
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
from agent.supervisor.planning.scenarios.registry import (
    UNBOUND_ALTERNATIVES, binding_required, draft_only, is_strategy, scenario_recipe,
)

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
    locked: bool = False
    locked_diagnostics: dict | None = None
    scoped_context: dict | None = None
    # Independent templates own their inputs; see execution.template_scopes.
    scoped_inputs: bool = False
    # Carried inputs the follow-up changes without saying the new value.
    held_changes: frozenset = frozenset()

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
            'scenario_execution_policy': scenario_recipe(self.scenario_template).execution_policy if self.scenario_template else None,
            'allowed_agents': sorted(self.allowed_agents) if self.allowed_agents is not None else None,
            'memory_opt_out': bool(self.route.memory_opt_out),
            'requirements': ({k: deepcopy(self.request[k]) for k in
                 ('required_information', 'optional_information', 'conditional_information', 'memory')}
                 if self.request else {}),
            **({'resolved_context': deepcopy(self.resolved_guidance)} if self.resolved_guidance is not None else {}),
            'instruction': ('서버 검증과 사용자 원문이 우선. 확정 템플릿의 구조를 보존한다. '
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
                         opener=opener, apply_reasoning=apply_reasoning, budget=budget, mode=decision_mode(),
                         selection_model=model_for('selection'))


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


def _diagnostic_code(exc, code_type):
    """A fixed contract code from `code_type`, else only the exception type name."""
    code = str(exc) if isinstance(exc, code_type) else ''
    return code if re.fullmatch(r'[A-Z][A-Z0-9_]{2,63}(?::[A-Z][A-Z0-9_]{2,63})?', code) else type(exc).__name__


def choose(supervisor, source, question, rule_id, *, busy, continuing, fast, scenario_aware=False):
    """Return a semantic proposal, or None to retain the native controller."""
    from agent.supervisor.planning.tasks.info_catalog import INFO, verify_info
    ctx = source.get('consultation_context') or {}
    scoped = ctx.get('scoped_registry') or {}
    active = active_snapshot(source)
    followup=False
    strict = getattr(supervisor, "strict_runtime", False)
    # Keep existing verified contract/independent multi-goal paths authoritative.
    # A single goal may select a new comparison, but never reinterpret a reported contract.
    if not strict and (ctx.get('reported_contracts_v2') or scoped.get('reported_holding')
            or len(scoped.get('goals') or []) > 1 or rule_id in {'profile_update', 'context_correction'}):
        return None
    scoped_existing=bool(scoped.get('goals') or scoped.get('reported_holding'))
    scenario_candidate=scenario_aware and (is_strategy(rule_id) or rule_id in {'financial_goal','maintain_and_add','multi_goal_planning'} or scoped_existing)
    if scoped_existing and not scenario_aware and active is None:
        return None
    if (supervisor.semantic_selector is None or busy or continuing or fast is not None
            or (not strict and rule_id in LEGACY_PROTECTED and not scenario_candidate and (active is None or rule_id in {'profile_update','context_correction'})) or source.get('phase') != 'planning'
            or any(q.get('status') == 'pending' for q in source.get('pending_input') or [])):
        return None
    if supervisor.budget is not None and not supervisor.budget.can_work(min_seconds=4, min_calls=1):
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
        if strict:
            from agent.supervisor.engine.execution.historical_runtime import promote_recall
            route = promote_recall(route, question)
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
        if route.kind == SUMMARY_ROUTE:
            if route.selections or (route.reference and route.reference not in question):
                raise ContractError('INVALID_SUMMARY_REFERENCE')
            return Selected(route, None)
        if route.kind != 'template':
            # Out-of-scope and ambiguity remain the native guard/planner's responsibility.
            supervisor._note('SEMANTIC_DEFERRED', route_kind=route.kind)
            return Selected(route, None) if strict else None
        ids = [s.template_id for s in route.selections]
        if not 1 <= len(ids) <= 4 or len(ids) != len(set(ids)) or any(t not in catalog for t in ids):
            raise ContractError('INVALID_SELECTION')
        strategy=[t for t in ids if is_strategy(t)]
        scenario_tid=strategy[0] if scenario_aware and len(strategy)==1 else None
        options=resolve_options(route.selections, excluded_agents=route.excluded_agents,
                                reference=route.reference, allow=scenario_aware and not followup)
        # Do not create a Cartesian product of alternative families. An existing
        # protected contract, multi-goal or approval route is never reinterpreted.
        if strategy and scenario_tid is None:
            raise ContractError('SEMANTIC_SCENARIO_COMBINATION_UNSUPPORTED')
        if any(t in {'profile_update','context_correction','custom'} for t in ids):
            supervisor._note('SEMANTIC_PROTECTED_SELECTION')
            if strict and ids == ['profile_update']:
                if any(not s.quote or s.quote not in question for s in route.selections):
                    raise ContractError('UNSUPPORTED_USER_QUOTE')
                return Selected(route, None, template_id='profile_update')
            return None
        if not scenario_aware and any(t in LEGACY_PROTECTED for t in ids):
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
        from agent.supervisor.engine.execution.template_scopes import separate_quotes
        parted = separate_quotes(route.selections, question)
        if parted is not route.selections:
            route = replace(route, selections=parted)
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
        # The selector owns the chosen IDs. The server owns all subsequent work.
        chosen.locked = True
        chosen.guided_only = False
        supervisor._note('SEMANTIC_SELECTED', template_ids=ids, guided=False)
        supervisor._emit('semantic_selection', {'template_ids': ids, 'guided_only': chosen.guided_only,
            'required_fields': [
                {'scope': row['scope'], 'field': row['field']}
                for row in request['required_information']
            ],
            'required_count': len(request['required_information']),
            'optional_count': len(request['optional_information']),
            'memory_policy': request['memory']['policy']}, route='context_read')
        return chosen
    except Exception as exc:
        code = str(exc) if isinstance(exc, ContractError) else type(exc).__name__
        supervisor._note('SEMANTIC_SELECTION_FAILED', error_type=type(exc).__name__,
                         error_code=_diagnostic_code(exc, ContractError))
        # No keyword or free-plan downgrade after a failed model contract.
        # The parent graph owns the safe fallback.
        from agent.supervisor.engine.contracts import SupervisorContractError
        raise SupervisorContractError('DECISION_SELECTION_REJECTED:' + code[:120]) from None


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
        if field == 'goals':
            from agent.consultation.scope import validate_roadmap_goals
            return validate_roadmap_goals(value)
        answer = checked_answer(field, value)
        if field.startswith('scoped_'):
            from agent.supervisor.planning.scoped_execution import SUPPORTED, registered_fields, normalize
            for tid in SUPPORTED:
                req = dict(registered_fields(tid)).get(field)
                if req is not None:
                    normalize(req, answer)
                    return answer
            raise ValueError('SCOPED_FIELD_UNKNOWN')
        return answer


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
        # The validated response is the same scoped input to the locked compiler.
        selection.prepared_context = ctx
        selection.guided_only = False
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


def _bind_locked(supervisor, selection, decision, diagnostics):
    """Only the native Reason/Plan/Finalize publisher receives the decision."""
    from agent.supervisor.engine.contracts import validate_decision
    ids = list(selection.request['template_ids'])
    validate_decision(decision)
    selection.locked_diagnostics = diagnostics
    enforce_exclusions(selection, decision)
    if decision['kind'] == 'submit_plan':
        from agent.supervisor.planning.tasks.commands import waves
        actual = decision['execution_plan']['tasks']
        diagnostics['waves'] = waves(actual)
        diagnostics['published_task_ids'] = [t['task_id'] for t in actual]
    supervisor.last_template_id = selection.scenario_template or ids[0]
    supervisor._gate(supervisor.last_template_id, decision, None)
    supervisor.template_gate['continuity_template_ids'] = ids
    supervisor.template_gate['execution_mode'] = 'locked_adaptive'
    supervisor.template_gate['scenario_template_id'] = selection.scenario_template
    supervisor.template_gate['selected_branch_templates'] = [{'template_id': o.template_id, 'scenario_id': o.branch_id} for o in selection.scenario_options]
    if getattr(supervisor, 'strict_runtime', False):
        supervisor.template_gate['decision_attempts'] = getattr(supervisor.semantic_selector, 'attempts', None)
    supervisor._first_decision = decision
    supervisor._route('advanced', 'locked_template_' + decision['kind'])
    supervisor._emit('template_recipe_bound', {
        'template_ids': ids, 'decision': decision['kind'],
        'tasks': len((decision.get('execution_plan') or {}).get('tasks', [])),
        **diagnostics,
    }, route='plan' if decision['kind'] == 'submit_plan' else 'requirements')


def _ask_restatement(supervisor, work, selection, source, question, *, message, reason, path, marker='target_restatement'):
    """Ask for the whole request again; the marker lets the reply replace the old terms."""
    from agent.supervisor.engine.contracts import validate_questions
    pending = validate_questions([{'question': message, 'fields': ['intended_subject'], 'target': 'supervisor'}])
    selection.resolved_guidance = {**(selection.resolved_guidance or {}), 'pending_questions': pending}
    context = deepcopy(work['source'].get('consultation_context') or {})
    # Don't store a route that would just reach the same dead end repeatedly.
    context.pop('profile_preparation', None)
    context[marker] = {'consultation_id': source['consultation_id'], 'turn_id': source['turn_id']}
    work['source']['consultation_context'] = context
    work['prepared_context_verified'] = True
    decision = {'kind': 'ask_user', 'reason': reason,
                'intent': {'purpose': question, 'operation': 'new', 'supplied_values': {}}, 'pending_input': pending}
    _bind_locked(supervisor, selection, decision,
                 {'paths': [{'template_id': t, 'path': path} for t in selection.request['template_ids']], 'waves': []})
    return work


def enter(supervisor, source, question, selection):
    """One confirmed selection -> scoped context -> deterministic native plan."""
    from agent.supervisor.engine.nodes.context_load import load
    from agent.supervisor.services.profile_fields import READ_FIELDS, source_with_reads
    from agent.supervisor.engine.execution.prepared_runtime import prepare
    from agent.supervisor.engine.execution.locked_runtime import compile_selection
    from agent.supervisor.engine.contracts import SupervisorContractError
    from agent.supervisor.engine.state import create_working_state
    from agent.supervisor.planning.semantic.composer import request_needed
    from agent.graph.execution_policy import budget_scope

    if selection.route.kind == SUMMARY_ROUTE:
        from .strict_runtime import publish
        supervisor.summary_request = selection.route
        return publish(supervisor, source, {
            'kind': 'compose', 'reason': '이전 상담 기록 읽기',
            'intent': {'operation': 'explain', 'purpose': question},
        })

    selection.locked = True
    supervisor.locked_active = True
    if draft_only(selection.scenario_template):
        raise SupervisorContractError('LOCKED_SCENARIO_AMOUNT_BINDING_NOT_VERIFIED')
    if binding_required(selection.scenario_template):
        # Refuse before asking for up to six contract terms that nothing can use.
        from agent.supervisor.planning.tasks.registry import REGISTRY
        tid = selection.scenario_template
        work = create_working_state(deepcopy(source))
        work['source']['memory'] = supervisor._skip_memory(source)
        return _ask_restatement(
            supervisor, work, selection, source, question,
            message=(f"'{REGISTRY[tid].title}' 비교는 기존 계약의 실제 조건과 정산액을 확인할 방법이 없어 아직 계산해 드리지 못해요. "
                     f"{UNBOUND_ALTERNATIVES[tid]} 원하시는 내용을 한 문장으로 알려주세요."),
            reason='지원하지 않는 기존 계약 비교', path='binding_unavailable')
    from agent.supervisor.planning.tasks.coverage import MODES, mode_supported
    if any(c.template_id in MODES and c.template_id != 'existing_contract_projection' and not mode_supported(c.template_id, c.quote) for c in selection.route.selections):
        raise SupervisorContractError('LOCKED_COVERAGE_MODE_NOT_VERIFIED')
    from agent.supervisor.engine.execution.historical_runtime import required_specs, prepare_bindings
    historical = bool(required_specs(selection))
    needs_template_context = any(c.template_id in CONTEXTUAL_TEMPLATES for c in selection.route.selections)
    # The explicit long-term request belongs to Profile; do not resolve it from
    # a different same-session candidate merely because an active snapshot exists.
    if historical:
        needs_template_context = False
    prior_port = getattr(supervisor.ports, 'load_advice_snapshot', None) if needs_template_context else None
    prior_source = {**source, 'memory': deepcopy(source.get('memory') or {})} if needs_template_context else None
    apply_memory_opt_out(supervisor, selection, source)
    allow_reads = supervisor.max_tool_calls > 0 and (supervisor.budget is None or supervisor.budget.can_work(min_seconds=4, min_calls=1))
    fields, query = legacy_read_scope(selection, READ_FIELDS) if allow_reads else ((), '')
    # Prefer the single integrated Profile port. If it already has all required
    # facts or no work was requested, do not fall through to legacy Memory reads.
    integrated = callable(getattr(supervisor.ports, 'prepare_context', None))
    followup_changed = False
    if not historical and selection.active_context and selection.request:
        from agent.supervisor.context.continuity.session import apply_followup_changes
        from agent.supervisor.services.memory import latest_user_text
        before = source
        source, selection.held_changes = apply_followup_changes(
            selection.active_context, selection.request, (selection.route.continuity or {}).get('kind'),
            source, latest_user_text(source) or question, validator=_ValueValidator())
        followup_changed = source is not before
    work = prepare(supervisor, source, selection, fields, _ValueValidator()) if allow_reads and integrated else None
    if work is None and allow_reads and not integrated and not historical:
        work = unified_preflight(supervisor, source, selection, fields)
    if work is None:
        if historical or integrated or not request_needed(selection.request):
            work = create_working_state(deepcopy(source))
            work['source']['memory'] = supervisor._skip_memory(source)
        else:
            # Compatibility only for deployments that have not wired the new
            # port. Never call the legacy ports after the integrated call.
            with budget_scope(supervisor.budget):
                work = load(supervisor, source, fields, query)
    if followup_changed:
        work['prepared_context_verified'] = True
    if historical:
        try:
            history = prepare_bindings(selection)
        except (ValueError, TypeError, KeyError):
            history = {}
        if not history:
            # The question is server-owned, not an invented Profile requirement.
            # Ask for a complete restatement in a new/current explicit scope.
            message = ('과거 추천 대상을 하나로 확인하지 못했어요. 상품·정책의 정확한 이름과 '
                       '이번에 원하는 조회·비교·계산 조건을 함께 알려주세요.')
            if selection.route.memory_opt_out:
                message = '기억을 사용하지 않고 상담할게요. 대상 이름과 이번에 원하는 조건을 알려주세요.'
            return _ask_restatement(supervisor, work, selection, source, question, message=message,
                                    reason='과거 추천 대상의 명시적 확인 필요', path='history_held', marker='history_restatement')
    questions = (selection.resolved_guidance or {}).get('pending_questions') or []
    if selection.prepared_context is not None and questions:
        if selection.scope_collision:
            raise SupervisorContractError('LOCKED_SCOPED_QUESTIONS_UNSUPPORTED')
        decision = {'kind':'ask_user','reason':'통합 Profile의 필수 정보 확인',
                    'intent':{'purpose':question,'operation':'new','supplied_values':{}},
                    'pending_input':questions}
        _bind_locked(supervisor, selection, decision, {'paths': [{'template_id': t, 'path': 'held'} for t in selection.request['template_ids']], 'waves': []})
        return work
    completed_name = None
    if ids := list(dict.fromkeys(c.template_id for c in selection.route.selections if not c.scenario_branch)):
        from agent.supervisor.engine.execution.completed_statement import resume
        from agent.supervisor.engine.execution.locked_runtime import SCOPED_NATIVE, validated_rows
        if len(ids) == 1 and ids[0] in SCOPED_NATIVE and source.get('phase') == 'waiting_for_user':
            rows = validated_rows(selection, source_with_reads(work), _ValueValidator())
            completed = resume(work['source'], ids[0], rows)
            if completed is not None:
                # The gates below verify one statement: the question and its answers.
                work['source'] = completed
                work['prepared_context_verified'] = True
                question = completed['consultation_context']['original_query']
                completed_name = (rows.get(('template:' + ids[0], 'contract_name')) or {}).get('value')
    if selection.scenario_template == 'contract_switch':
        if integrated:
            supervisor.ports = replace(supervisor.ports, get_profile_fields=None)
        if completed_name:
            supervisor._contract_intake(work, statement=question, contract_name=completed_name)
        else:
            supervisor._contract_intake(work)
    if needs_template_context:
        selection.template_context = resolve_template_context(
            selection, prior_source, work, prior_port=prior_port,
            allow_reads=supervisor.max_tool_calls > 0 and (supervisor.budget is None or supervisor.budget.can_work(min_seconds=1, min_calls=0)))
    if (getattr(supervisor, 'strict_runtime', False) and not historical
            and len(selection.route.selections) == 1
            and selection.route.selections[0].template_id in {'product_based_calculation', 'product_eligibility'}):
        from agent.supervisor.context.continuity.session import context_for_choice
        choice = selection.route.selections[0]
        target_context = context_for_choice(choice, selection)
        if not any(t.get('kind', '').startswith('product_') for t in target_context['targets']):
            return _ask_restatement(
                supervisor, work, selection, source, question,
                message='상품의 정확한 이름과 이번에 확인할 금액·기간 또는 가입 조건을 함께 알려주세요.',
                reason='지정 상품의 확인 가능한 이름 필요', path='target_held')
    try:
        decision, diagnostics = compile_selection(selection, source_with_reads(work), question, _ValueValidator())
        _bind_locked(supervisor, selection, decision, diagnostics)
        if selection.scoped_context is not None:
            work['source']['consultation_context'] = deepcopy(selection.scoped_context)
            work['prepared_context_verified'] = True
        if selection.scoped_inputs and decision['kind'] == 'submit_plan':
            from agent.supervisor.engine.execution.template_scopes import bind_tasks
            bind_tasks(work['source']['consultation_context'], selection, diagnostics)
        if decision['kind']=='ask_user' and any(p.get('path')=='target_held' for p in diagnostics.get('paths',[])):
            context=work['source'].setdefault('consultation_context',{})
            context.pop('profile_preparation',None)
            context['target_restatement']={'consultation_id':source['consultation_id'],'turn_id':source['turn_id']}
            work['prepared_context_verified']=True
        elif decision['kind']=='ask_user' and (selection.prepared_context is None or selection.scoped_context is not None):
            from agent.supervisor.engine.execution.prepared_resume import update_resume_context
            context=deepcopy(work['source'].get('consultation_context') or {})
            selection.resolved_guidance={**(selection.resolved_guidance or {}), 'pending_questions':decision['pending_input']}
            if update_resume_context(context, selection, source):
                work['source']['consultation_context']=context
                work['prepared_context_verified']=True
    except SupervisorContractError as exc:
        supervisor._note('LOCKED_TEMPLATE_BLOCKED', template_ids=selection.request['template_ids'],
                         error_code=_diagnostic_code(exc, SupervisorContractError))
        raise
    except (ValueError, TypeError, KeyError) as exc:
        supervisor._note('LOCKED_TEMPLATE_BLOCKED', template_ids=selection.request['template_ids'], error_type=type(exc).__name__,
                         failure_category='execution_contract', stage='compile_or_bind')
        raise SupervisorContractError('LOCKED_TEMPLATE_VALIDATION_FAILED') from exc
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
    from agent.supervisor.planning.scoped_execution import STRATEGIES, SUPPORTED
    from agent.supervisor.engine.execution.scoped_runtime import KEY, reserved
    scoped = [c for c in selection.route.selections if not c.scenario_branch and c.template_id in SUPPORTED]
    if scoped and (selection.locked or decision.get('scenario_state')):
        entries = ((selection.scoped_context or {}).get(KEY) or {}).get('entries') or {}
        if not entries or {t['task_id'] for t in tasks if reserved(t)} != set(entries):
            raise SupervisorContractError('SCOPED_MANIFEST_REQUIRED')
    if selection.scenario_template in STRATEGIES and decision.get('scenario_state') and not selection.scoped_context:
        raise SupervisorContractError('SCOPED_MANIFEST_REQUIRED')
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
        verified_recipe = (selection.locked and selection.locked_diagnostics is not None and
                           all(p.get('path') in {'base', 'enhanced'} for p in selection.locked_diagnostics.get('paths', [])))
        if gaps and not verified_recipe and any(t.get('agent')=='fund' for t in tasks):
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
