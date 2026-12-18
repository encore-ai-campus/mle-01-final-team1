"""Fixed model responses through the actual selector and registry. No API/DB."""
import json

import pytest

from agent.supervisor.engine.decision.selector import OpenAIDecision
from agent.supervisor.engine.decision.split_extraction import empty_info, routing_schema, enrichment_schema
from agent.supervisor.engine.semantic_contracts import ContractError, Turn
from agent.supervisor.planning.semantic.catalog import from_native
from agent.supervisor.services.llm.model_settings import decision_mode
from agent.supervisor.testing.regression.test_staged_decision import first, pick, Transport


def routing(*rows, extra='', **overrides):
    value = first(*(dict(row) for row in rows), extra=extra)
    for row in value['selections']:
        row.pop('info')
    value.update(overrides)
    return value


def invoke(question, *responses, mode='split', recent=()):
    transport = Transport(*responses)
    selector = OpenAIDecision(model='fixture-model', key='fixture-key', opener=transport, mode=mode)
    result = selector(Turn('session', 'turn', question, recent=recent), from_native())
    return result, selector, transport


def named(domain, name, institution='', kinds=(), aspects=(), limit=0):
    return {**empty_info(), 'targets': [{'domain': domain, 'name': name, 'institution_name': institution}],
            'product_types': list(kinds), 'aspects': list(aspects), 'requested_limit': limit}


CORE = '보증금과 월세 비용으로 월세 유지와 전세 전환을 비교해줘.'
RENT = '월세로 계속 살 경우에만 주거비 지원 정책도 찾아줘.'
LEFT = '월세로 계속 살 때는 정책 "청년월세 특별지원"의 신청방법도 알려줘.'
RIGHT = '전세로 옮길 때는 상품 "청년전용 버팀목전세자금대출"의 가입조건도 알려줘.'


def test_production_mode_is_structured_and_old_transport_is_unchanged(monkeypatch):
    from agent.supervisor.engine.execution.native_runtime import make_selector

    monkeypatch.setenv('OPENAI_API_KEY', 'fixture-key')
    monkeypatch.setenv('SUPERVISOR_DECISION_MODEL', 'fixture-model')
    monkeypatch.delenv('SUPERVISOR_DECISION_MODE', raising=False)
    assert decision_mode() == 'structured'
    assert make_selector(None).mode == 'structured'
    # Stale optional A/B environment values must not affect production.
    monkeypatch.setenv('SUPERVISOR_DECISION_MODE', 'integrated')
    assert decision_mode() == 'structured'
    assert make_selector(None).mode == 'structured'
    monkeypatch.setenv('SUPERVISOR_DECISION_MODE', 'typo')
    assert make_selector(None).mode == 'structured'
    q = '적금 추천해줘.'
    route, model, _ = invoke(q, first(pick('saving_recommendation', q)), mode='integrated')
    assert route.selections[0].template_id == 'saving_recommendation'
    assert model.attempts == 1 and model.extraction_observation is None


def test_numeric_scope_needs_no_catalogue_extraction():
    q = '월 상환액 40만원, 연 4%, 36개월로 대출 가능 원금을 계산해줘.'
    choice = pick('loan_capacity_calculation', q)
    choice['constraints'] = [{'quote': '월 상환액 40만원', 'strength': 'required'}]
    route, model, transport = invoke(q, routing(choice))
    assert model.attempts == 1 and route.selections[0].info == empty_info()
    assert route.selections[0].constraints == ({'quote': '월 상환액 40만원', 'strength': 'required'},)
    assert model.extraction_observation['skipped'] == {'loan_capacity_calculation': 'numeric_contract'}
    wire = transport.calls[0]['text']['format']['schema']
    assert 'info' not in wire['properties']['selections']['items']['properties']
    assert 'scenario_branch' not in wire['properties']['selections']['items']['properties']


def test_selected_product_extraction_only_and_no_catalog_replay():
    q = '하나은행 미래적금에 월 30만원씩 12개월 넣으면 실제 만기금이 얼마야?'
    raw = routing(pick('product_based_calculation', q))
    info = named('product', '미래적금', '하나은행', kinds=('savings',))
    route, model, transport = invoke(q, raw, {'slots': {'product_based_calculation': info}})
    assert route.selections[0].template_id == 'product_based_calculation'
    assert route.selections[0].info['targets'][0] == info['targets'][0]
    assert model.attempts == 2 and model.reuse_observation['additional_required'] is False
    assert model.extraction_observation['slots_validated'] is True
    assert transport.calls[1]['text']['format']['name'] == 'supervisor_extraction'
    payload = json.loads(transport.calls[1]['input'])
    assert set(payload) == {'selected_templates'}
    assert len(payload['selected_templates']) == 1
    assert payload['selected_templates'][0]['template_id'] == 'product_based_calculation'
    assert payload['selected_templates'][0]['source_quote'] == q
    assert 'fields' in payload['selected_templates'][0]
    assert '최근' not in json.dumps(payload, ensure_ascii=False)


