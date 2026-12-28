"""Server-built maturity call for the product_based_calculation Fund task (facts lookup).

Offline only: a verified catalogue `rate_options` fact of one named product, the
user's quoted amount/term/timing, and the normal ToolManager validation.
"""
from copy import deepcopy
from urllib.parse import quote

import pytest

from agent.consultation.recovery import product_fact_maturity_call
from agent.node_agents.fund_agent import build_fund_agent
from agent.node_agents.fund_agent.runtime.tool_manager import ToolManager
from agent.node_agents.fund_agent.testing.evaluator import ReplayModel

LOOKUP = 'product_based_calculation__calculation_product_1'
TASK = 'product_based_calculation__product_calculation_1'
OBJECTIVE = '계산 대상 금액 {amount}원, 기간 {term}개월. 미확인 금액/기간은 확정하지 않음. 사용자 요청: '


def _metric(value, unit, ref):
    return {'value': value, 'unit': unit, 'as_of': '2026-11-30', 'evidence_ref': ref}


def _fact(product_id, options, *, rate_type='단리', saving_type='S'):
    disclosure = product_id + ':202611'
    refs = ['neo4j:ProductDisclosure:%s#disclosure_id' % quote(disclosure, safe='')]
    rows = []
    for index, (term, rate) in enumerate(options):
        oid = f'{disclosure}:{rate_type[:1]}:{term}:{index}'
        base = f'neo4j:RateOption:{quote(oid, safe="")}'
        rows.append({'rate_option_id': oid, 'disclosure_id': disclosure, 'rate_type': rate_type,
                     'saving_type_code': saving_type, 'base_rate_basis': 'advertised_base_rate',
                     'term_months': _metric(term, 'month', base + '#term_months'),
                     'base_rate': _metric(rate, '%/year', base + '#base_rate'),
                     'max_rate': _metric(rate + 0.5, '%/year', base + '#max_rate')})
        refs += [base + '#term_months', base + '#base_rate', base + '#max_rate']
    fact = {'fact_id': f'product_id:{product_id}:rate_options', 'entity_ref': {'kind': 'product_id', 'id': product_id},
            'field': 'rate_options', 'status': 'verified', 'value': rows, 'source_kind': 'catalog',
            'evidence_ref': refs[0], 'target_name': '가온 정기적금', 'institution_name': '가온은행'}
    name = {'fact_id': f'product_id:{product_id}:product_name', 'entity_ref': {'kind': 'product_id', 'id': product_id},
            'field': 'product_name', 'status': 'verified', 'value': '가온 정기적금', 'source_kind': 'catalog',
            'evidence_ref': refs[0]}
    return [fact, name], refs


def _row(value, quote_text, source='user_reported'):
    return {'value': value, 'quote': quote_text, 'source': source, 'source_turn_id': 't1'}


def _request(text, *, amount=(300000, '30만 원'), term=(12, '12개월'), options=((12, 3.6), (24, 3.9)),
             product_id='fss:saving:0077001:880001', amount_key='calculation_amount_krw', **fact_options):
    facts, refs = _fact(product_id, options, **fact_options)
    upstream = {'task_id': LOOKUP, 'run_id': 'run_lookup', 'plan_revision': 2, 'scenario_id': None,
                'status': 'completed', 'summary': 'facts',
                'data': {'mode': 'facts', 'candidates': [], 'facts': facts, 'search_meta': {'outcome': 'found'}},
                'evidence_refs': refs, 'warnings': [], 'needed_fields': []}
    inputs = {'term_months': _row(term[0], term[1])}
    if amount is not None:
        inputs[amount_key] = _row(amount[0], amount[1])
    return {'task_id': TASK, 'run_id': 'run_fund', 'plan_revision': 2, 'scenario_id': None,
            'objective': OBJECTIVE.format(amount=amount[0] if amount else '미확인', term=term[0]) + text,
            'user_query': text, 'source_quotes': [text],
            'profile_view': {'basic_profile': {}, 'financial_profile': {}},
            'consultation_inputs': inputs, 'upstream_results': {LOOKUP: upstream}}


class NoModel:
    """The server-built path must not need a tool choice."""
    def bind_tools(self, *args, **kwargs):
        raise AssertionError('model must not be called')


