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


def test_multi_goal_graph_keeps_candidate_and_calculation_owned():
    from tests.test_template_scoped_inputs import choose, run_graph
    from agent.consultation.goal_handoff import KEY, SCOPE

    question = QUESTION + ' 각 목표에 적합한 적금 상품도 추천해줘.'
    result, payloads = run_graph(question, choose(('multi_goal_planning', question)), strict_runtime=True)
    assert result['workflow_report']['status'] in ('completed', 'partial'), result['workflow_report']
    assert result['final_advice']['validation'] == 'passed'
    assert not result['pending_input']
    record = result['consultation_context'][KEY]
    assert len(record['goals']) == 2
    assert len(payloads) == 4, [p['task_id'] for p in payloads]
    by_goal = {}
    for payload in payloads:
        scope = payload['consultation_inputs'][SCOPE]
        goal = record['goals'][scope['goal_ref']]
        assert payload['consultation_inputs']['term_months']['value'] == goal['term_months']
        assert payload['consultation_inputs']['monthly_contribution_krw']['value'] == goal['monthly_contribution_krw']
        assert payload['source_quotes'] == scope['source_quotes']
        if scope['kind'] == 'fund':
            assert set(payload['upstream_results']) == {goal['search_task_id']}
            assert payload['candidate_scope']['source_task_id'] == goal['search_task_id']
            output = result['agent_results'][payload['task_id']]
            assert output['status'] == 'completed', output
            evidence = list(output['data']['calculation_evidence'].values())
            assert len(evidence) == 1
            e = evidence[0]
            assert e['tool'] == 'solve_savings_goal'
            assert e['inputs']['goal_ref'] == scope['goal_ref']
            assert e['inputs']['monthly_budget_krw'] == goal['monthly_contribution_krw']
            assert e['inputs']['separate_topup_principal_krw'] == goal['separate_topup_principal_krw']
            assert e['inputs']['term_months'] == goal['term_months']
            assert all(m['goal_ref'] == scope['goal_ref'] for m in output['data']['metrics'])
            by_goal[scope['goal_ref']] = output
    assert set(by_goal) == set(record['goals'])
    assert all(r['acceptance']['status'] == 'passed' for r in result['review_results'].values())


def test_multi_goal_projection_preserves_separate_topup_without_interest():
    from agent.node_agents.fund_agent.tools.goals import calculate_goal_amount, solve_savings_goal

    common = {'goal_ref': 'goal-a', 'target_amount_krw': 4000000, 'initial_goal_assets_krw': 500000,
              'separate_topup_principal_krw': 1000000}
    principal = calculate_goal_amount({**common, 'months': 12, 'monthly_contribution_krw': 200000})
    assert principal['projected_goal_amount_krw'] == 3900000
    product = solve_savings_goal({**common, 'term_months': 12, 'annual_rate_pct': 3,
        'interest_type': 'simple', 'contribution_timing': 'end', 'amount_basis': 'gross',
        'monthly_budget_krw': 200000, 'monthly_limit_krw': 200000})
    without_topup = solve_savings_goal({**common, 'separate_topup_principal_krw': 0,
        'term_months': 12, 'annual_rate_pct': 3, 'interest_type': 'simple',
        'contribution_timing': 'end', 'amount_basis': 'gross',
        'monthly_budget_krw': 200000, 'monthly_limit_krw': 200000})
    assert product['projected_goal_amount_krw'] - without_topup['projected_goal_amount_krw'] == 1000000
    assert product['gross_interest_krw'] == without_topup['gross_interest_krw']