def test_batch_multiple_purposes_and_keep_reference_safety():
    a = '지난번 추천한 적금과 새 적금을 비교해서 추천해줘.'
    b = '청년정책도 찾아줘.'
    q = a + ' ' + b
    choice = pick('saving_recommendation', a)
    choice['reference'] = '지난번 추천한 적금'
    choice['memory_policy'] = 'required'
    raw = routing(choice, pick('policy_eligibility', b), consultation_reality='actual', reality_quote='추천해줘')
    route, model, transport = invoke(q, raw, {'slots': {'saving_recommendation': empty_info(), 'policy_eligibility': empty_info()}})
    assert model.attempts == 2
    assert route.selections[0].reference == '지난번 추천한 적금'
    assert route.selections[0].memory_policy == 'required'
    assert route.consultation_reality == 'actual'
    payload = json.loads(transport.calls[1]['input'])
    assert [x['source_quote'] for x in payload['selected_templates']] == [a, b]
    assert set(transport.calls[1]['text']['format']['schema']['properties']['slots']['required']) == {'saving_recommendation', 'policy_eligibility'}


def test_exact_branch_lookup_uses_existing_algorithm():
    q = CORE + ' ' + LEFT + '\n' + RIGHT
    route, model, _ = invoke(q, routing(pick('housing_cost_comparison', CORE),
        pick('policy_facts_lookup', LEFT), pick('product_facts_lookup', RIGHT), extra=LEFT + '\n' + RIGHT))
    assert model.attempts == 1
    assert [(s.template_id, s.scenario_branch) for s in route.selections] == [
        ('housing_cost_comparison', ''), ('policy_facts_lookup', 'rent'), ('product_facts_lookup', 'jeonse')]
    assert model.extraction_observation['skipped']['policy_facts_lookup'] == 'exact_lookup'
    assert model.extraction_observation['skipped']['product_facts_lookup'] == 'exact_lookup'


def test_combined_enrichment_and_residual_uses_one_physical_call():
    q = CORE + ' ' + RENT + '\n' + RIGHT
    raw = routing(pick('housing_cost_comparison', CORE), pick('policy_search', RENT), extra=RIGHT)
    addition = {'selections': [pick('product_facts_lookup', RIGHT, 'jeonse')], 'ambiguity': ''}
    route, model, transport = invoke(q, raw, {'slots': {'policy_search': empty_info()}, 'additions': addition})
    assert model.attempts == 2 and model.reuse_observation['additional_required'] is True
    assert [(s.template_id, s.scenario_branch) for s in route.selections] == [
        ('housing_cost_comparison', ''), ('policy_search', 'rent'), ('product_facts_lookup', 'jeonse')]
    assert transport.calls[1]['text']['format']['name'] == 'supervisor_extraction_additions'
    payload = json.loads(transport.calls[1]['input'])
    assert payload['additional_work_quote'] == RIGHT
    assert all('policy_search' not in ids for ids in payload['allowed_by_branch'].values())
    schema = transport.calls[1]['text']['format']['schema']
    assert set(schema['properties']) == {'slots', 'additions'}
    assert '$defs' not in schema['properties']['additions']


def test_residual_only_preserves_existing_secondary_wire():
    q = CORE + ' ' + RENT
    route, model, transport = invoke(q, routing(pick('housing_cost_comparison', CORE), extra=RENT),
        {'selections': [pick('policy_search', RENT, 'rent')], 'ambiguity': ''})
    assert model.attempts == 2 and model.extraction_observation['requested_ids'] == []
    assert transport.calls[1]['text']['format']['name'] == 'supervisor_additions'
    assert route.selections[-1].scenario_branch == 'rent'


