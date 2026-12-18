"""Simple information templates and agent-owned search planning.

Offline: stub classifier/planner, fake searcher and selector. Covers
- grounded semantic classification (the model can never add a target or condition),
- the Supervisor passing only purpose, explicit conditions and verified IDs,
- the specialist agent planning, executing and recovering by itself,
- the standalone console and the Supervisor path issuing the same searcher request.
"""
from copy import deepcopy

import pytest

from agent.contracts.search_spec import (
    SearchSpecError, delegate_spec, executed_for, merge_delegated,
)
from agent.graph.execution_policy import ExecutionBudget
from agent.node_agents.financial_product_agent.financial_product_agent_main import build_financial_product_agent
from agent.node_agents.search import console
from agent.node_agents.search.engine import FACT_LIMIT
from agent.supervisor.candidate_budget import validate_candidate_output
from agent.supervisor.node_planning.info_catalog import INFO, verify_info
from agent.supervisor.supervisor_main import Supervisor
from agent.supervisor.tools.ports import SupervisorPorts
from api.consultation_followup_final import prepare_turn
from api.consultation_sessions import ConsultationSessions
from agent.consultation.scope import update_context

KAKAO = '카카오뱅크 자유적금에 대해서 알려줘'


def classified(template_id, **slots):
    raw = {'template_id': template_id, 'targets': [], 'product_types': [], 'institution_name': '',
           'aspects': [], 'requested_limit': 0}
    raw.update(slots)
    return raw


KAKAO_CLASS = classified('product_lookup', targets=[{'domain': 'product', 'name': '자유적금', 'institution_name': '카카오뱅크'}])


# --- grounded classification -------------------------------------------------

def test_verify_info_accepts_only_what_the_user_wrote():
    tid, slots = verify_info(KAKAO, KAKAO_CLASS)
    assert tid == 'product_lookup'
    assert slots['info_targets']['value'] == [{'domain': 'product', 'name': '자유적금', 'institution_name': '카카오뱅크'}]
    # An invented or corrected name is not the user's target.
    assert verify_info(KAKAO, classified('product_lookup', targets=[{'domain': 'product', 'name': '26주적금', 'institution_name': ''}])) is None
    # A product kind the user did not name is not an explicit condition.
    assert verify_info('금리 높은 적금 알려줘', classified('product_search', product_types=['deposit'])) is None
    # A count is kept only when stated.
    _, stated = verify_info('금리 높은 적금 3개 알려줘', classified('product_search', product_types=['savings'], requested_limit=3))
    _, unstated = verify_info('금리 높은 적금 알려줘', classified('product_search', product_types=['savings'], requested_limit=3))
    assert stated['info_requested_limit']['value'] == 3 and 'info_requested_limit' not in unstated
    # Consultation / calculation / unknown labels never become an information plan.
    assert all(verify_info(KAKAO, classified(label)) is None for label in ('consultation', 'calculation', 'none'))


def _supervisor(question, classifier):
    with ConsultationSessions().checkout('info-template') as session:
        state, _ = prepare_turn(session, question)
    state = {**state, 'consultation_context': update_context(state, question)}

    def no_model(_):
        raise AssertionError('information template fell back to the planning model')

    sup = Supervisor(no_model, SupervisorPorts(), adaptive=True, budget=ExecutionBudget(seconds=60, max_calls=20),
                     info_classifier=classifier)
    return sup, state


INFO_CASES = [
    (KAKAO, KAKAO_CLASS, [('product', 'facts')]),
    ('이자 많이 주는 적금 3개 보여줘', classified('product_search', product_types=['savings'], requested_limit=3), [('product', 'recommendations')]),
    ('카카오뱅크 적금 종류 알려줘', classified('institution_products', product_types=['savings'], institution_name='카카오뱅크'), [('product', 'recommendations')]),
    ('청년도약계좌 알려줘', classified('policy_lookup', targets=[{'domain': 'policy', 'name': '청년도약계좌', 'institution_name': ''}]), [('policy', 'facts')]),
    ('청년 취업 지원 정책 알려줘', classified('policy_search'), [('policy', 'recommendations')]),
    ('카카오뱅크 자유적금과 토스뱅크 적금의 가입조건 비교해줘',
     classified('info_compare', aspects=['가입조건'], targets=[
         {'domain': 'product', 'name': '자유적금', 'institution_name': '카카오뱅크'},
         {'domain': 'product', 'name': '적금', 'institution_name': '토스뱅크'}]), [('product', 'facts')]),
]


