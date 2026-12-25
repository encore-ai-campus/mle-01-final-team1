"""Regression tests for verified goal inputs and their specialist ownership."""
from copy import deepcopy

from agent.consultation.scope import extract_registry, roadmap_seed_values
from agent.supervisor.engine.execution.native_runtime import _ValueValidator
from agent.supervisor.engine.execution.prepared_runtime import seed_facts

GOALS = '1년 뒤 여행 300만원, 2년 뒤 독립자금 2000만원을 모으고 싶어.'
QUESTION = GOALS + ' 월 저축 예산은 100만원이고 초기 자금은 0원이야.'
SCOPE = 'template:multi_goal_planning'


def test_partial_roadmap_preserves_only_verified_fields():
    partial = extract_registry(GOALS, 'turn-1')
    result = roadmap_seed_values(partial, GOALS, 'turn-1')
    assert set(result) == {'goals'}
    assert [(g['amount_krw'], g['term_months']) for g in result['goals']] == [(3000000, 12), (20000000, 24)]
    complete = roadmap_seed_values(extract_registry(QUESTION, 'turn-1'), QUESTION, 'turn-1')
    assert complete['monthly_budget_krw'] == 1000000
    assert complete['initial_savings_krw'] == 0
    wrong = deepcopy(partial)
    wrong['facts'][partial['goals'][0]['amount_ref']]['value'] = 1
    assert not roadmap_seed_values(wrong, GOALS, 'turn-1')


def test_seed_only_goal_owner_even_with_another_template():
    request = {
        'template_ids': ['multi_goal_planning', 'policy_eligibility'],
        'user_query': QUESTION,
        'required_information': [
            {'scope': SCOPE, 'field': f, 'consumers': [SCOPE]}
            for f in ('goals', 'monthly_budget_krw', 'initial_savings_krw')
        ] + [{'scope': 'template:policy_eligibility', 'field': 'monthly_budget_krw',
              'consumers': ['template:policy_eligibility']}],
        'optional_information': [],
    }
    state = {'phase': 'planning', 'turn_id': 'turn-1', 'consultation_context': {
        'scoped_registry': extract_registry(QUESTION, 'turn-1'),
    }}
    seeds, _ = seed_facts(request, state, _ValueValidator())
    assert set(seeds) == {(SCOPE, f) for f in ('goals', 'monthly_budget_krw', 'initial_savings_krw')}


def test_resume_keeps_original_goal_proof_and_accepts_new_budget():
    request = {'template_ids': ['multi_goal_planning'], 'user_query': GOALS,
               'required_information': [{'scope': SCOPE, 'field': f, 'consumers': [SCOPE]}
                                        for f in ('goals', 'monthly_budget_krw', 'initial_savings_krw')],
               'optional_information': []}
    state = {'phase': 'waiting_for_user', 'turn_id': 'turn-2', 'consultation_context': {
        'scoped_registry': extract_registry(GOALS, 'turn-1'), 'scoped_original_turn_id': 'turn-1',
        'profile_preparation': {'original_query': GOALS}},
        'pending_input': [{'id': 'q-budget', 'status': 'resolved', 'target': 'supervisor',
                           'scenario_id': None, 'answers': {'monthly_budget_krw': 900000}}]}
    seeds, answers = seed_facts(request, state, _ValueValidator())
    assert seeds[SCOPE, 'goals']['source_ref'] == 'turn-1'
    assert seeds[SCOPE, 'monthly_budget_krw']['value'] == 900000
    assert (SCOPE, 'initial_savings_krw') not in seeds
    assert answers[0]['question_id'] == 'q-budget'
