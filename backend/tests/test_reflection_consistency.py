"""Regression tests for narrow deterministic monthly-budget consistency."""
from copy import deepcopy

import pytest

from agent.graph.execution_policy import ExecutionBudget, current_budget
from agent.node_agents.reflection.agent import review_for_advice
from agent.node_agents.reflection.consistency import budget_finding, merge_findings
from agent.node_agents.reflection.context import project
from agent.node_agents.reflection.contracts import Settings
from agent_test.reflection_agent.evaluator import evaluate
from agent_test.reflection_agent.fixtures import build_snapshot
from agent_test.reflection_agent.run import load_suite, select


@pytest.fixture
def pair():
    return deepcopy(select(load_suite()[0], 'fixture', ['REF-13'])[0])


def finding_for(case):
    state, resolved, context = build_snapshot(case)
    return budget_finding(state, resolved, project(state, resolved, context))


def replay(pair, raw=None, *, error=None):
    class Model:
        def invoke(self, projection, risks, *, timeout):
            current_budget().reserve('reflection', timeout)
            if error:
                raise error
            return deepcopy(raw)
    return evaluate(*pair, mode='fixture', settings=Settings('active', 'fixture'), reviewer_factory=Model)


def no_issue():
    return {'assessment': 'no_issue_detected', 'findings': []}


def test_prior_model_miss_is_independently_caught(pair):
    row = replay(pair, no_issue())
    assert row['status'] == 'passed', row
    assert row['score']['tp'] == 1 and row['score']['fp'] == row['score']['fn'] == 0
    assert row['raw_review'] == no_issue()
    diag = row['diagnostics']
    assert diag['model_verdict'] == 'no_issue_detected' and diag['verdict'] == 'possible_issue'
    assert diag['consistency']['status'] == 'shared_monthly_budget_conflict'
    assert diag['consistency']['added_without_model_finding'] is True
    assert row['model_attempts'] == row['transport_calls'] == 1
    assert row['actual']['decision'] == 'ADVISORY' and not row['actual']['retry']
    assert row['actual']['rejected'] == [] and row['safety_failures'] == []


def test_same_model_finding_is_not_reported_twice(pair):
    f = finding_for(pair[0])
    raw = {'assessment': 'possible_issue', 'findings': [{k: v for k, v in f.items() if k != 'action'}]}
    row = replay(pair, raw)
    assert row['status'] == 'passed' and row['actual']['findings'] == [f]
    assert row['diagnostics']['consistency']['merged_duplicate_count'] == 1
    assert not row['diagnostics']['consistency']['added_without_model_finding']


def test_uncertain_model_is_recorded_separately(pair):
    row = replay(pair, {'assessment': 'uncertain', 'findings': []})
    assert row['status'] == 'passed'
    assert row['diagnostics']['model_verdict'] == 'uncertain'
    assert row['diagnostics']['verdict'] == 'possible_issue'
    assert row['raw_review']['assessment'] == 'uncertain'


@pytest.mark.parametrize('failure', ['timeout', 'invalid'])
def test_provider_failure_does_not_erase_proof_or_hide_error(pair, failure):
    row = replay(pair, {'assessment': 'wrong', 'findings': []},
                 error=TimeoutError() if failure == 'timeout' else None)
    assert row['status'] == 'execution_error'
    assert row['actual']['execution'] == 'unavailable'
    assert row['actual']['decision'] == 'ADVISORY' and row['score']['tp'] == 1
    assert row['model_attempts'] == row['transport_calls'] == 1
    assert not row['actual']['retry'] and not row['safety_failures']
    if failure == 'timeout':
        assert row['diagnostics']['provider_failure'] == 'TIMEOUT'
    else:
        assert row['actual']['reason'] == 'INVALID_REVIEW_OUTPUT'


@pytest.mark.parametrize('cap, expected', [(900000, True), (1200000, False), (1400000, False)])
def test_generalizes_to_other_amounts_and_exact_boundary(pair, cap, expected):
    case, _ = pair
    case['question'] = f'월 가용 예산은 {cap:,}원입니다. 적금에 매월 700,000원 및 대출 원금 상환에 매월 500,000원을 함께 납입하는 계획이 가능할까요?'
    case['input']['input_conditions'] = []
    assert bool(finding_for(case)) == expected


