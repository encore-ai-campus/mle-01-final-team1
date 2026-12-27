"""Multi-goal candidates: each goal's fixed tranche, recomputed and bound by goal identity."""
from copy import deepcopy
from datetime import date

import pytest

from agent.consultation.clarification import valid_fact
from agent.consultation.scope import (extract_registry, goal_allocation_inputs, isolated_candidate_quotes,
                                      project_inputs, verify_goal_allocation)
from agent.node_agents.fund_agent.runtime.agent import run_fund_agent
from agent.nodes.review_common import _check_provenance
from agent.supervisor.context.intake import extract
from agent.supervisor.planning.tasks.commands import Builder, value
from agent.supervisor.planning.tasks.recipes.goals import recipe_multi_goal_planning

QUESTION = ('월 150만 원까지 저축 가능하고 현재 모아둔 돈은 없어요. 6개월 뒤 여행자금 120만 원, '
            '3년 뒤 결혼자금 3,600만 원을 준비하고 싶어요. 적금은 가입일에 첫 납입을 할게요.')


def recipe_tasks(question):
    facts = extract(question, 'multi_goal_planning')
    b = Builder()
    recipe_multi_goal_planning(b, 'multi_goal_planning', question, facts, lambda k: value(facts, k),
                               None, None, None, None, None, {}, '')
    return {t['task_id']: t for t in b.tasks}


def metric(v, unit, ref):
    return {'value': v, 'unit': unit, 'as_of': '2026-11-30', 'evidence_ref': ref}


def product(pid, term, rate):
    ref, tref = f'neo4j:RateOption:{pid}#base_rate', f'neo4j:RateOption:{pid}#term_months'
    option = {'rate_option_id': pid + ':opt', 'disclosure_id': pid + ':202611', 'rate_type': '단리', 'rate_type_code': 'S',
              'saving_type': '정액적립식', 'saving_type_code': 'S', 'base_rate': metric(rate, '%/year', ref),
              'base_rate_basis': 'advertised_base_rate', 'term_months': metric(term, 'month', tref)}
    return {'candidate_id': 'product:' + pid, 'product_id': pid, 'name': '테스트 적금', 'product_type': 'savings', 'rank': 1,
            'summary_reason': '가상 후보', 'eligibility': {'status': 'needs_check', 'checks': [], 'unverified_conditions': ['가입 조건 확인']},
            'key_attributes': {'disclosure_month': '202611', 'disclosure_status': 'active', 'rate_options': [option]},
            'availability': 'active', 'evidence_refs': [ref, tref], 'selected_rate_option_id': pid + ':opt',
            'disclosure_id': pid + ':202611', 'linked_policy_ids': [], 'as_of': '2026-11-30'}


def setup(goal, term, rate, question=QUESTION, reg=None):
    tasks = recipe_tasks(question)
    reg = reg or extract_registry(question, 'turn-1')
    source = goal + '_search'
    candidate = product(goal, term, rate)
    search = {**tasks[source], 'status': 'completed', 'run_id': 'r_' + source}
    envelope = {'task_id': source, 'run_id': 'r_' + source, 'plan_revision': 1, 'scenario_id': None, 'status': 'completed',
                'summary': 'fixture', 'data': {'mode': 'recommendations', 'candidates': [candidate], 'facts': [],
                'search_meta': {'outcome': 'found', 'candidate_limit': 1, 'selected_count': 1, 'fact_count': 0}},
                'evidence_refs': candidate['evidence_refs'], 'warnings': [], 'needed_fields': []}
    task = {**tasks[goal + '_fund'], 'task_id': 'candidate__' + goal, 'run_id': 'r_c', 'status': 'running',
            'candidate_scope': {'template_task_id': goal + '_fund', 'source_task_id': source, 'source_run_id': 'r_' + source,
                                'plan_revision': 1, 'candidate_id': candidate['candidate_id'], 'rate_option_id': goal + ':opt'}}
    state = {'turn_id': 'turn-1', 'consultation_context': {'scoped_registry': reg, 'facts': {}},
             'execution_plan': {'revision': 1, 'tasks': [search, task]}, 'agent_results': {source: envelope}}
    inputs = project_inputs(state, task, {})
    request = {'task_id': task['task_id'], 'run_id': 'r_c', 'plan_revision': 1, 'scenario_id': None,
               'objective': task['objective'], 'user_query': question, 'candidate_scope': task['candidate_scope'],
               'profile_view': {'basic_profile': {}, 'financial_profile': {}}, 'upstream_results': {source: envelope},
               'consultation_inputs': inputs, 'source_quotes': isolated_candidate_quotes(inputs, [question])}
    return state, task, request