@pytest.mark.parametrize(('question', 'raw', 'expected'), INFO_CASES, ids=[c[1]['template_id'] for c in INFO_CASES])
def test_information_template_plans_agent_and_order_only(question, raw, expected):
    sup, state = _supervisor(question, lambda q: deepcopy(raw))
    out = sup.run(state, use_graph=False)
    assert out.next_node == 'plan_validator'
    assert sup.template_gate == {'template_id': raw['template_id'], 'decision': 'direct', 'continuity_template_ids': [raw['template_id']]}
    tasks = out.update['execution_plan']['tasks']
    assert [(t['agent'], t['search_spec']['mode']) for t in tasks] == expected
    for task in tasks:
        spec = task['search_spec']
        # Non-interference: no search terms, strategy or searcher choice from the Supervisor.
        assert spec['planning'] == 'agent' and not {'semantic_query', 'retrieval'} & set(spec)
    if raw['template_id'] == 'info_compare':
        assert tasks[0]['search_spec']['fact_fields'] == ['eligible_member', 'join_method', 'special_condition', 'min_subscription_amount_krw']
        assert len(tasks[0]['search_spec']['targets']) == 2


def test_personal_consultation_keeps_its_route():
    calls = []
    sup, state = _supervisor('나한테 맞는 적금 추천해줘', lambda q: calls.append(q) or classified('consultation'))
    # The guided savings intake asks for its own fields without the planning model.
    result = sup.run(state, use_graph=False)
    assert result.next_node == 'ask_user'
    assert {f for item in result.update['pending_input'] for f in item['fields']} == {
        'monthly_contribution_krw', 'term_months',
    }
    assert calls and sup.last_template_id not in INFO


# --- agent-owned planning ------------------------------------------------------

def _fact(field, value, pid='kakao-free'):
    return {'fact_id': f'product_id:{pid}:{field}', 'entity_ref': {'kind': 'product_id', 'id': pid}, 'field': field,
            'status': 'verified', 'source_kind': 'catalog', 'value': value, 'evidence_ref': f'neo4j:Product:{pid}',
            'target_name': '자유적금', 'institution_name': '카카오뱅크'}


class Searcher:
    """Answers the first plan with no match so the recovery loop can be exercised.

    Real name matching is covered against catalogue naming in
    test_retrieval_contract_phase2; this fake only drives the agent's loop."""
    def __init__(self):
        self.requests = []

    def __call__(self, request):
        self.requests.append(deepcopy(request))
        targets = request['search_spec'].get('targets', [])
        if any(t.get('institution_name') == '카카오뱅크' and t.get('name') == '자유적금' for t in targets):
            fields = request['search_spec']['fact_fields']
            return {'outcome': 'found', 'hits': [], 'facts': [_fact(f, '확인') for f in fields], 'warnings': []}
        return {'outcome': 'no_match', 'hits': [], 'facts': [], 'warnings': []}


class Planner:
    """Interprets a user-named target; the second attempt (with feedback) separates names."""
    def __init__(self, split_first=True):
        self.calls = []
        self.split_first = split_first

    def __call__(self, domain, question, *, objective=None, request=None, feedback=None):
        self.calls.append({'question': question, 'request': deepcopy(request), 'feedback': deepcopy(feedback)})
        split = self.split_first or feedback is not None
        target = ({'kind': 'product_name', 'name': '자유적금', 'institution_name': '카카오뱅크'} if split
                  else {'kind': 'product_name', 'name': '카카오뱅크 자유적금'})
        spec = {'mode': 'facts', 'targets': [target], 'fact_fields': ['product_name', 'rate_options']}
        return {'search_specs': [spec], 'supplied_profile': {}, 'clarification': ''}


