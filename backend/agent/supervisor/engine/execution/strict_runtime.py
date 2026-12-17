"""Production entry. No general-purpose planning model or model repair.

The original MainState publisher remains responsible for all authorization.
Unsupported protected paths are stopped rather than translated into new work.
"""
from copy import deepcopy
import re

from agent.supervisor.engine.contracts import SupervisorContractError, validate_decision
from agent.supervisor.engine.state import copy_main_source, create_working_state
from agent.supervisor.services.memory import latest_user_text
from agent.supervisor.services.profile_fields import FIELDS, validate_profile
from agent.supervisor.planning.tasks.router import select_rule
from agent.supervisor.planning.tasks.calculation_catalog import CALCULATIONS, parse_calculation
from agent.supervisor.planning.tasks.lookup_catalog import LOOKUPS, parse_lookup
from agent.supervisor.engine.adaptive_decision import fast_decision
from agent.supervisor.engine.nodes.template_gate import direct_decision
from agent.supervisor.engine.execution import native_runtime
from agent.supervisor.engine.execution.prepared_resume import restore_selection


def disabled_planner(_context):
    raise SupervisorContractError('STRICT_PLANNER_DISABLED')


def publish(supervisor, source, decision, template_id=None, *, work=None):
    validate_decision(decision)
    supervisor._first_decision = decision
    supervisor.locked_active = True
    if template_id:
        supervisor.last_template_id = template_id
        supervisor._gate(template_id, decision, None)
    supervisor._route('advanced', 'deterministic_' + decision['kind'])
    if work is None:
        source['memory'] = supervisor._skip_memory(source)
        work = create_working_state(source)
    return work


def clarify(supervisor, source, *, message='원하는 금융 목적과 대상 및 조건을 한 문장으로 다시 알려주세요.'):
    # An ambiguity question is not a profile read or an invented financial fact.
    d = {'kind': 'ask_user', 'reason': '확정되지 않은 요청 확인',
         'pending_input': [{'question': message, 'fields': ['intended_subject'], 'target': 'supervisor'}]}
    return publish(supervisor, source, d)


def existing_decision(source):
    """Re-use only the already issued DAG; never change objectives or scope."""
    from agent.supervisor.engine.nodes.plan import execution_retry_candidates, current_review_rejections
    from agent.supervisor.context.clarification import has_answered_waiting_turn
    plan = source.get('execution_plan') or {}
    tasks = plan.get('tasks') or []
    if not tasks:
        return None
    if any(q.get('status') == 'pending' for q in source.get('pending_input') or []):
        raise SupervisorContractError('STRICT_EXISTING_QUESTION_PENDING')
    if (source.get('consultation_context') or {}).get('historical_advice_ref'):
        if not source.get('scenario_state'):
            return {'kind': 'compose', 'reason': '검증된 이전 상담 설명',
                    'intent': {'purpose': '이전 검증 자료의 설명', 'operation': 'continue',
                               'target_advice_ref': source['consultation_context']['historical_advice_ref']}}
        raise SupervisorContractError('STRICT_HISTORICAL_SCENARIO_BINDING_REQUIRED')
    failed = execution_retry_candidates(source)
    rejected = current_review_rejections(source)
    answered = has_answered_waiting_turn(source)
    if not (failed or rejected or answered):
        if all(t.get('status') in {'completed', 'failed', 'skipped'} for t in tasks):
            return {'kind': 'compose', 'reason': '현재 검증 결과 종합'}
        raise SupervisorContractError('STRICT_EXISTING_PLAN_NOT_READY')
    # Native normalization inherits candidate scopes by task identity. Never
    # author a replacement scope, new task, or modified financial objective.
    keys = {'task_id', 'agent', 'objective', 'depends_on', 'scenario_id', 'search_spec', 'candidate_source_task_id'}
    draft = [{k: deepcopy(v) for k, v in t.items() if k in keys} for t in tasks]
    intent = deepcopy(source.get('intent') or {})
    if not intent:
        raise SupervisorContractError('STRICT_EXISTING_INTENT_REQUIRED')
    decision = {'kind': 'submit_plan', 'reason': '기존 검증 계획의 제한적 재실행',
                'intent': intent, 'execution_plan': {'tasks': draft}}
    if failed:
        decision['retry_task_ids'] = list(failed)
    return decision


def profile_change(supervisor, source, route, question):
    """Existing optimistic-lock proposal/approval port; never persist here."""
    from agent.supervisor.engine.nodes.tools import run as run_tool
    if (route.consultation_reality != 'actual' or route.memory_storage_opt_out
            or len(route.selections) != 1
            or not re.search(r'저장|등록|프로필\s*(?:변경|수정|갱신)', question)
            or re.search(r'저장하지|등록하지|저장\s*금지|저장\s*말|저장\s*안|만약|가정', question)):
        raise SupervisorContractError('STRICT_PROFILE_CHANGE_NOT_AUTHORIZED')
    # Semantic classification alone cannot authorize a durable change. The
    # existing Profile proposal port checks the original text and snapshot;
    # Finalize still requires explicit approval before a later API write.
    if supervisor.max_tool_calls <= 0:
        raise SupervisorContractError('STRICT_PROFILE_PORT_BUDGET')
    work = create_working_state(source)
    work['source']['memory'] = supervisor._skip_memory(source)
    work['decision'] = {'kind': 'call_tool', 'reason': '사용자가 요청한 프로필 변경안 준비',
                        'tool_name': 'profile_agent', 'tool_input': {'operation': 'prepare',
                            'instruction': question, 'is_temporary': False, 'change_requested': True}}
    update = run_tool(supervisor, work)
    work.update(update)
    result = work['observations'][-1]['result']
    if not result.get('changes'):
        raise SupervisorContractError('STRICT_PROFILE_CHANGE_PROPOSAL_UNAVAILABLE')
    questions = [{'question': '이 프로필 변경을 승인할까요?', 'fields': [f"{c['domain']}_profile.{c['field']}"],
                  'target': 'supervisor'} for c in result['changes']]
    d = {'kind': 'ask_user', 'reason': '프로필 변경 승인 필요', 'pending_input': questions,
         'intent': {'purpose': question, 'operation': 'new'}}
    work.pop('decision', None)
    return publish(supervisor, source, d, 'profile_update', work=work)