def _calls(request):
    return product_fact_maturity_call(request, ToolManager(request).facts)


SAVINGS_TEXT = '가온 정기적금에 매달 1일에 월 30만 원씩 12개월 동안 넣으면 만기에 얼마 받아요?'


def test_savings_beginning_timing_computes_from_disclosed_base_rate_without_model():
    request = _request(SAVINGS_TEXT)
    out = build_fund_agent(NoModel()).invoke(request)
    assert out['status'] == 'completed'
    [record] = out['data']['calculations']
    assert record['tool'] == 'calculate_savings_maturity'
    evidence = out['data']['calculation_evidence'][record['evidence_ref']]
    assert evidence['inputs'] == {'monthly_contribution_krw': 300000, 'annual_rate_pct': '3.6', 'term_months': 12,
                                  'interest_type': 'simple', 'contribution_timing': 'beginning',
                                  'compounds_per_year': None, 'tax_rate_pct': None}
    # Simple interest, beginning of month: 300,000 x 0.036/12 x (12 x 13 / 2) = 70,200.
    assert record['data']['gross_interest_krw'] == 70200
    assert record['data']['principal_krw'] == 3600000
    bound = next(p for p in evidence['provenance'] if 'fact_ref' in p)
    assert bound['rate_option_id'].endswith(':12:0') and bound['rate_basis'] == 'base_rate'
    assert bound['source_task_id'] == LOOKUP and bound['source_run_id'] == 'run_lookup'
    assert {p['field']: p['quote'] for p in evidence['provenance'] if 'quote' in p} == {
        'monthly_contribution_krw': '30만 원', 'term_months': '12개월', 'contribution_timing': '매달 1일'}
    assert '정액 적립 및 월초 납입 가정' in out['warnings']


def test_no_stated_timing_uses_documented_month_end_default():
    request = _request('가온 정기적금에 월 30만 원씩 12개월 동안 넣으면 만기에 얼마예요?')
    out = build_fund_agent(NoModel()).invoke(request)
    evidence = next(iter(out['data']['calculation_evidence'].values()))
    assert evidence['inputs']['contribution_timing'] == 'end'
    assert out['data']['calculations'][0]['data']['gross_interest_krw'] == 59400
    assert '정액 적립 및 월말 납입 가정' in out['warnings']


def test_user_rate_equal_to_disclosed_base_rate_is_accepted():
    calls = _calls(_request('가온 정기적금 기본금리 3.6%로 월 30만 원씩 12개월 넣으면 이자가 얼마예요?'))
    assert calls and calls[0]['name'] == 'calculate_savings_maturity'


def test_deposit_principal_uses_deposit_tool():
    text = '가온 정기예금에 1,500만 원을 6개월 동안 예치하면 이자가 얼마예요?'
    request = _request(text, amount=(15000000, '1,500만 원'), term=(6, '6개월'), options=((6, 3.2), (12, 3.4)),
                       product_id='fss:deposit:0077001:990002')
    out = build_fund_agent(NoModel()).invoke(request)
    [record] = out['data']['calculations']
    assert record['tool'] == 'calculate_deposit_maturity' and record['status'] == 'completed'
    # 15,000,000 x 3.2% x 6/12 = 240,000.
    assert record['data']['gross_interest_krw'] == 240000


@pytest.mark.parametrize('text', [
    '가온 정기적금 금리 4%로 월 30만 원씩 12개월 넣으면 얼마예요?',
    '가온 정기적금에 월 30만 원씩 12개월, 3.5% 적용하면 이자는요?',
])
def test_user_rate_different_from_disclosure_falls_back(text):
    assert _calls(_request(text)) is None


def test_two_options_for_the_stated_term_fall_back():
    assert _calls(_request(SAVINGS_TEXT, options=((12, 3.6), (12, 3.8), (24, 3.9)))) is None


def test_no_option_for_the_stated_term_falls_back():
    assert _calls(_request(SAVINGS_TEXT, options=((6, 3.1), (24, 3.9)))) is None


