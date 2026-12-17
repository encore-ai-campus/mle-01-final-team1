"""Regression coverage for actual model wire boundaries, without API or DB."""
from copy import deepcopy
import json

import pytest

from agent.supervisor.engine.decision.staged import first_schema, second_schema, split_first
from agent.supervisor.engine.semantic_contracts import ContractError
from agent.supervisor.planning.semantic.catalog import from_native
from agent.supervisor.planning.scenarios.composition import options_view
from agent.supervisor.planning.tasks.info_catalog import INFO, ASPECTS, verify_info
from agent.supervisor.testing.regression.test_staged_decision import first, pick, Transport
from agent.supervisor.engine.decision.selector import OpenAIDecision
from agent.supervisor.engine.semantic_contracts import Turn


def variants(schema):
    def expanded(node):
        if isinstance(node, dict):
            if set(node) == {'$ref'} and node['$ref'].startswith('#/$defs/'):
                return expanded(schema['$defs'][node['$ref'].split('/')[-1]])
            return {k: expanded(v) for k, v in node.items()}
        if isinstance(node, list):
            return [expanded(v) for v in node]
        return node
    item = expanded(schema['properties']['selections']['items'])
    return item.get('anyOf', [item])


def test_primary_model_wire_has_no_branch_and_registry_only():
    catalog = from_native()
    wire = first_schema(catalog, None)
    assert 'scenario_branch' not in json.dumps(wire)
    assert all(v['additionalProperties'] is False for v in variants(wire))
    ids = {tid for v in variants(wire) for tid in v['properties']['template_id']['enum']}
    assert ids == {tid for tid in catalog if tid != 'custom' and '@' not in tid}
    for variant in variants(wire):
        assert set(variant['required']) == set(variant['properties'])
        for key in ('quote', 'purpose', 'reference'):
            assert variant['properties'][key] == {'type': 'string'}
    q = '월세와 전세를 비교해줘.'
    transport = Transport(first(pick('housing_cost_comparison', q)))
    model = OpenAIDecision(model='fixture-model', key='fixture-key', opener=transport)
    route = model(Turn('session', 'turn', q), catalog)
    assert route.selections[0].scenario_branch == ''
    assert model.attempts == 1
    assert transport.calls[0]['text']['format']['schema'] == wire


@pytest.mark.parametrize('key,value', [('scenario_branch', ''), ('scenario_branch', 'keep_vs_switch'),
                                      ('execution_plan', {}), ('agents', ['fund']), ('selection_key', 'contract_switch@keep')])
def test_primary_rejects_internal_fields(key, value):
    q = '기존 적금 유지와 해지 비교'
    item = pick('contract_switch', q)
    item[key] = value
    with pytest.raises(ContractError):
        split_first(first(item), q, from_native())


@pytest.mark.parametrize('tid', ['contract_switch@keep', 'unknown-template', 'custom'])
def test_primary_rejects_unregistered_or_composed_id(tid):
    q = '기존 적금 유지와 해지 비교'
    with pytest.raises(ContractError):
        split_first(first(pick(tid, q)), q, from_native())


def test_secondary_only_registered_branch_template_pairs():
    catalog = from_native()
    allowed = options_view(catalog)['contract_switch']
    wire = second_schema(catalog, allowed)
    pairs = {(branch, tid) for v in variants(wire) for branch in v['properties']['scenario_branch']['enum']
             for tid in v['properties']['template_id']['enum']}
    assert pairs == {(branch, tid) for branch, ids in allowed.items() for tid in ids}
    assert ('keep', 'policy_search') not in pairs
    assert ('switch', 'policy_search') in pairs


def test_public_model_fields_are_catalog_bound_and_historical_names_not_required():
    catalog = from_native()
    for v in variants(first_schema(catalog, None)):
        ids = v['properties']['template_id']['enum']
        if len(ids) != 1 or ids[0] not in INFO:
            continue
        spec = INFO[ids[0]]
        p = v['properties']['info']['properties']
        assert p['targets']['items']['properties']['domain']['enum'] == list(spec.agents)
        assert set(p['aspects']['items']['enum']) == {a for domain in spec.agents for a in ASPECTS[domain]}
        assert p['targets'].get('minItems', 0) == 0
        if spec.mode == 'recommendations':
            assert p['targets']['maxItems'] == 0


def test_public_single_scope_keeps_user_target_and_rejects_invented_target():
    from agent.supervisor.engine.execution.locked_runtime import _public_facts
    from types import SimpleNamespace
    q = '카카오뱅크 자유적금이 무슨 상품인지 알려줄래?'
    item = pick('product_lookup', '무슨 상품인지 알려줄래?')
    item['info']['targets'] = [{'domain': 'product', 'name': '카카오뱅크 자유적금', 'institution_name': ''}]
    choice = SimpleNamespace(template_id='product_lookup', quote=item['quote'], info=item['info'])
    assert verify_info(q, {'template_id': 'product_lookup', **item['info']}) is not None
    assert _public_facts(choice, q)['info_targets']['value'][0]['name'] == '카카오뱅크 자유적금'
    with pytest.raises(Exception, match='LOCKED_PUBLIC_TARGET_NOT_VERIFIED'):
        _public_facts(choice)
    bad = deepcopy(item['info'])
    bad['targets'][0]['name'] = '없는 상품'
    assert verify_info(q, {'template_id': 'product_lookup', **bad}) is None


@pytest.mark.parametrize('tid,question,targets,kinds,institution', [
    ('product_lookup', '카카오뱅크 자유적금이 무슨 상품인지 알려줄래?',
     [('product', '카카오뱅크 자유적금')], [], ''),
    ('product_search', '개인 상황 고려하지 말고 자유적립식 적금 상품 목록만 보여줘.', [], ['savings'], ''),
    ('policy_search', '청년 자격증 응시료 지원 정책 종류만 찾아줘. 내 조건은 고려하지 마.', [], [], ''),
    ('institution_products', '우리은행에는 어떤 정기적금이 있어? 내 상황에 맞춘 추천 말고 우리은행 상품만 보여줘.',
     [], ['savings'], '우리은행'),
    ('info_compare', '카카오뱅크 자유적금과 토스뱅크 자유적금의 가입 조건과 금리를 비교해줘.',
     [('product', '카카오뱅크 자유적금'), ('product', '토스뱅크 자유적금')], [], ''),
])
def test_public_lookup_contracts_accept_grounded_slots(tid, question, targets, kinds, institution):
    from agent.supervisor.engine.execution.locked_runtime import _public_facts
    from types import SimpleNamespace
    item = pick(tid, question, kinds=kinds)
    item['info']['targets'] = [{'domain': domain, 'name': name, 'institution_name': ''} for domain, name in targets]
    item['info']['institution_name'] = institution
    choice = SimpleNamespace(template_id=tid, quote=question, info=item['info'])
    assert _public_facts(choice, question) is not None