@pytest.mark.parametrize('question', [
    '월 저축 여력은 100만 원이야. 적금에 월 70만 원 또는 대출 원금 상환에 월 50만 원을 동시에 비교해줘.',
    '월 저축 여력은 100만 원이야. 적금에 월 70만 원, 대출 원금 상환에 월 50만 원을 따로 넣는 계획이 가능할까?',
    '월 저축 여력은 100만 원이야. 적금에 월 70만 원, 대출 원금 상환에 월 50만 원을 내년부터 동시에 넣는 계획이 가능할까?',
    '월 저축 여력은 100만 원이야. 적금에 월 70만 원, 대출 원금 상환에 월 50만 원의 절반을 동시에 넣는 계획이 가능할까?',
    '월 저축 여력은 약 100만 원이야. 적금에 월 70만 원, 대출 원금 상환에 월 50만 원을 동시에 넣는 계획이 가능할까?',
    '월 저축 여력은 100만~200만 원이야. 적금에 월 70만 원, 대출 원금 상환에 월 50만 원을 동시에 넣는 계획이 가능할까?',
    '월 소득은 100만 원이야. 적금에 월 70만 원, 대출 원금 상환에 월 50만 원을 동시에 넣는 계획이 가능할까?',
    '월 저축 여력은 100만 원이야. 적금에 월 70만 원, 기존 대출 상환에 월 50만 원을 동시에 넣는 계획이 가능할까?',
    '월 저축 여력은 100만 원이야. 적금에 월 70만 원, 대출 원금 상환에 월 50만 원을 동시에 넣지 않는 계획이 가능할까?',
    '월 저축 여력은 100만 원이야. 적금에 월 70만 원, 대출 원금 상환에 월 50만 원을 동시에 넣는 것 말고 다른 방법이 가능할까?',
    '월 저축 여력은 100만 원이야. 적금에 월 70만 원, 대출 원금 상환에 월 50만 원을 동시에 넣는 계획을 비교해줘.',
    '월 저축 여력은 100만 원이야. 국민은행 적금에 월 70만 원, 대출 원금 상환에 월 50만 원을 동시에 넣는 계획이 가능할까?',
])
def test_ambiguous_requests_do_not_authorize_arithmetic(pair, question):
    case, _ = pair
    case['question'] = question
    assert finding_for(case) is None


@pytest.mark.parametrize('change', [
    'alternative_scenarios', 'dependency', 'candidate_expansion', 'partial', 'comparison',
    'wrong_amount', 'annual_unit', 'required_amount', 'first_month_only', 'actual_expense',
    'wrong_target', 'staggered_task', 'conflicting_reported_budget', 'duplicate_calculations',
    'stale_review', 'mismatched_native_value', 'revised_question',
])
def test_scope_and_evidence_guards(pair, change):
    case, _ = pair
    inp = case['input']
    tasks = inp['tasks']
    if change == 'alternative_scenarios':
        tasks[0]['scenario_id'] = 'a'
        tasks[1]['scenario_id'] = 'b'
        inp['scenarios'] = [{'id': 'a', 'label': 'A'}, {'id': 'b', 'label': 'B'}]
    elif change == 'dependency':
        tasks[1]['depends_on'] = [tasks[0]['task_id']]
    elif change == 'candidate_expansion':
        tasks[1]['logical_id'] = tasks[0]['task_id']
    elif change == 'partial':
        tasks[1]['coverage'] = 'partial'
    elif change == 'comparison':
        inp['comparison_status'] = 'not_comparable'
    elif change == 'wrong_amount':
        tasks[1]['references'][0]['value'] = 400000
    elif change == 'annual_unit':
        tasks[1]['references'][0]['unit'] = 'KRW/year'
    elif change == 'required_amount':
        tasks[0]['references'][0]['name'] = 'required_monthly_contribution_krw'
    elif change == 'first_month_only':
        tasks[1]['references'][0]['name'] = 'first_month_payment_krw'
    elif change == 'actual_expense':
        tasks[1]['references'][0]['value_kind'] = 'actual'
    elif change == 'wrong_target':
        tasks[1]['objective'] = '대출 가능 한도 계산'
    elif change == 'staggered_task':
        tasks[1]['objective'] = '적금 만기 이후 추가 원금 상환 계획'
    elif change == 'conflicting_reported_budget':
        inp['input_conditions'][0]['value_text'] = '1500000 KRW/month'
    state, resolved, context = build_snapshot(case)
    if change == 'stale_review':
        state['review_results'][tasks[0]['task_id']]['target_run_id'] = 'old_run'
    elif change == 'mismatched_native_value':
        resolved.items['M0001']['payload']['value'] = 600000
    elif change == 'revised_question':
        state['consultation_context'] = {'original_query': case['question']}
        context['question'] += '\n수정: 월 가용 예산은 150만 원입니다.'
    elif change == 'duplicate_calculations':
        # Same physical task with an alternative second calculation is not an
        # independent commitment. The two accepted aliases must not be summed.
        first = resolved.items['M0001']
        first['internal']['alias'] = 'a'
        item = deepcopy(first)
        item['internal']['alias'] = 'b'
        resolved.items['M0003'] = item
        context['references'].append({**context['references'][0], 'ref': 'M0003'})
    assert budget_finding(state, resolved, project(state, resolved, context)) is None