def test_final_advice_rejects_cross_goal_reference_even_with_valid_evidence():
    from tests.test_template_scoped_inputs import choose, run_graph
    from agent.node_agents.final_advice_agent.tools.result_resolver import resolve_state
    from agent.consultation.goal_handoff import KEY

    question = QUESTION + ' 각 목표에 적합한 적금 상품도 추천해줘.'
    state, _ = run_graph(question, choose(('multi_goal_planning', question)), strict_runtime=True)
    good = resolve_state(state)
    goals = state['consultation_context'][KEY]['goals']
    goal_refs = set(goals)
    assert {item['payload']['goal_ref'] for item in good.items.values()
            if item['kind'] == 'G'} == goal_refs
    assert {item['context']['goal_label'] for item in good.items.values()
            if item['kind'] == 'G'} == {goal['label'] for goal in goals.values()}
    first, second = [item for item in good.items.values() if item['kind'] == 'G']
    tid = first['payload']['source_task_id']
    wrong_ref = second['payload']['goal_ref']
    bad = deepcopy(state)
    for m in bad['agent_results'][tid]['data']['metrics']:
        m['goal_ref'] = wrong_ref
    rejected = resolve_state(bad)
    assert not any(item['payload'].get('source_task_id') == tid
                   for item in rejected.items.values())
    assert any(item['payload'].get('source_task_id') == second['payload']['source_task_id']
               for item in rejected.items.values())


def test_empty_goal_search_preserves_other_goal_and_principal_fallback():
    from tests.test_template_scoped_inputs import choose, run_graph, catalogue_row, product_hit, AS_OF
    from agent.consultation.goal_handoff import KEY, SCOPE

    def retrieve(request):
        if catalogue_row(request)['options'][0]['term_months'] == 12:
            return {'outcome': 'no_match', 'hits': [], 'facts': [], 'warnings': []}
        return {'outcome': 'found', 'hits': [product_hit(catalogue_row(request), AS_OF)],
                'facts': [], 'warnings': []}

    question = QUESTION + ' 각 목표에 적합한 적금 상품도 추천해줘.'
    state, payloads = run_graph(question, choose(('multi_goal_planning', question)),
                                strict_runtime=True, retrieve_override=retrieve)
    record = state['consultation_context'][KEY]
    failed = next(g for g in record['goals'].values() if g['term_months'] == 12)
    good = next(g for g in record['goals'].values() if g['term_months'] == 24)
    assert state['final_advice']['validation'] == 'passed'
    fallback = state['agent_results'][failed['fallback_task_id']]
    assert fallback['status'] == 'completed'
    assert next(iter(fallback['data']['calculation_evidence'].values()))['tool'] == 'calculate_goal_amount'
    fund = [p for p in payloads if p['consultation_inputs'][SCOPE]['logical_task_id'] == good['fund_task_id']]
    assert len(fund) == 1
    assert state['agent_results'][fund[0]['task_id']]['status'] == 'completed'
    assert not any(m['name'] == 'gross_interest_krw' for m in fallback['data']['metrics'])


def test_multi_goal_with_policy_does_not_share_goal_money_or_candidates():
    from tests.test_template_scoped_inputs import choose, run_graph
    from agent.consultation.goal_handoff import SCOPE

    goal_quote = QUESTION + ' 각 목표에 적합한 적금 상품도 추천해줘.'
    policy_quote = '그리고 청년 취업 지원정책도 알려줘.'
    question = goal_quote + ' ' + policy_quote

    def policy(_request):
        return {'outcome': 'no_match', 'hits': [], 'facts': [], 'warnings': []}

    state, payloads = run_graph(question,
        choose(('multi_goal_planning', goal_quote), ('policy_eligibility', policy_quote)),
        strict_runtime=True, policy_override=policy)
    assert state['final_advice']['validation'] == 'passed'
    policy_payloads = [p for p in payloads if p['task_id'].startswith('policy_eligibility__')]
    assert policy_payloads
    for p in policy_payloads:
        assert SCOPE not in p.get('consultation_inputs', {})
        assert not {'monthly_budget_krw', 'monthly_contribution_krw', 'target_amount_krw', 'goals'} & set(p.get('consultation_inputs', {}))
        assert p['source_quotes'] == [policy_quote]
        assert '300만원' not in p['user_query']
    for p in payloads:
        scope = p.get('consultation_inputs', {}).get(SCOPE)
        if scope and scope['kind'] == 'fund':
            assert set(p.get('upstream_results', {})) == {scope['source_task_id']}