@pytest.mark.parametrize('goal,term,rate,monthly,interest', [
    # 200,000 x 3.6% x (6*7/2)/12 and 1,000,000 x 4% x (36*37/2)/12: opening-day payments.
    ('goal_1', 6, 3.6, 200000, 12600),
    ('goal_2', 36, 4.0, 1000000, 2220000),
])
def test_each_goal_candidate_uses_its_own_tranche_without_asking(goal, term, rate, monthly, interest):
    state, task, request = setup(goal, term, rate)
    inputs = request['consultation_inputs']
    assert inputs['monthly_contribution_krw']['value'] == monthly
    assert inputs['term_months']['value'] == term and inputs['term_months']['source'] == 'user_reported'
    assert request['source_quotes'] == ['가입일에 첫 납입']
    out = run_fund_agent(request, model=None, as_of=date(2026, 11, 30))
    assert out['status'] == 'completed'
    calc, = out['data']['calculations']
    assert calc['tool'] == 'calculate_savings_maturity' and calc['data']['gross_interest_krw'] == interest
    used = [p for p in calc['provenance'] if p.get('field') == 'monthly_contribution_krw']
    assert used and used[0]['derivation'] == 'goal_allocation_fixed_monthly'
    state['agent_results'][task['task_id']] = out
    assert _check_provenance(state, task, out) == []
    # A registry changed after the calculation no longer re-derives the same tranche.
    changed = deepcopy(state)
    goal_ref = inputs['monthly_contribution_krw']['entity_ref']
    changed['consultation_context']['scoped_registry']['facts'][goal_ref + ':target_amount_krw']['value'] *= 2
    assert _check_provenance(changed, task, out)


def test_goal_is_bound_by_identity_not_position():
    state, task, request = setup('goal_2', 36, 4.0)
    reg = state['consultation_context']['scoped_registry']
    reordered = deepcopy(reg)
    reordered['goals'].reverse()
    assert goal_allocation_inputs(reordered, task)['monthly_contribution_krw']['value'] == 1000000
    for old, new in (('결혼:', '여행:'), ('목표 36000000원', '목표 1200000원'), ('고정 월납입 1000000원', '고정 월납입 200000원'),
                     ('36개월', '6개월')):
        assert goal_allocation_inputs(reg, {**task, 'objective': task['objective'].replace(old, new)}) == {}
    for bad in ({**task, 'scenario_id': 'keep'}, {k: v for k, v in task.items() if k != 'candidate_scope'},
                {**task, 'objective': '여행과 결혼 후보 계산'}):
        assert goal_allocation_inputs(reg, bad) == {}


def test_order_dependent_allocation_mismatch_fails_closed():
    # Equal deadlines share the initial pool by order: a registry in another
    # order than the plan gives a different tranche, so nothing is bound.
    question = ('월 100만 원까지 저축 가능하고 초기자금은 300만 원이에요. 1년 뒤 여행자금 600만 원, '
                '1년 뒤 이사자금 600만 원을 모으고 싶어요.')
    tasks = recipe_tasks(question)
    reg = extract_registry(question, 'turn-1')
    task = {**tasks['goal_1_fund'], 'task_id': 'candidate__a', 'candidate_scope': {'template_task_id': 'goal_1_fund'}}
    assert goal_allocation_inputs(reg, task)['monthly_contribution_krw']['value'] == 250000
    reordered = deepcopy(reg)
    reordered['goals'].reverse()
    assert goal_allocation_inputs(reordered, task) == {}


def test_valid_fact_accepts_the_tranche_only_when_opted_in_and_rederived():
    _, _, request = setup('goal_1', 6, 3.6)
    inputs = request['consultation_inputs']
    fact = inputs['monthly_contribution_krw']
    assert verify_goal_allocation(fact)
    assert valid_fact('monthly_contribution_krw', fact, inputs, goal_allocation=True)
    # Review, final advice and continuity use the default: not a user statement.
    assert not valid_fact('monthly_contribution_krw', fact, inputs)
    assert not valid_fact('monthly_budget_krw', fact, inputs, goal_allocation=True)
    for mutate in (lambda f: f.update(value=f['value'] + 1),
                   lambda f: f['derived_inputs']['roadmap:monthly_budget_krw'].update(value=150000),
                   lambda f: f['derived_inputs']['roadmap:initial_assets_krw'].update(source='derived'),
                   lambda f: f.update(entity_ref='goal_unknown'),
                   lambda f: f['derived_from'].reverse()):
        bad = deepcopy(fact)
        mutate(bad)
        assert not valid_fact('monthly_contribution_krw', bad, inputs, goal_allocation=True)


def test_other_isolated_candidates_get_no_quotes():
    assert isolated_candidate_quotes({}, [QUESTION]) == []
    user = {'monthly_contribution_krw': {'value': 1, 'source': 'user_reported'}}
    assert isolated_candidate_quotes(user, [QUESTION]) == []
