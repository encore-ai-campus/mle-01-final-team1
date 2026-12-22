"""Reflection v2: bounded admission, metadata retention, and failure diagnostics."""
from copy import deepcopy
from urllib.error import URLError

import pytest

from agent.node_agents.reflection.context import compound_question, detect_risks, project, explicit_scope_signals
from agent.node_agents.reflection.node import _may_need_preparation
from agent.node_agents.reflection.reviewer import ReviewProviderError
from test_adaptive_reflection import FakeReviewer, execute, fixture, single
from test_reflection_graph_stage import prepare_fixture


@pytest.mark.parametrize('question', [
    '청년 월세 지원과 보증금 대출 자격이 궁금해.',
    '청년 월세 지원, 보증금 대출 자격이 궁금해.',
    '청년 월세 지원이랑 보증금 대출 자격이 궁금해.',
    '청년 정책하고 적금 추천을 알려줘.',
    '월세 지원; 보증금 대출 자격을 알려줘.',
])
def test_coordination_at_both_admission_boundaries(question):
    data = prepare_fixture(single(question))
    assert compound_question(question)
    assert _may_need_preparation(data[0], question_reader=lambda _: question)
    assert 'POSSIBLE_OBJECTIVE_GAP' in detect_risks(project(*data))


@pytest.mark.parametrize('question', [
    '월 50만원, 1년 적금 추천해줘.',
    '1,000,000원을 저축하면 원금이 얼마야?',
    '예상 결과 알려줘.',
    '예금 유지와 전환 중 어느 쪽이 나을까?',
    '적금 가입 효과 알려줘.',
])
def test_numeric_conditions_or_explicit_alternatives_are_not_new_compound_requests(question):
    data = prepare_fixture(single(question))
    assert not compound_question(question)
    assert not _may_need_preparation(data[0], question_reader=lambda _: question)
    assert not detect_risks(project(*data))


def test_explicit_target_scope_shared_by_two_gates():
    q = '“가상 적금 A”의 금리를 알려줘.'
    data = prepare_fixture(single(q))
    task = data[0]['execution_plan']['tasks'][0]
    task['agent'] = 'product'
    task['search_spec'] = {'targets': [{'kind': 'product', 'name': '가상 적금 B'}]}
    assert not compound_question(q)
    assert _may_need_preparation(data[0], question_reader=lambda _: q)
    assert 'EXPLICIT_TARGET_SCOPE' in detect_risks(project(*data))
    task['search_spec']['targets'][0]['name'] = '가상 적금 A'
    assert not _may_need_preparation(data[0], question_reader=lambda _: q)
    assert not detect_risks(project(*data))


def test_explicit_horizon_needs_current_accepted_evidence():
    q = '3년 뒤 내 예상 자산을 알려줘.'
    data = prepare_fixture(single(q)); state = data[0]
    task = state['execution_plan']['tasks'][0]; tid = task['task_id']; rid = task['run_id']
    ev = f'calc:{tid}:{rid}:projection'
    state['agent_results'][tid] = {'task_id': tid, 'run_id': rid, 'plan_revision': 1,
        'scenario_id': None, 'status': 'completed', 'evidence_refs': [ev], 'data': {
        'calculations': [{'tool': 'project_future_assets', 'status': 'completed', 'evidence_ref': ev,
                          'data': {'horizon_months': 12}}],
        'calculation_evidence': {ev: {'tool': 'project_future_assets', 'inputs': {'horizon_months': 12}}}}}
    assert explicit_scope_signals(state, q) == ['EXPLICIT_HORIZON_SCOPE']
    assert _may_need_preparation(state, question_reader=lambda _: q)
    assert 'EXPLICIT_HORIZON_SCOPE' in detect_risks(project(*data))
    assert explicit_scope_signals(state, '1년 뒤 내 예상 자산을 알려줘.') == []
    assert explicit_scope_signals(state, '3년 뒤 또는 1년 뒤 내 예상 자산을 알려줘.') == []
    state['review_results'][tid]['target_run_id'] = 'stale'
    assert explicit_scope_signals(state, q) == []


def test_rate_and_hidden_fact_value_are_preserved_without_raw_text():
    state, resolved, ctx = single('금리 및 조건을 알려줘.')
    source = {'source_task_id': 'loan', 'scenario_id': None}
    resolved.items = {
        'F0001': {'kind': 'F', 'payload': source},
        'F0002': {'kind': 'F', 'payload': source, 'internal': {'value': ['private long raw text']}},
    }
    ctx['references'] = [{'ref': 'F0001', 'kind': 'F', 'field': 'rate_options',
        'target_name': '가상 적금', 'institution_name': '가상 은행', 'disclosure_month': '202611',
        'rates': {'base_rate': 3.2, 'max_rate': 4.1, 'other': 999, 'min_rate': True},
        'rate_bases': {'base_rate': 'advertised_base_rate', 'max_rate': 'advertised_max_rate'},
        'term_months': 12}, {'ref': 'F0002', 'kind': 'F', 'field': 'special_condition', 'value': None}]
    before = deepcopy(ctx)
    refs = project(state, resolved, ctx)['references']
    assert refs[0]['rates'] == {'base_rate': 3.2, 'max_rate': 4.1}
    assert refs[0]['rate_bases'] == {'base_rate': 'advertised_base_rate', 'max_rate': 'advertised_max_rate'}
    assert refs[0]['institution_name'] == '가상 은행' and refs[0]['disclosure_month'] == '202611'
    assert refs[0]['has_value'] and refs[1]['has_value']
    assert 'private long raw text' not in str(refs) and ctx == before


@pytest.mark.parametrize('error,code', [
    (TimeoutError('private detail'), 'TIMEOUT'),
    (URLError(TimeoutError('private detail')), 'TIMEOUT'),
    (ReviewProviderError('INCOMPLETE_PROVIDER_RESPONSE'), 'INCOMPLETE_PROVIDER_RESPONSE'),
    (ReviewProviderError('untrusted exception detail'), 'PROVIDER_ERROR'),
])
def test_sanitized_provider_failure_does_not_change_advice_or_budget(error, code):
    data = fixture()
    class Fail(FakeReviewer):
        def invoke(self, *args, **kwargs):
            raise error
    context, diag = execute(data, Fail())
    assert context is data[2]
    assert diag['execution'] == 'unavailable' and diag['provider_failure'] == code
    assert diag['model_attempts'] == 1 and not diag['hint_applied']
    assert 'private detail' not in str(diag) and 'untrusted exception detail' not in str(diag)


def test_provider_response_size_limit_and_usage_reset(monkeypatch):
    from io import BytesIO
    from agent.graph.execution_policy import budget_scope
    from agent.node_agents.reflection import reviewer as transport
    from test_adaptive_reflection import budget
    model = transport.OpenAIReflectionModel('test-key', 'test-model')
    model.usage = {'total_tokens': 99}
    monkeypatch.setattr(transport, 'urlopen', lambda request, timeout: BytesIO(b' ' * 256001))
    request_budget = budget()
    with budget_scope(request_budget), pytest.raises(ReviewProviderError, match='PROVIDER_RESPONSE_LIMIT'):
        model.invoke({}, [], timeout=5)
    assert model.usage == {}
    assert request_budget.report()['llm_calls_by_role']['reflection'] == 1