def initial(supervisor, main_state):
    source = copy_main_source(main_state)
    for domain in FIELDS:
        if domain in source:
            validate_profile(domain, source[domain])
    latest = latest_user_text(source) or ''
    ctx = source.get('consultation_context') or {}
    continuing = source.get('phase') == 'waiting_for_user'
    question = (ctx.get('original_query') or latest) if continuing else latest
    if not question.strip():
        raise SupervisorContractError('STRICT_EMPTY_QUERY')
    approval = (source.get('intent') or {}).get('profile_update_status') in {'waiting', 'pending'}
    if approval or any(source.get(k) for k in ('basic_profile_changes', 'financial_profile_changes')):
        raise SupervisorContractError('STRICT_PROFILE_APPROVAL_API_REQUIRED')
    if source.get('execution_plan'):
        d = existing_decision(source)
        if d is not None:
            return publish(supervisor, source, d)
    busy = bool(source.get('scenario_state') or source.get('agent_results') or source.get('review_results')
                or ctx.get('historical_advice_ref') or source.get('phase') == 'executing')
    if busy:
        raise SupervisorContractError('STRICT_PROTECTED_CONTEXT_UNSUPPORTED')
    if continuing:
        selected = restore_selection(supervisor, source, question, busy=False)
        if selected is not None:
            supervisor.semantic_selection = selected
            return native_runtime.enter(supervisor, source, question, selected)
    from agent.supervisor.context.continuity.historical import has_historical_reference
    tid = select_rule(question)
    historical = has_historical_reference(question)
    # Native exact grammar keeps independent calculations and named lookup at 0 calls.
    if not historical and ((tid in CALCULATIONS and parse_calculation(question)) or (tid in LOOKUPS and parse_lookup(question))):
        d = direct_decision(tid, question, source)
        if d is not None:
            return publish(supervisor, source, d, tid)
    _, fast = fast_decision(source, question)
    if fast is not None and not historical:
        # A bare "loan" is not permission to substitute the supported rent loan.
        if '대출' not in question or '전세' in question:
            return publish(supervisor, source, fast, 'general' if fast['kind'] == 'compose' else 'public_rate')
    if continuing:
        # A fresh semantic selection is allowed only after the server has
        # resolved our explicit ambiguity question. No old financial facts are
        # copied into a newly described purpose by this path.
        pending = source.get('pending_input') or []
        if not (pending and all(q.get('status') == 'resolved' for q in pending)
                and any(q.get('target') == 'supervisor' and q.get('scenario_id') is None
                        and q.get('fields') == ['intended_subject']
                        and q.get('answers', {}).get('intended_subject') == latest for q in pending)):
            raise SupervisorContractError('STRICT_RESUME_ROUTE_REQUIRED')
        source['phase'] = 'planning'
        question = latest
        tid = select_rule(question)
        ctx = deepcopy(ctx)
        ctx['original_query'] = latest
        ctx.pop('profile_preparation', None)
        marker = ctx.pop('history_restatement', None) or ctx.pop('target_restatement', None)
        if (isinstance(marker, dict) and marker.get('consultation_id') == source['consultation_id']
                and marker.get('turn_id') != source['turn_id']):
            # Explicit restatement is the new source of financial conditions;
            # nothing from an ambiguous prior lookup may survive by accident.
            from agent.consultation.context import extract_inputs
            ctx.pop('scoped_registry', None)
            ctx.pop('reported_contracts_v2', None)
            ctx.pop('active_consultation_v1', None)
            ctx['facts'] = extract_inputs(latest, source['turn_id'])
            ctx['guided_kind'] = None
        elif ctx.get('facts') or ctx.get('scoped_registry') or ctx.get('reported_contracts_v2'):
            raise SupervisorContractError('STRICT_NEW_SUBJECT_REQUIRES_NEW_CONSULTATION')
        source['consultation_context'] = ctx
    chosen = native_runtime.choose(supervisor, source, question, tid, busy=False,
                                   continuing=False, fast=None, scenario_aware=True)
    if chosen is None:
        raise SupervisorContractError('STRICT_DECISION_UNAVAILABLE')
    supervisor.semantic_selection = chosen
    if chosen.route.kind in {'clarify', 'resolve_reference'}:
        return clarify(supervisor, source)
    if (has_historical_reference(question) and not chosen.active_context and not chosen.route.memory_opt_out
            and chosen.route.kind == 'template' and not (chosen.route.reference or any(c.reference for c in chosen.route.selections))
            and any(c.template_id in {'product_lookup', 'policy_lookup', 'info_compare', 'product_based_calculation', 'product_eligibility', 'policy_benefit_projection'} for c in chosen.route.selections)):
        # Do not interpret an explicit old recommendation as a current name or
        # substitute a generic new result after the selector dropped the reference.
        return clarify(supervisor, source, message='이전 추천을 확인하려면 상품·정책의 이름이나 어떤 추천 기록인지 알려주세요.')
    if chosen.route.kind != 'template':
        raise SupervisorContractError('STRICT_REQUEST_UNSUPPORTED')
    if [s.template_id for s in chosen.route.selections] == ['profile_update']:
        return profile_change(supervisor, source, chosen.route, question)
    return native_runtime.enter(supervisor, source, question, chosen)