@pytest.mark.parametrize('change', ['profile_source', 'quote_mismatch', 'no_turn', 'missing'])
def test_unverified_amount_falls_back(change):
    request = _request(SAVINGS_TEXT)
    row = request['consultation_inputs']['calculation_amount_krw']
    if change == 'profile_source':
        row['source'] = 'profile_snapshot'
    elif change == 'quote_mismatch':
        row['value'] = 350000
    elif change == 'no_turn':
        row.pop('source_turn_id')
    else:
        del request['consultation_inputs']['calculation_amount_krw']
    assert _calls(request) is None


def test_two_payment_timings_fall_back():
    text = '가온 정기적금에 매달 1일이나 매달 말일에 월 30만 원씩 12개월 넣으면 얼마예요?'
    assert _calls(_request(text)) is None


@pytest.mark.parametrize('text', [
    '가온 정기적금 최고금리로 월 30만 원씩 12개월 넣으면 얼마예요?',
    '가온 정기적금에 월 30만 원씩 12개월 넣으면 세후 이자는 얼마예요?',
    '가온 정기적금에 월 30만 원씩 12개월 복리로 넣으면 얼마예요?',
])
def test_conditions_beyond_the_disclosed_base_option_fall_back(text):
    assert _calls(_request(text)) is None


def test_other_task_or_dependency_shape_falls_back():
    request = _request(SAVINGS_TEXT)
    assert _calls({**request, 'task_id': 'calculation'}) is None
    assert _calls({**request, 'candidate_scope': {'candidate_id': 'x'}}) is None
    two = deepcopy(request)
    two['upstream_results']['other'] = {**deepcopy(two['upstream_results'][LOOKUP]), 'task_id': 'other'}
    assert _calls(two) is None


def test_savings_amount_needs_monthly_wording_and_deposit_must_not_have_it():
    assert _calls(_request('가온 정기적금 30만 원 12개월이면 얼마예요?')) is None
    deposit = _request('가온 정기예금에 매달 30만 원씩 12개월 넣으면요?', product_id='fss:deposit:0077001:990002')
    assert _calls(deposit) is None


def test_fallback_keeps_the_model_path():
    text = '가온 정기적금 금리 4%로 월 30만 원씩 12개월 넣으면 얼마예요?'
    model = ReplayModel([{'name': 'calculate_savings_maturity', 'alias': 'm', 'arguments': {
        'monthly_contribution_krw': {'quote': '30만 원'}, 'term_months': {'quote': '12개월'},
        'annual_rate_pct': {'quote': '4%'}, 'interest_type': 'simple', 'contribution_timing': 'end'}}])
    out = build_fund_agent(model).invoke(_request(text))
    # The existing model-driven path (and its own validation) runs unchanged.
    assert model.calls == 1
    assert [r['alias'] for r in out['data']['calculations']][0] == 'm'


def test_option_binding_cannot_override_rate():
    request = _request(SAVINGS_TEXT)
    [call] = _calls(request)
    terms = call['arguments']['fact_option_terms']
    manager = ToolManager(request)
    record = manager.execute(call['name'], {'fact_option_terms': {**terms, 'interest_type': 'compound'}})
    assert record['status'] == 'needs_input'
    assert [i['field'] for i in record['issues']] == ['fact_option_terms']


def test_binding_that_does_not_validate_keeps_the_model_path():
    request = _request(SAVINGS_TEXT)
    for option in request['upstream_results'][LOOKUP]['data']['facts'][0]['value']:
        option.pop('disclosure_id')
    assert _calls(request) is not None
    model = ReplayModel([{'name': 'calculate_savings_principal', 'alias': 'p', 'arguments': {
        'monthly_contribution_krw': {'quote': '30만 원'}, 'term_months': {'quote': '12개월'}}}])
    out = build_fund_agent(model).invoke(request)
    assert model.calls == 1
    assert [r['alias'] for r in out['data']['calculations']] == ['p']


@pytest.mark.parametrize('frequency', ['매주', '매일', '격주로', ''])
def test_distributive_suffix_alone_does_not_establish_monthly_frequency(frequency):
    request = _request(f'가온 정기적금에 {frequency} 30만 원씩 12개월 동안 넣으면 만기에 얼마 받아요?')
    assert _calls(request) is None