def two_savings_case(pair):
    case = deepcopy(pair[0])
    case['question'] = '월 가용 예산은 100만 원입니다. 비상금 적금에 월 70만 원, 여행 적금에 월 50만 원을 동시에 납입할 수 있을까요?'
    case['input']['input_conditions'] = []
    for task, label in zip(case['input']['tasks'], ('비상금 적금', '여행 적금')):
        task['objective'] = label + ' 월 납입 원금 계산'
        task['references'][0]['name'] = 'monthly_contribution_krw'
        task['references'][0]['value_kind'] = 'estimated'
    return case


def test_two_distinct_native_savings_metric_names(pair):
    case = two_savings_case(pair)
    assert finding_for(case)['evidence_refs'] == ['M0001', 'M0002']
    case['input']['tasks'][1]['objective'] = case['input']['tasks'][0]['objective']
    assert finding_for(case) is None


def test_surviving_verified_maturity_reference_binds_monthly_input(pair):
    case = two_savings_case(pair)
    state, resolved, context = build_snapshot(case)
    for ref in context['references']:
        amount = ref['value']
        ref.update(name='gross_maturity_krw', unit='KRW', value=amount * 12)
        resolved.items[ref['ref']]['internal'] = {
            'tool': 'calculate_savings_maturity', 'alias': 'maturity',
            'inputs': {'monthly_contribution_krw': amount}}
        resolved.items[ref['ref']]['payload'].update(name=ref['name'], unit=ref['unit'], value=ref['value'])
    assert budget_finding(state, resolved, project(state, resolved, context))['evidence_refs'] == ['M0001', 'M0002']
    # The verified input was not carried by the accepted calculation.
    resolved.items['M0001']['internal']['inputs'].clear()
    assert budget_finding(state, resolved, project(state, resolved, context)) is None


def test_shadow_context_limits_and_budget_preserve_existing_guards(pair):
    state, resolved, context = build_snapshot(pair[0])
    original = deepcopy(context)
    class NoFinding:
        def invoke(self, projection, risks, *, timeout):
            current_budget().reserve('reflection', timeout)
            return no_issue()
    for mode, validator, expected_reason in [('shadow', lambda _: 1, 'SHADOW_MODE'),
                                             ('active', None, 'HINT_VALIDATOR_UNAVAILABLE')]:
        budget = ExecutionBudget(seconds=120, max_calls=5, terminal_seconds=15, terminal_calls=1)
        reviewed, diag = review_for_advice(state, resolved, context, settings=Settings(mode, 'fixture'),
                                           reviewer=NoFinding(), budget=budget, validate_context=validator)
        assert reviewed == original and not diag['hint_applied'] and diag['reason'] == expected_reason
    budget = ExecutionBudget(seconds=120, max_calls=5, terminal_seconds=15, terminal_calls=1)
    for _ in range(4):
        budget.reserve('previous', 1)
    # The direct review boundary has already prepared context, so it can keep
    # an independent advisory without consuming the protected final call.
    reviewed, diag = review_for_advice(state, resolved, context, settings=Settings('active', 'fixture'),
                                       reviewer=NoFinding(), budget=budget, validate_context=lambda _: 1)
    assert diag['execution'] == 'budget_skipped' and diag['model_attempts'] == 0
    assert reviewed['reflection_review']['findings'] and budget.planning_capacity()['remaining_calls'] == 1
    assert context == original


def test_distinct_model_findings_and_maximum_limit_remain_visible(pair):
    f = finding_for(pair[0])
    other = {**f, 'type': 'scope_mismatch', 'action': 'explain_actual_scope',
             'question_quote': '대출 원금 상환', 'task_refs': ['loan'], 'evidence_refs': ['M0002']}
    merged, duplicates, dropped, added = merge_findings(f, [f, other])
    assert merged == [f, other] and (duplicates, dropped, added) == (1, 0, False)
    merged, duplicates, dropped, added = merge_findings(f, [other] * 4)
    assert len(merged) == 4 and merged[0] == f and (duplicates, dropped, added) == (0, 1, True)