def _payload(spec, question=KAKAO):
    return {'task_id': 'product_info', 'run_id': 'r1', 'plan_revision': 1, 'scenario_id': None, 'objective': '카카오뱅크 자유적금의 공개 정보 조회.',
            'user_query': question, 'profile_view': {'basic_profile': {}, 'financial_profile': {}}, 'search_spec': spec,
            'candidate_limit': 0, 'fact_limit': deepcopy(FACT_LIMIT)}


DELEGATED = delegate_spec('product', {'mode': 'facts', 'targets': [{'kind': 'product_name', 'name': '카카오뱅크 자유적금'}]})


def _agent(searcher, planner):
    return build_financial_product_agent(searcher, selector=lambda c: {}, planner=planner)


def test_agent_plans_the_delegated_request_itself():
    searcher, planner = Searcher(), Planner()
    out = _agent(searcher, planner).invoke(_payload(DELEGATED))
    assert out['status'] == 'completed' and out['data']['search_meta']['outcome'] == 'found'
    assert out['data']['search_meta']['plan_source'] == 'agent_model'
    # The planner saw the Supervisor's conditions as constraints, not as a finished plan.
    assert planner.calls[0]['request'] == {'mode': 'facts', 'targets': [{'kind': 'product_name', 'name': '카카오뱅크 자유적금'}]}
    assert searcher.requests[0]['search_spec']['targets'][0]['institution_name'] == '카카오뱅크'
    task = {'task_id': 'product_info', 'run_id': 'r1', 'scenario_id': None, 'agent': 'product', 'depends_on': [],
            'search_spec': DELEGATED, 'candidate_limit': 0, 'fact_limit': deepcopy(FACT_LIMIT)}
    validate_candidate_output(task, out)  # the executed plan preserved every passed condition


def test_agent_recovers_once_from_its_own_failed_plan():
    searcher, planner = Searcher(), Planner(split_first=False)
    out = _agent(searcher, planner).invoke(_payload(DELEGATED))
    assert len(searcher.requests) == 2 and len(planner.calls) == 2
    assert 'FACTS_INCOMPLETE_OR_AMBIGUOUS' in planner.calls[1]['feedback']['warnings']
    assert out['data']['search_meta']['outcome'] == 'found'
    assert out['data']['search_meta']['plan_source'] == 'agent_recovery'
    assert 'SEARCH_SELF_RECOVERED' in out['warnings']


class FailingFirstPlanner(Planner):
    """첫 계획은 검증에 실패하고(규칙 기본 계획으로 감), 재계획은 이름 지정 사실 조회를 낸다."""
    def __call__(self, domain, question, *, objective=None, request=None, feedback=None):
        if feedback is None:
            self.calls.append({'question': question, 'request': deepcopy(request), 'feedback': None})
            raise ValueError('PLAN_CONTRACT_INVALID:SEARCH_SPEC_FACTS_ONLY')
        return super().__call__(domain, question, objective=objective, request=request, feedback=feedback)


def _unmoded(question=KAKAO):
    return {**_payload({'planning': 'agent'}, question), 'candidate_limit': 3}


def test_recovery_accepts_named_facts_after_rules_fallback_found_nothing():
    # P-023: 첫 계획 실패 → 규칙 기본 계획(추천)이 0건 → 재계획의 이름 지정 사실 조회가
    # 모드가 다르다는 이유로 버려졌다. 요청이 모드를 정하지 않았으면 받아서 비교한다.
    searcher, planner = Searcher(), FailingFirstPlanner()
    out = _agent(searcher, planner).invoke(_unmoded())
    assert len(searcher.requests) == 2
    assert searcher.requests[0]['search_spec']['mode'] == 'recommendations'
    assert out['data']['search_meta']['plan_source'] == 'agent_recovery'
    assert out['data']['search_meta']['executed_spec']['mode'] == 'facts'
    assert 'SEARCH_SELF_RECOVERED' in out['warnings'] and out['data']['facts']


