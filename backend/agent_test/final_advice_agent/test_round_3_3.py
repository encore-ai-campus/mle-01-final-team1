"""Offline regression checks for role-preserving Final Advice delivery."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from agent.node_agents.final_advice_agent.tools.native_relations import (
    CODE_PREFIX, DEPOSIT, bind_native_relation_literals, relation_delivered, relation_for_scope,
)
from agent.node_agents.final_advice_agent.tools.reference_semantics import (
    candidate_term_claims, contextualize_candidate_lists, normalize_input_surface,
    rebind_input_roles, shared_candidate_term, validate_explicit_input_roles,
)
from agent.node_agents.final_advice_agent.tools.candidate_status import (
    candidate_claim_limitation, candidate_status_sentence,
)
from agent.node_agents.final_advice_agent.contracts import AdviceContractError


def deposit_case(total=15_000_000, reserve=4_000_000, principal=11_000_000):
    values = (total, reserve, principal)
    items = {}
    for index, (name, value) in enumerate(zip(DEPOSIT.names, values, strict=True), 1):
        payload = {'name': name, 'value': value, 'unit': 'KRW', 'source_task_id': 'fund',
                   'source_run_id': 'run', 'scenario_id': None, 'evidence_ref': 'fund:evidence',
                   'value_kind': 'assumed'}
        items[f'M{index:04}'] = {'kind': 'M', 'payload': payload, 'context': dict(payload),
                                'internal': {'tool': DEPOSIT.tool, 'alias': 'allocation'}}
    accepted = {'fund': {'run_id': 'run', 'scenario_id': None, 'data': {'calculation_evidence': {
        'fund:evidence': {'tool': DEPOSIT.tool, 'result_alias': 'allocation', 'inputs': {
            'deposit_total_krw': total, 'emergency_reserve_krw': reserve,
        }},
    }}}}
    return SimpleNamespace(items=items, accepted=accepted, scenarios=[], input_conditions={})


@pytest.mark.parametrize('text', [
    '현금 1,500만원에서 비상금 400만원을 제외하면 예금 가능한 원금은 1,100만원입니다.',
    '보유 현금 15000000원 중 비상금 4,000,000원을 남기면 예금 가능 금액은 11,000,000원입니다.',
    '보유 현금 1500만원에서 비상금 400만원을 빼면 1100만원까지 예금할 수 있습니다.',
])
def test_native_relation_exact_roles_preserve_calculation(text):
    r = deposit_case()
    original = deepcopy(r.items)
    revised, keys = bind_native_relation_literals(r, text, ['M0003'])
    assert keys == ['M0001', 'M0002', 'M0003']
    assert revised == DEPOSIT.sentence.format(*keys)
    assert relation_delivered(CODE_PREFIX + DEPOSIT.tool, revised, keys, keys)
    assert r.items == original


@pytest.mark.parametrize('text', [
    '현금 1500만원에서 비상금 400만원을 제외하면 예금 가능한 원금은 1200만원입니다.',
    '현금 400만원에서 비상금 1500만원을 제외하면 예금 가능한 원금은 1100만원입니다.',
    '현금 1500만원에서 비상금 400만원을 더하면 예금 가능한 원금은 1100만원입니다.',
    '현금 1500만원에서 비상금 400만원을 제외하면 예금 가능한 원금은 1100만원입니다. 가입 승인도 완료했습니다.',
    '현금 [[M9999]]에서 비상금 400만원을 제외하면 예금 가능한 원금은 1100만원입니다.',
])
def test_no_unverified_relation_literal_binding(text):
    r = deposit_case()
    assert bind_native_relation_literals(r, text, list(r.items)) == (text, [])


@pytest.mark.parametrize('change', ['wrong_scope', 'wrong_evidence', 'wrong_unit', 'duplicate_role', 'scenario', 'missing_input'])
def test_relation_requires_native_scope_and_input_proof(change):
    r = deposit_case()
    if change == 'wrong_scope':
        r.items['M0002']['internal']['alias'] = 'another'
    elif change == 'wrong_evidence':
        r.items['M0002']['payload']['evidence_ref'] = 'other'
    elif change == 'wrong_unit':
        r.items['M0002']['payload']['unit'] = 'KRW/month'
    elif change == 'duplicate_role':
        r.items['M0004'] = deepcopy(r.items['M0002'])
    elif change == 'scenario':
        r.scenarios.append({'id': 'x'})
    elif change == 'missing_input':
        del r.accepted['fund']['data']['calculation_evidence']['fund:evidence']['inputs']['emergency_reserve_krw']
    assert relation_for_scope(r, ('fund', 'run', 'allocation', None), DEPOSIT.tool) is None


def test_all_refs_are_not_proof_of_relation():
    keys = ('M0001', 'M0002', 'M0003')
    code = CODE_PREFIX + DEPOSIT.tool
    canonical = DEPOSIT.sentence.format(*keys)
    assert relation_delivered(code, canonical, keys, keys)
    assert not relation_delivered(code, canonical.replace('제외하면', '더하면'), keys, keys)
    assert not relation_delivered(code, DEPOSIT.sentence.format(keys[1], keys[0], keys[2]), keys, keys)
    assert not relation_delivered(code, canonical, keys[:2], keys)
    assert not relation_delivered(code, '[[M0001]]입니다. [[M0002]]입니다. [[M0003]]입니다.', keys, keys)


def _input(field, value, alias='cashflow'):
    return {'kind': 'I', 'payload': {}, 'internal': {}, 'context': {
        'source': 'calculation_input', 'field': field, 'role': 'money', 'value': value,
        'source_task_id': 'fund', 'source_run_id': 'run', 'calculation_alias': alias,
        'scenario_id': None, 'source_path': field, 'position_kind': None, 'position_index': None,
    }}


@pytest.mark.parametrize('field,label', [
    ('monthly_net_income_krw', '월 실수령 소득'),
    ('monthly_living_expenses_krw', '생활비'),
    ('monthly_debt_payment_krw', '월 의무상환액'),
])
def test_equal_zero_inputs_keep_their_native_role(field, label):
    r = SimpleNamespace(items={}, input_conditions={
        'I0001': _input('existing_monthly_contribution_krw', 0),
        'I0002': _input(field, 0),
    })
    text = label + '은 [[I0001:v]]입니다.'
    with pytest.raises(AdviceContractError, match='INPUT_SCOPE_MISMATCH'):
        validate_explicit_input_roles(r, text, field='body')
    repaired, keys = rebind_input_roles(r, text, ['I0001'])
    assert keys == ['I0002'] and '[[I0002:v]]' in repaired
    validate_explicit_input_roles(r, repaired, field='body')


@pytest.mark.parametrize('change', ['different_scope', 'different_value', 'ambiguous', 'not_declared'])
def test_equal_input_rebinding_is_fail_closed(change):
    r = SimpleNamespace(items={}, input_conditions={
        'I0001': _input('existing_monthly_contribution_krw', 0),
        'I0002': _input('monthly_debt_payment_krw', 0),
    })
    declared = ['I0001']
    if change == 'different_scope':
        r.input_conditions['I0002']['context']['calculation_alias'] = 'another'
    elif change == 'different_value':
        r.input_conditions['I0002']['context']['value'] = 100
    elif change == 'ambiguous':
        r.input_conditions['I0003'] = deepcopy(r.input_conditions['I0002'])
    else:
        declared = []
    text = '월 의무상환액은 [[I0001:v]]입니다.'
    assert rebind_input_roles(r, text, declared) == (text, [])


@pytest.mark.parametrize('literal,prefix,suffix,expected', [
    ('1년 뒤', '', ' 뒤 확인', ('', '질문에서 제시한 1년')),
    ('월 20만원', '월 ', '씩', ('', '질문에서 제시한 월 20만원')),
    ('연 3%', '연 ', '입니다.', ('', '질문에서 제시한 연 3%')),
    ('1년 뒤', '', ' 후 확인', ('', '질문에서 제시한 1년 뒤')),
])
def test_exact_adjacent_input_components_only(literal, prefix, suffix, expected):
    item = {'context': {'source': 'user_question', 'literal': literal,
                        'role': 'period' if '년 뒤' in literal else 'money'}}
    assert normalize_input_surface(item, prefix, '질문에서 제시한 ' + literal, suffix) == expected


def _candidates():
    items = {}
    for i, name in enumerate(('가람 적금', '나래 적금'), 1):
        ck, mk = f'C{i:04}', f'M{i:04}'
        items[ck] = {'kind': 'C', 'payload': {'source_task_id': 'product', 'source_run_id': 'run',
                    'candidate_id': f'p{i}'}, 'context': {'scenario_id': None, 'name': name}, 'internal': {}}
        items[mk] = {'kind': 'M', 'payload': {'source_task_id': 'product', 'source_run_id': 'run',
                     'scenario_id': None, 'candidate_id': f'p{i}', 'name': 'term_months', 'value': 12,
                     'unit': 'month', 'value_kind': 'estimated', 'as_of': '2026-12'},
                     'context': {}, 'internal': {'candidate_key': ck, 'option': {'rate_type': 'fixed', 'saving_type': 'regular'}}}
    return SimpleNamespace(items=items)


def test_collective_period_retains_each_native_candidate_reference():
    r = _candidates()
    value = '두 상품의 공통 기간은 [[M0001:v]]입니다.'
    assert shared_candidate_term(r, r.items['M0001'], '두 상품의 공통 기간은 ') == ('M0001', 'M0002')
    assert candidate_term_claims(r, value, field='body') == ['M0001', 'M0002']


@pytest.mark.parametrize('change', ['term', 'option', 'task', 'as_of', 'missing_metric'])
def test_collective_period_is_not_value_only(change):
    r = _candidates()
    if change == 'term':
        r.items['M0002']['payload']['value'] = 24
    elif change == 'option':
        r.items['M0002']['internal']['option']['saving_type'] = 'free'
    elif change == 'task':
        r.items['M0002']['payload']['source_task_id'] = 'other'
    elif change == 'as_of':
        r.items['M0002']['payload']['as_of'] = '2025-12'
    else:
        del r.items['M0002']
    with pytest.raises(AdviceContractError, match='METRIC_LABEL_CONFLICT'):
        candidate_term_claims(r, '두 상품의 공통 기간은 [[M0001:v]]입니다.', field='body')


@pytest.mark.parametrize('agent,claim,forbidden', [('product', '판매중', '판매 중'), ('policy', '모집중', '모집 중'),
                                                  ('policy', '운영중', '운영 중')])
def test_active_is_not_live_availability(agent, claim, forbidden):
    c = {'agent': agent, 'availability': 'active', 'eligibility': {'status': 'eligible'}}
    prose = candidate_status_sentence(c)
    assert '자료상' in prose and '별도 확인' in prose and forbidden not in prose
    assert '별도 확인' in candidate_claim_limitation(c, claim)
    assert forbidden not in candidate_claim_limitation(c, claim)


def test_candidate_only_lines_become_meaningful_and_ordered():
    value = '동시 수급 가능하다고 단정할 수 없습니다.\n[[C0002]] [[C0001]]\n조건을 확인하세요.'
    result = contextualize_candidate_lists(value)
    assert result == ('동시 수급 가능하다고 단정할 수 없습니다.\n'
                      '함께 확인할 후보는 [[C0002]], [[C0001]]입니다.\n조건을 확인하세요.')
    assert contextualize_candidate_lists(result) == result


@pytest.mark.parametrize(('raw', 'expected'), [
    ('[[C0001]] / [[C0002]]', '[[C0001]], [[C0002]]'),
    ('[[C0002:v]] [[C0001:v]]', '[[C0002:v]], [[C0001:v]]'),
    ('[[C0001:v]] / [[C0002]]', '[[C0001:v]], [[C0002]]'),
    ('[[C0001:v]] / [[C0002]] / [[C0001]]', '[[C0001]], [[C0002]]'),
    ('[[C0001]] / [[C0002:v]] / [[C0001:v]]', '[[C0001]], [[C0002:v]]'),
    ('[[C0001]] / [[C0001]] / [[C0002]]', '[[C0001]], [[C0002]]'),
])
def test_candidate_list_preserves_reference_expression_form(raw, expected):
    result = contextualize_candidate_lists(raw)
    assert result == '함께 확인할 후보는 ' + expected + '입니다.'
    assert contextualize_candidate_lists(result) == result


@pytest.mark.parametrize('raw', [
    '[[C0001]] 조건을 확인하세요.',
    '[[C0001]] / [[C0001:v]]',
    '[[C0001]]의 조건과 [[C0002]]의 조건을 구분합니다.',
    '[[C0001]] / [[M0001]]',
])
def test_candidate_list_does_not_rewrite_non_list_prose(raw):
    assert contextualize_candidate_lists(raw) == raw


def test_policy_claim_keeps_application_status_distinct_from_operation():
    context = {'agent': 'policy', 'availability': 'active', 'eligibility': {'status': 'eligible'}}
    value = candidate_claim_limitation(context, '모집중')
    assert all(term in value for term in ('현재 운영 여부', '신청·모집 상태', '별도 확인'))
    assert '모집 중' not in value


def test_real_golden_deposit_replay():
    """Real golden input; synthetic raw-number draft from the reported failure class."""
    from agent.node_agents.final_advice_agent.agent import run_final_advice
    from agent.node_agents.final_advice_agent.orchestration.preparation import prepare_advice
    from agent.node_agents.final_advice_agent.testing.fixtures import ReplayModel
    from agent.nodes.output_guard import validate_advice
    from agent_test.final_advice_agent.test_round_2_2 import _state

    state = _state('ADV-FULL-V8-26')
    before = deepcopy(state)
    resolved, _, _ = prepare_advice(state)
    keys = [k for k, i in resolved.items.items() if i['kind'] == 'M' and i['payload']['name'] in DEPOSIT.names]
    assert len(keys) == 3
    result_key = next(k for k in keys if resolved.items[k]['payload']['name'] == 'principal_krw')
    draft = {'summary': '[[' + result_key + ']]입니다.', 'summary_refs': [result_key], 'sections': [
        {'title': '예금 가능 금액', 'body': '현금 1500만원에서 비상금 400만원을 제외하면 예금 가능한 원금은 1100만원입니다.', 'refs': keys},
    ], 'warnings': []}
    canonical = []
    model = ReplayModel(draft=draft)
    result = run_final_advice(state, model=model, draft_sink=canonical.append)
    assert result['status'] in ('draft_ready', 'partial'), result['diagnostics']
    assert model.calls == 1 and state == before and len(canonical) == 1
    final = result['final_advice']
    body = '\n'.join(s['body'] for s in final['sections'])
    assert all(s in body for s in ('보유 현금', '비상금', '제외하면', '예금 가능 원금'))
    assert '검증된 자료상 지표' not in body
    assert {m['name'] for s in final['sections'] for m in s.get('metrics', [])} >= set(DEPOSIT.names)
    approved, issues = validate_advice({**state, 'final_advice': final}, canonical[0])
    assert not issues and approved['validation'] == 'passed'
