"""Offline regression of the phase-2 decision/compile boundary (no API or DB)."""
from copy import deepcopy
import json

import pytest

from agent.supervisor.engine.decision import staged
from agent.supervisor.engine.decision.selection_support import (
    compact_wire_schema, core_covers_extra, grounded_span, recover_product_calculation,
)
from agent.supervisor.engine.decision.selector import OpenAIDecision, schema, validate
from agent.supervisor.engine.semantic_contracts import ContractError, Turn
from agent.supervisor.engine.execution.scenario_options import resolve_options, _expected_tasks
from agent.supervisor.planning.semantic.catalog import from_native
from agent.supervisor.planning.tasks.lookup_catalog import parse_lookup
from agent.supervisor.testing.regression.test_staged_decision import first, pick, Transport


@pytest.mark.parametrize('name', ['카카오뱅크 자유적금', '테스트은행 행복적금', '테스트은행 정기예금'])
def test_named_calculation_recovers_only_literal_omission(name):
    q = f'{name}에 월 45만원씩 18개월 넣으면 실제 상품 금리 기준 만기금이 얼마야?'
    raw = first(pick('product_based_calculation', '실제 상품 금리 기준 만기금이 얼마야?'))
    catalog = from_native()
    transport = Transport(raw)
    model = OpenAIDecision(model='fixture-model', key='fixture-key', opener=transport)
    route = model(Turn('session', 'turn', q), catalog)
    choice = route.selections[0]
    assert choice.template_id == 'product_based_calculation'
    assert choice.quote == q
    assert choice.info['targets'][0]['name'] == name
    assert choice.info['targets'][0]['institution_name'] == ''  # don't guess boundaries
    assert '금리' in choice.info['aspects']
    assert model.attempts == 1
    from agent.supervisor.context.continuity.session import explicit_targets
    assert explicit_targets(choice) == [{'kind': 'product_name', 'name': name}]
    from agent.supervisor.planning.tasks.compiler import compile_template
    facts = {'resolved_targets': {'value': explicit_targets(choice)},
             'calculation_amount_krw': {'value': 450000}, 'term_months': {'value': 18}}
    tasks = compile_template(choice.template_id, choice.quote, facts)['execution_plan']['tasks']
    assert [t['agent'] for t in tasks] == ['product', 'fund']
    assert tasks[1]['depends_on'] == [tasks[0]['task_id']]
    assert tasks[0]['search_spec']['targets'][0]['name'] == name


@pytest.mark.parametrize('question', [
    '그 적금에 월 45만원 넣으면 얼마야?', '정기 예금에 100만원 넣으면 얼마야?',
    '금리 높은 적금에 월 30만원 넣으면?', '테스트은행 A적금과 B적금에 월 20만원씩 넣으면?',
    '테스트은행 행복적금 말고 다른 적금에 월 20만원 넣으면?'
])
def test_recovery_never_invents_target(question):
    assert recover_product_calculation(question) is None


def test_existing_target_is_preserved_not_rewritten():
    q = '테스트은행 행복적금에 월 20만원씩 1년 넣으면 만기금은 얼마야?'
    row = pick('product_based_calculation', '만기금은 얼마야?')
    row['info']['targets'] = [{'domain': 'product', 'name': '행복적금', 'institution_name': '테스트은행'}]
    parsed, _, _ = staged.split_first(first(row), q, from_native())
    assert parsed['selections'][0]['quote'] == q
    assert parsed['selections'][0]['info']['targets'] == row['info']['targets']
    bad = deepcopy(row)
    bad['info']['targets'][0]['name'] = '없는적금'
    with pytest.raises(ContractError, match='UNSUPPORTED_USER_QUOTE'):
        staged.split_first(first(bad), q, from_native())


def test_whitespace_only_evidence_and_nonliteral_rejection():
    assert grounded_span('월세로 계속 살 때', '월세로\n계속 살 때') == '월세로\n계속 살 때'
    for bad, source in [('100만원', '1 00만원'), ('20개월', '12개월'), ('가입', '해지'),
                        ('신청해줘', '신청하지 말아줘'), ('a b', 'a\nb / a\tb')]:
        with pytest.raises(ContractError, match='UNSUPPORTED_USER_QUOTE'):
            grounded_span(bad, source)