def test_recovery_keeps_supervisor_mode():
    # Supervisor가 추천 모드를 정했으면 모드가 다른 재계획은 여전히 쓰지 않는다.
    searcher, planner = Searcher(), FailingFirstPlanner()
    request = delegate_spec('product', {'mode': 'recommendations', 'product_types': ['savings']})
    out = _agent(searcher, planner).invoke({**_payload(request), 'candidate_limit': 3})
    assert len(searcher.requests) == 1 and 'SEARCH_SELF_RECOVERED' not in out['warnings']


def test_without_a_planning_model_the_agent_uses_its_rules_plan():
    searcher = Searcher()
    out = _agent(searcher, None).invoke(_payload(DELEGATED))
    assert out['data']['search_meta']['plan_source'] == 'agent_rules'
    assert len(searcher.requests) == 1  # no model, no recovery loop
    assert searcher.requests[0]['search_spec']['fact_fields']  # default fields filled by the agent


def test_plan_must_preserve_passed_conditions():
    request = delegate_spec('product', {'mode': 'recommendations', 'product_types': ['savings'],
                                        'filters': [{'field': 'term_months', 'op': 'eq', 'value': 12}], 'requested_limit': 2})
    with pytest.raises(SearchSpecError, match='SEARCH_PLAN_MODE_MISMATCH'):
        merge_delegated('product', request, {'mode': 'facts', 'targets': [{'kind': 'product_name', 'name': 'x'}], 'fact_fields': ['rate_options']})
    merged = merge_delegated('product', request, {'mode': 'recommendations', 'product_types': ['savings'],
                                                  'sort': [{'field': 'max_rate', 'direction': 'desc'}]})
    assert merged['filters'] == request['filters'] and merged['requested_limit'] == 2
    with pytest.raises(SearchSpecError, match='SEARCH_PLAN_FILTER_DROPPED'):
        executed_for('product', request, {'mode': 'recommendations', 'product_types': ['savings'], 'requested_limit': 2})


def test_plan_cannot_undercut_supervisor_candidate_budget():
    # "금리 제일 높은 것" is an order, not a count: the dispatched budget stays.
    plan = {'mode': 'recommendations', 'product_types': ['savings'], 'requested_limit': 1}
    budgeted = delegate_spec('product', {'mode': 'recommendations', 'product_types': ['savings']})
    assert 'requested_limit' not in merge_delegated('product', budgeted, plan)
    # Without a Supervisor mode the plan sets the budget, so its count is kept.
    assert merge_delegated('product', {}, plan)['requested_limit'] == 1


# --- standalone == production ------------------------------------------------

def test_standalone_console_and_supervisor_issue_the_same_search():
    # Production: the Supervisor's information template builds the delegated task.
    sup, state = _supervisor(KAKAO, lambda q: deepcopy(KAKAO_CLASS))
    task, = sup.run(state, use_graph=False).update['execution_plan']['tasks']
    production = Searcher()
    _agent(production, Planner()).invoke(_payload(task['search_spec']))
    # Standalone: the console plans through the same agent module, then runs the plan.
    planner = Planner()
    plan = console.plan_question('product', KAKAO, console.EMPTY_PROFILE, planner)
    standalone = Searcher()
    lines = []
    for spec in plan['specs']:
        console.run_question('product', KAKAO, {k: v for k, v in spec.items() if k != 'planning'}, console.EMPTY_PROFILE,
                             standalone, lambda c: {}, write=lines.append, planner=planner, plan_source=plan['source'])
    assert production.requests[0]['search_spec'] == standalone.requests[0]['search_spec']

def test_partial_candidate_search_can_refine_its_query():
    from agent.node_agents.search.engine import _recoverable
    result = {'status': 'completed', 'data': {'mode': 'recommendations', 'search_meta': {'outcome': 'partial'}}}
    assert _recoverable(result)
    result['data']['search_meta']['outcome'] = 'found'
    assert not _recoverable(result)
