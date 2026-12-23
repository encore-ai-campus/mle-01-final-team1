"""Round 3-5: requested delivery, shared provenance and exact quote regressions."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from agent.node_agents.final_advice_agent.tools.delivery_policy import (
    requested_metric_names, requested_metric_plan, common_input_members,
    collective_members_in_text, exact_role_tail,
)
from agent.node_agents.final_advice_agent.tools.input_conditions import collective_input_scope
from agent.node_agents.final_advice_agent.tools.reference_forms import input_expression, difference_expression
from agent.node_agents.final_advice_agent.tools.reference_semantics import input_label_is_attached, input_role_suffix_end
from agent.node_agents.final_advice_agent.tools.native_relations import CODE_PREFIX, relation_delivered
from agent.node_agents.final_advice_agent.tools.semantic_delivery import DeliveryLedger, ProseUnit, matches_meaning
from agent_test.final_advice_agent.judge_scope import exact_quote_hints
from agent_test.final_advice_agent.judge_reference_repair import visible_paths


NAMES = ('projected_total_debt_krw', 'total_loan_interest_krw', 'total_product_interest_krw', 'projected_net_worth_krw')


@pytest.mark.parametrize('question,observed,expected', [
    ('현재 현금은 충분해. 잔여부채와 이자만 비교해줘.', NAMES[:2], NAMES[:2]),
    ('남은 부채와 대출 이자만 비교해 주세요.', NAMES[:3], NAMES[:2]),
    ('잔여부채와 이자만 비교해줘.', NAMES[:3], NAMES[:1]),
    ('예금 이자율을 알려줘.', NAMES[:3], ()),
    ('대출 이자와 잔여부채를 알려줘.', NAMES[:1], (NAMES[1], NAMES[0])),
    ('현재 잔여부채를 계산했어. 예상 순자산을 알려줘.', NAMES, (NAMES[3],)),
    ('잔여부채와 상품 이자만 알려줘.', NAMES[:2], (NAMES[0], NAMES[2])),
    ('대출과 예금을 검토 중입니다.', NAMES, ()),
])
def test_explicit_metric_roles(question, observed, expected):
    assert requested_metric_names(question, NAMES, observed) == expected


def metric(name, sid, value=100):
    return {'kind': 'M', 'payload': {'name': name, 'value': value, 'unit': 'KRW',
            'source_task_id': sid, 'source_run_id': 'run_' + sid, 'scenario_id': sid},
            'context': {'name': name}, 'internal': {'alias': 'calc', 'tool': 'project_future_assets'}}


def condition(sid, value=12, *, field='horizon_months', role='period', source='calculation_input', label='전망 기간'):
    literal = f'{value}개월' if role == 'period' else f'{value}원'
    return {'kind': 'I', 'payload': {}, 'internal': {}, 'context': {
        'source': source, 'role': role, 'field': field, 'literal': literal,
        'label': label, 'value': value, 'source_task_id': sid, 'source_run_id': 'run_' + sid,
        'calculation_alias': 'calc', 'calculation_tool': 'project_future_assets',
        'source_path': field, 'scenario_id': sid,
        'display_text': '시나리오 ' + ('유지안' if sid == 'a' else '전환안') + '의 ' + label + ' ' + literal + ' (계산 입력)'}}


def scenario_label(sid, label):
    return {'kind': 'I', 'payload': {}, 'internal': {}, 'context': {
        'source': 'scenario', 'role': 'scenario_label', 'literal': label,
        'display_text': '시나리오 ' + label, 'scenario_id': sid}}


def model_resolved():
    items = {'M0001': metric(NAMES[0], 'a'), 'M0002': metric(NAMES[1], 'a'),
             'M0003': metric(NAMES[0], 'b'), 'M0004': metric(NAMES[1], 'b')}
    catalogue = {'I0001': scenario_label('a', '유지안'), 'I0002': scenario_label('b', '전환안'),
                 'I0003': condition('a'), 'I0004': condition('b')}
    # Existing shared_input_groups owns the proof; cache it here to test
    # consumers independently of preparation/hierarchy fixtures.
    catalogue['I0003']['context']['common_refs'] = ('I0003', 'I0004')
    catalogue['I0004']['context']['common_refs'] = ('I0003', 'I0004')
    return SimpleNamespace(items=items, input_conditions=catalogue,
        scenarios=[{'id': 'a', 'label': '유지안', 'horizon_months': 12}, {'id': 'b', 'label': '전환안', 'horizon_months': 12}],
        _shared_input_groups=(('I0003', 'I0004'),),
        question='잔여부채와 이자만 비교해줘.', accepted={}, advice_hierarchy={})


def test_requested_roles_use_family_not_only_available_local_value(monkeypatch):
    from agent.node_agents.final_advice_agent.tools import input_conditions as ic
    r = model_resolved()
    a, b = ('a', 'run_a', 'calc', 'a'), ('b', 'run_b', 'calc', 'b')
    groups = {a: ['M0001', 'M0002'], b: ['M0003']}
    rules = {'project_future_assets': SimpleNamespace(primary=(NAMES[0],), supporting=NAMES[1:3])}
    native = lambda item: item['internal']['tool']
    monkeypatch.setattr(ic, 'calculation_families', lambda resolved: ((a, b),))
    assert requested_metric_plan(r, groups, native, rules) == {a: NAMES[:2], b: NAMES[:2]}
    monkeypatch.setattr(ic, 'calculation_families', lambda resolved: ())
    assert requested_metric_plan(r, groups, native, rules) == {a: NAMES[:2], b: NAMES[:1]}


@pytest.mark.parametrize('prefix', ['두 전망은 모두 ', '두 시나리오는 모두 ', '공통 계산 조건은 ', '두 방안은 동일한 '])
def test_common_period_rendering(prefix):
    r = model_resolved()
    key = 'I0003'
    members = common_input_members(r, key)
    assert members == ('I0003', 'I0004')
    assert collective_input_scope(r, prefix, ' 기준입니다.')
    displayed = input_expression(r.input_conditions[key], prefix, ' 기준입니다.', scenarios=r.scenarios,
                                 collective=True, common_members=members)
    assert '12개월' in displayed and '유지안' not in displayed and '전환안' not in displayed
    assert collective_members_in_text(r, prefix + '[[I0003:v]] 기준입니다.', {key}) == set(members)


@pytest.mark.parametrize('change', ['value', 'field', 'path', 'role', 'tool', 'source', 'missing', 'different_branch', 'third_scenario'])
def test_common_group_needs_complete_typed_proof(change):
    r = model_resolved()
    c = r.input_conditions['I0004']['context']
    if change == 'value':
        c['value'] = 24
    elif change == 'field':
        c['field'] = 'term_months'
    elif change == 'path':
        c['source_path'] = 'other'
    elif change == 'role':
        c['role'] = 'money'
    elif change == 'tool':
        c['calculation_tool'] = 'other'
    elif change == 'source':
        c['source'] = 'user_question'
    elif change == 'missing':
        r.input_conditions.pop('I0004')
    elif change == 'different_branch':
        c['scenario_id'] = 'a'
    else:
        r.scenarios.append({'id': 'c', 'label': '새 방안'})
    assert common_input_members(r, 'I0003') == ()
    assert not collective_members_in_text(r, '두 전망은 모두 [[I0003]] 기준입니다.', {'I0003'})


def test_scenario_assumption_and_calculation_proofs_are_distinct():
    r = model_resolved()
    r.input_conditions['I0005'] = condition('a', source='scenario', label='비교 기간')
    r.input_conditions['I0006'] = condition('b', source='scenario', label='비교 기간')
    assert set(common_input_members(r, 'I0005')) == {'I0003', 'I0004', 'I0005', 'I0006'}
    r._shared_input_groups = ()
    assert set(common_input_members(r, 'I0005')) == {'I0005', 'I0006'}
    r.scenarios[1]['horizon_months'] = 24
    assert not common_input_members(r, 'I0005')


@pytest.mark.parametrize('prefix,suffix', [('유지안의 ', ' 기준입니다.'), ('두 전망은 모두 전환안의 ', ' 기준입니다.'),
    ('두 전망은 모두 ', '의 전환안 결과입니다.'), ('두 전망은 모두 ', ' 반면 다른 계획입니다.')])
def test_no_common_ownership_from_local_or_contrast(prefix, suffix):
    r = model_resolved()
    assert not collective_input_scope(r, prefix, suffix)


def test_common_count_must_match_scenarios():
    r = model_resolved()
    r.scenarios.append({'id': 'c', 'label': '새 방안'})
    assert not collective_input_scope(r, '두 전망은 모두 ', ' 기준입니다.')


def test_common_coverage_expands_inputs_not_results():
    r = model_resolved()
    ledger = DeliveryLedger(r, [ProseUnit('두 전망은 모두 [[I0003]] 기준입니다.', ('I0003',))])
    c = SimpleNamespace(code='input:horizon_months', role='condition', text='', refs=('I0003', 'I0004'),
                        result_refs=(), evidence_mode='observed', input_proofs=())
    b = SimpleNamespace(scope=(), common=True)
    assert ledger.covered(b, c)
    assert not any('M0001' in span.refs for span in ledger.spans)
    assert not DeliveryLedger(r, [ProseUnit('유지안의 [[I0003]] 기준입니다.', ('I0003',))]).covered(b, c)


def result_clause(key):
    return SimpleNamespace(code='result:' + key, role='conclusion', text='[[' + key + ']]입니다.',
                           refs=(key,), result_refs=(key,), evidence_mode='result', input_proofs=())


def test_paired_branch_results_keep_local_ownership():
    r = model_resolved()
    text = '[[I0001:v]]은 [[M0001]], [[M0002]]이며 [[I0002:v]]는 [[M0003]], [[M0004]]입니다.'
    ledger = DeliveryLedger(r, [ProseUnit(text, tuple([*r.items, 'I0001', 'I0002']))])
    for key, item in r.items.items():
        p = item['payload']
        scope = (p['source_task_id'], p['source_run_id'], 'calc', p['scenario_id'])
        assert ledger.covered(SimpleNamespace(scope=scope, common=False), result_clause(key)), key
    # Wrong ownership cannot satisfy the missing branch.
    bad = DeliveryLedger(r, [ProseUnit('[[I0001:v]]은 [[M0003]], [[M0004]]입니다.', ('I0001', 'M0003', 'M0004'))])
    assert not bad.covered(SimpleNamespace(scope=('b', 'run_b', 'calc', 'b'), common=False), result_clause('M0004'))


@pytest.mark.parametrize('raw,expected', [
    ('[[M0001]]에서 [[M0002]]을 제외하면 [[M0003]]입니다.', True),
    ('현금 [[M0001:v]]에서 비상금 [[M0002:v]]을 제외하면 예금 가능 원금은 [[M0003:v]]입니다.', True),
    ('[[M0001]]에서 [[M0002]]을 빼면 [[M0003]]까지 예금할 수 있습니다.', True),
    ('[[M0002]]에서 [[M0001]]을 제외하면 [[M0003]]입니다.', False),
    ('[[M0001]]에서 [[M0002]]을 제외하지 않으면 [[M0003]]입니다.', False),
    ('[[M0001]], [[M0002]], [[M0003]]입니다.', False),
])
def test_relation_coverage_requires_exact_roles(raw, expected):
    keys = ('M0001', 'M0002', 'M0003')
    assert relation_delivered(CODE_PREFIX + 'calculate_deposit_allocation', raw, set(keys), keys) is expected
    assert not relation_delivered(CODE_PREFIX + 'calculate_deposit_allocation', raw, set(keys[:2]), keys)


def test_role_aware_rendering_preserves_native_provenance():
    r = model_resolved()
    income = condition('a', 3000000, field='monthly_net_income_krw', role='money', label='월 실수령 소득')
    assert input_label_is_attached(income, '실수령 월급 ', '월 실수령 소득')
    assert not input_label_is_attached(income, '월 생활비 ', '월 실수령 소득')
    item = r.input_conditions['I0003']
    rendered = item['context']['display_text']
    suffix = '의 전망 기간은 확인됐습니다.'
    assert suffix[input_role_suffix_end(item, suffix, rendered):] == '은 확인됐습니다.'
    assert input_role_suffix_end(item, '의 상환 기간은 확인됐습니다.', rendered) == 0
    assert input_role_suffix_end(item, suffix, '12개월') == 0
    assert exact_role_tail('가상 자유적금은 ', ('가상 자유적금',))
    assert not exact_role_tail('다른 가상 자유적금과 비교하면 ', ('가상 자유적금',))


def test_difference_preserves_direction_and_role():
    item = {'kind': 'D', 'context': {'name': 'comparison_assets_krw'}, 'payload': {'value': 100, 'unit': 'KRW',
            'from_scenario_id': 'a', 'to_scenario_id': 'b'}, 'internal': {'scenario_labels': {'a': '유지안', 'b': '전환안'}}}
    default = '비교 종료일 자산 차이 (전환안 − 유지안): +100원 (동일 기준)'
    def fmt(value, unit):
        return str(value) + '원'
    assert difference_expression(item, '비교 종료일 자산은 ', fmt, default, compact=True) == default.removeprefix('비교 종료일 자산 ')
    assert difference_expression(item, '다른 지표는 ', fmt, default, compact=True) == default


def test_meaning_signatures_do_not_drop_missing_or_negated_safety():
    text = '예금 원금과 비상자금을 구분합니다. 즉시 사용할 수 있는지 별도 확인이 필요합니다.'
    canonical = '예금 원금과 남겨 둘 비상자금을 구분합니다. 실제 비상자금의 즉시 사용 가능성은 별도 확인이 필요합니다.'
    assert matches_meaning('reserve_separation', 'interpretation', canonical, text)
    assert not matches_meaning('reserve_separation', 'interpretation', canonical, text.split('.')[0])
    assert not matches_meaning('reserve_separation', 'interpretation', canonical, text.replace('구분합니다', '구분하지 않습니다'))


def test_judge_hints_are_exact_visible_substrings_and_bounded():
    actual = {'final_advice': {'summary': '현재 조회 자료의 상태를 확인했습니다.', 'sections': [
        {'title': '계산 결과', 'body': '계산 결과는 가정에 따른 값입니다.\n실제 수령액은 별도 확인해야 합니다.'}],
        'warnings': ['현재 운영 여부는 공식 안내에서 확인하세요.']}, 'input': 'not evidence'}
    before = deepcopy(actual)
    hints = exact_quote_hints(actual)
    paths = visible_paths(actual)
    assert hints and actual == before
    assert all(h['path'] in paths and h['text'] in paths[h['path']] for h in hints)
    assert len(exact_quote_hints(actual, max_items=1)) == 1
    assert exact_quote_hints(actual, max_chars=8) == []
    assert sum(len(h['path']) + len(h['text']) for h in hints) <= 1200


# The following cases use the repository's actual golden inputs and actual
# builder/guard/renderer, but synthetic reproductions, not archived raw drafts.


def test_actual_v8_67_requested_metrics_are_visible_in_answer_and_table():
    from agent.node_agents.final_advice_agent.orchestration.preparation import prepare_advice
    from agent.nodes.output_guard import validate_advice
    from agent.nodes.renderer import render_response
    from agent_test.final_advice_agent.test_round_2_2 import _state
    from agent_test.final_advice_agent.test_round_3_4 import _run_actual
    state = _state('ADV-FULL-V8-67')
    resolved, comparison, _ = prepare_advice(state)
    required = {k for k, i in resolved.items.items() if i['kind'] == 'M' and i['payload']['name'] in NAMES[:2]}
    assert len(required) == 4 and required <= set(resolved.semantic_contract.primary)
    sections = []
    for scenario in resolved.scenarios:
        sid = scenario['id']
        label = next(k for k, i in resolved.input_conditions.items() if i['context'].get('role') == 'scenario_label' and i['context'].get('scenario_id') == sid)
        debt = next(k for k in required if resolved.items[k]['payload']['scenario_id'] == sid and resolved.items[k]['payload']['name'] == NAMES[0])
        sections.append({'title': f'[[{label}:v]]', 'body': f'[[{debt}]]입니다.', 'refs': [label, debt]})
    draft = {'summary': '확인된 잔여부채를 비교합니다.', 'summary_refs': [], 'sections': sections, 'warnings': []}
    out, canonical = _run_actual(state, draft)
    approved, issues = validate_advice({**state, 'final_advice': out['final_advice']}, canonical)
    assert not issues and approved['validation'] == 'passed'
    response = render_response({**state, 'final_advice': approved})
    for key in required:
        assert f"{resolved.items[key]['payload']['value']:,}원" in response['answer'], key
    assert comparison in response['comparisons']
    rows = [r for c in response['comparisons'] for r in c.get('rows', [])]
    for name in NAMES[:2]:
        row = next(r for r in rows if r['name'] == name)
        assert len(row['cells']) == 2
        assert {cell['metric']['value'] for cell in row['cells']} == {resolved.items[k]['payload']['value'] for k in required if resolved.items[k]['payload']['name'] == name}


def test_actual_v7_15_collective_period_has_no_single_branch_owner():
    from agent.node_agents.final_advice_agent.orchestration.preparation import prepare_advice
    from agent_test.final_advice_agent.test_round_2_2 import _state
    from agent_test.final_advice_agent.test_round_3_4 import _run_actual
    state = _state('ADV-COMPACT-V7-15')
    resolved, _, _ = prepare_advice(state)
    key = next(k for k, i in resolved.input_conditions.items() if i['context'].get('source') == 'calculation_input'
               and i['context'].get('field') == 'horizon_months' and common_input_members(resolved, k))
    keys = [k for k, i in resolved.items.items() if i['kind'] == 'M']
    draft = {'summary': '두 전략을 비교합니다.', 'summary_refs': [], 'warnings': [], 'sections': [
        {'title': '공통 조건', 'body': f'두 전망은 모두 [[{key}]] 기준입니다.', 'refs': [key, *keys]}]}
    out, _ = _run_actual(state, draft)
    body = out['final_advice']['sections'][0]['body'].split('\n')[0]
    assert '12개월' in body and all(s['label'] not in body for s in resolved.scenarios)


def test_actual_v8_26_relation_not_repeated_when_already_delivered():
    from agent.node_agents.final_advice_agent.orchestration.preparation import prepare_advice
    from agent_test.final_advice_agent.test_round_2_2 import _state
    from agent_test.final_advice_agent.test_round_3_4 import _run_actual
    state = _state('ADV-FULL-V8-26')
    resolved, _, _ = prepare_advice(state)
    keys = [next(k for k, i in resolved.items.items() if i['kind'] == 'M' and i['payload']['name'] == name)
            for name in ('deposit_total_krw', 'emergency_reserve_krw', 'principal_krw')]
    a, b, c = keys
    draft = {'summary': '확인된 예금 가능 금액을 안내합니다.', 'summary_refs': [], 'warnings': [], 'sections': [
        {'title': '예금 가능 금액', 'body': f'[[{a}]]에서 [[{b}]]을 제외하면 [[{c}]]입니다. 비상자금을 실제로 즉시 사용할 수 있는지 별도 확인이 필요합니다.', 'refs': keys}]}
    out, _ = _run_actual(state, draft)
    delivery = out['diagnostics']['semantic_contract']['delivery']['native_relations']
    assert delivery['already_present'] == 1 and delivery['server_rendered'] == 0