def test_two_scoped_explicit_lookups_reach_recipe_without_scope_loss():
    catalog = from_native()
    core = '월세와 전세 비용 비교해줘.'
    left = '월세로 계속 살 때는 정책 "청년월세 특별지원"의 신청방법도 알려줘.'
    right = '전세로 옮길 때는 상품 "청년전용 버팀목전세자금대출"의 가입조건도 알려줘.'
    extra = left + '\n' + right
    q = core + ' ' + extra
    primary, quote, allowed = staged.split_first(first(pick('housing_cost_comparison', core), extra=extra), q, catalog)
    a = pick('policy_facts_lookup', left, 'rent')
    b = pick('product_facts_lookup', right, 'jeonse')
    merged = staged.merge_second(primary, {'selections': [a, b], 'ambiguity': ''}, quote, allowed)
    route = validate(merged, q, catalog)
    opts = resolve_options(route.selections)
    tasks = _expected_tasks(opts)
    assert {(t['agent'], t['scenario_id']) for t in tasks} == {('policy', 'rent'), ('product', 'jeonse')}
    assert all(not t['depends_on'] for t in tasks)
    assert tasks[0]['search_spec']['targets'][0]['name'] == '청년월세 특별지원'
    assert tasks[1]['search_spec']['targets'][0]['name'] == '청년전용 버팀목전세자금대출'
    assert parse_lookup(left) is None  # never widen the standalone fast route
    bad = deepcopy(a)
    bad['info']['targets'] = [{'domain': 'policy', 'name': '청년전용 버팀목전세자금대출', 'institution_name': ''}]
    with pytest.raises(ContractError, match='UNSUPPORTED_USER_QUOTE') as err:
        staged.merge_second(primary, {'selections': [bad, b], 'ambiguity': ''}, quote, allowed)
    assert err.value.diagnostic_context == {'stage': 'additional', 'field': 'info.targets.name'}


@pytest.mark.parametrize('extra', ['더 좋은 예금에 넣을지', '해지해서 더 좋은 예금에 넣을지 비교해줘.',
                                  '새로운 예금으로 옮길지 비교해주세요.'])
def test_existing_core_search_does_not_call_second_decision(extra):
    q = '기존 예금 유지와 전환을 비교. ' + extra
    catalog = from_native()
    transport = Transport(first(pick('deposit_switch', q), extra=extra))
    selector = OpenAIDecision(model='fixture-model', key='fixture-key', opener=transport)
    route = selector(Turn('session', 'turn', q), catalog)
    assert [s.template_id for s in route.selections] == ['deposit_switch']
    assert selector.attempts == 1
    assert len(transport.calls) == 1
    assert not core_covers_extra('deposit_switch', '더 좋은 예금을 따로 찾아줘.')
    assert not core_covers_extra('deposit_switch', '더 좋은 예금에 넣을지 비교하고 청년 정책도 찾아줘.')
    assert not core_covers_extra('deposit_switch', '더 좋은 적금에 넣을지')


def _expand(root):
    def visit(x):
        if isinstance(x, dict):
            if set(x) == {'$ref'}:
                return visit(root['$defs'][x['$ref'].split('/')[-1]])
            return {k: visit(v) for k, v in x.items() if k != '$defs'}
        if isinstance(x, list):
            return [visit(v) for v in x]
        return x
    return visit(root)


def test_schema_compaction_is_exact_and_smaller():
    catalog = from_native()
    raw = schema(catalog, include_branch=False)
    item = raw['properties']['selections']['items']
    raw['properties']['selections']['items'] = staged._item_variants(item, staged._ids(catalog))
    raw['properties']['additional_work_quote'] = {'type': 'string'}
    raw['required'].append('additional_work_quote')
    packed = compact_wire_schema(raw)
    assert _expand(packed) == raw
    assert len(json.dumps(packed, ensure_ascii=False)) < len(json.dumps(raw, ensure_ascii=False))
    assert packed == staged.first_schema(catalog, None)
    assert 'scenario_branch' not in json.dumps(packed)


def test_professional_intent_and_execution_availability_are_distinct():
    catalog = from_native()
    q = '목돈 1200만원으로 1년짜리 예금을 들고 싶은데 비상금은 아직 얼마나 남겨야 할지 모르겠어.'
    transport = Transport(first(pick('deposit_allocation', q)))
    model = OpenAIDecision(model='fixture-model', key='fixture-key', opener=transport)
    route = model(Turn('session', 'turn', q), catalog)
    assert route.selections[0].template_id == 'deposit_allocation'
    assert model.attempts == 1
    prompt = transport.calls[0]['instructions']
    assert '입력 부족과 무관하게 전문 템플릿' in prompt
    assert '비상금 규모가 아직 정해지지 않아도' in transport.calls[0]['input']
    from agent.supervisor.context.requirements import requirements
    assert any(r.field == 'emergency_reserve_krw' and r.required for r in requirements('deposit_allocation', q))