def test_exact_core_duplicate_not_sent_as_extraction_slot():
    core = '기존 예금 유지와 해지를 비교해줘.'
    extra = '해지해서 더 좋은 예금에 넣을지 비교해줘.'
    raw = routing(pick('deposit_switch', core), pick('product_search', extra), extra=extra)
    route, model, transport = invoke(core + ' ' + extra, raw, {'slots': {'deposit_switch': empty_info()}})
    assert [s.template_id for s in route.selections] == ['deposit_switch']
    assert model.extraction_observation['skipped']['product_search'] == 'core_duplicate'
    assert model.reuse_observation['pruned_ids'] == ['product_search']
    assert model.attempts == 2
    assert transport.calls[1]['text']['format']['name'] == 'supervisor_extraction'


@pytest.mark.parametrize('bad', ['unexpected_info', 'scenario_branch', 'unknown_id', 'fabricated_quote', 'bad_reference'])
def test_invalid_primary_never_spends_extraction_call(bad):
    q = '하나은행 미래적금 가입조건을 알려줘.'
    raw = routing(pick('product_lookup', q))
    row = raw['selections'][0]
    if bad == 'unexpected_info':
        row['info'] = empty_info()
    elif bad == 'scenario_branch':
        row['scenario_branch'] = 'rent'
    elif bad == 'unknown_id':
        row['template_id'] = 'not_registered'
    elif bad == 'fabricated_quote':
        row['quote'] = '없는 문장'
    else:
        row['reference'] = '없는 과거 참조'
        row['memory_policy'] = 'required'
    transport = Transport(raw)
    model = OpenAIDecision(model='fixture-model', key='fixture-key', opener=transport, mode='split')
    with pytest.raises(ContractError):
        model(Turn('session', 'turn', q), from_native())
    assert model.attempts == 1


@pytest.mark.parametrize('bad', ['extra_id', 'missing_id', 'fabricated_target', 'wrong_domain', 'plan_injection', 'wrong_bounds'])
def test_extraction_cannot_modify_selection_or_invent_scope(bad):
    q = '하나은행 미래적금 가입조건을 알려줘.'
    response = {'slots': {'product_lookup': named('product', '미래적금', '하나은행', aspects=('가입조건',))}}
    if bad == 'extra_id':
        response['slots']['policy_search'] = empty_info()
    elif bad == 'missing_id':
        response['slots'].clear()
    elif bad == 'fabricated_target':
        response['slots']['product_lookup']['targets'][0]['name'] = '없는적금'
    elif bad == 'wrong_domain':
        response['slots']['product_lookup']['targets'][0]['domain'] = 'policy'
    elif bad == 'plan_injection':
        response['execution_plan'] = []
    else:
        response['slots']['product_lookup']['requested_limit'] = 4
    transport = Transport(routing(pick('product_lookup', q)), response)
    model = OpenAIDecision(model='fixture-model', key='fixture-key', opener=transport, mode='split')
    with pytest.raises(ContractError):
        model(Turn('session', 'turn', q), from_native())
    assert model.attempts == 2


def test_ambiguous_branch_does_not_spend_second_call():
    q = CORE + ' 정책도 찾아줘.'
    route, model, _ = invoke(q, routing(pick('housing_cost_comparison', CORE), pick('policy_search', '정책도 찾아줘.')))
    assert route.kind == 'clarify' and model.attempts == 1


def test_slot_schema_uses_only_selected_registered_ids():
    catalog = from_native()
    primary = routing_schema(catalog, None)
    assert set(primary['properties']['selections']['items']['properties']['template_id']['enum']) == set(catalog) - {'custom'}
    schema = enrichment_schema(catalog, ['product_lookup', 'policy_search'], {})
    props = schema['properties']['slots']['properties']
    assert set(props) == {'product_lookup', 'policy_search'}
    assert props['product_lookup']['properties']['targets']['maxItems'] == 1
    assert props['policy_search']['properties']['targets']['maxItems'] == 0
    assert props['policy_search']['properties']['aspects']['items']['enum']


def test_reused_selector_resets_observations():
    q = '하나은행 미래적금 가입조건을 알려줘.'
    q2 = '월 상환액 40만원, 연 4%, 36개월로 대출 가능 원금을 계산해줘.'
    transport = Transport(routing(pick('product_lookup', q)), {'slots': {'product_lookup': named('product', '미래적금', '하나은행')}},
                          routing(pick('loan_capacity_calculation', q2)))
    model = OpenAIDecision(model='fixture-model', key='fixture-key', opener=transport, mode='split')
    model(Turn('session', 'turn1', q), from_native())
    model(Turn('session', 'turn2', q2), from_native())
    assert model.attempts == 1 and model.extraction_observation['requested_ids'] == []
    assert model.extraction_observation['skipped'] == {'loan_capacity_calculation': 'numeric_contract'}
