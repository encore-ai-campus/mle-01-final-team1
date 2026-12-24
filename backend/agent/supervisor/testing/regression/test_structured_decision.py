"""Fixed responses through the production structured selector and actual registry."""
from copy import deepcopy
import json

import pytest

from agent.supervisor.engine.decision.selector import OpenAIDecision
from agent.supervisor.engine.decision.structured_decision import (
    Source, choose_ids, extraction_schema, info_schema, routing_schema,
)
from agent.supervisor.engine.semantic_contracts import ContractError, Turn
from agent.supervisor.planning.semantic.catalog import from_native
from agent.supervisor.planning.semantic.template_input_catalog import SPECS, extraction_view, selection_view
from agent.supervisor.testing.regression.test_staged_decision import Transport


def selection(*ids, route='template'):
    return {'route': route, 'selections': [{'template_id': tid} for tid in ids]}


def span(a=-1, b=-1):
    return {'start': a, 'end': b}


def bounds(question, literal):
    source = Source(question)
    matches = [(a, b) for a in range(len(source.matches)) for b in range(a, len(source.matches))
               if source.span(span(a, b)) == literal]
    assert len(matches) == 1
    return span(*matches[0])


def empty_slots(tid):
    return {k: [] if k in ('targets', 'product_types', 'aspects') else 0 if k == 'requested_limit' else ''
            for k in SPECS[tid].fields}


def row(tid, *, scope=None, kind='none', evidence=None, conditions=(), info=None):
    result = {'constraints': list(conditions), 'reference': {'kind': kind, 'evidence': span() if evidence is None else evidence}}
    if scope is not None:
        result['scope'] = scope
    if SPECS[tid].fields:
        result['info'] = empty_slots(tid) if info is None else info
    return result


def extraction(slots, **overrides):
    return {'slots': slots, 'excluded_agents': [], 'memory_opt_out': span(),
            'consultation_reality': 'unknown', 'reality_evidence': span(),
            'memory_storage_opt_out': span(), **overrides}


def invoke(question, *responses, active=None):
    transport = Transport(*responses)
    model = OpenAIDecision(model='fixture-model', key='fixture-key', opener=transport, mode='structured')
    route = model(Turn('session', 'turn', question, active_context=active), from_native())
    return route, model, transport


def test_all_registered_ids_have_separate_input_contracts():
    catalog = from_native()
    assert set(catalog) == set(SPECS)
    assert all(s.input_guidance and s.use and s.distinguish for s in SPECS.values())
    for tid, template in catalog.items():
        assert set(selection_view(template)) == {'id', 'use', 'distinguish'}
        view = extraction_view(template, '조건을 확인해 주세요.', multiple=True)
        assert set(view['output_catalog_fields']) == set(SPECS[tid].fields)
        assert set(info_schema(catalog, tid)['properties']) == set(SPECS[tid].fields)
        assert {r['field'] for r in view['existing_context_fields_not_model_outputs']} == {r.field for r in template.requirements}
    schema = routing_schema(catalog)
    assert set(schema['properties']) == {'route', 'selections'}
    assert set(schema['properties']['selections']['items']['properties']) == {'template_id'}


def test_selected_schema_only_and_literal_scope():
    q = '하나은행 미래적금에 월 30만원씩 12개월 넣으면 실제 만기금이 얼마야?'
    tid = 'product_based_calculation'
    info = {**empty_slots(tid), 'targets': [{'domain': 'product', 'name': '미래적금', 'institution_name': '하나은행'}], 'product_types': ['savings']}
    route, model, transport = invoke(q, selection(tid), extraction({tid: row(tid, info=info)}))
    assert model.attempts == 2
    assert route.selections[0].quote == q and route.selections[0].info['targets'] == info['targets']
    primary = json.loads(transport.calls[0]['input'])
    assert all(set(t) == {'id', 'use', 'distinguish'} for t in primary['templates'])
    assert not set(primary) & {'scenario_core_candidate_kinds', 'scenario_branch_labels', 'scenario_addition_candidates'}
    secondary = json.loads(transport.calls[1]['input'])
    assert [x['template_id'] for x in secondary['selected_templates']] == [tid]
    assert 'templates' not in secondary
    fields = transport.calls[1]['text']['format']['schema']['properties']['slots']['properties'][tid]['properties']
    assert set(fields) == {'constraints', 'reference', 'info'}
    assert set(fields['info']['properties']) == set(SPECS[tid].fields)


@pytest.mark.parametrize('tid', ['contract_switch', 'deposit_switch', 'contract_maturity', 'maintain_and_add'])
def test_current_contract_does_not_grant_memory(tid):
    q = '현재 가입한 적금의 기존 계약을 확인해 줘.'
    evidence = bounds(q, '현재 가입한 적금의 기존 계약을')
    route, model, _ = invoke(q, selection(tid), extraction({tid: row(tid, kind='current_contract', evidence=evidence)}))
    assert route.selections[0].template_id == tid
    assert route.selections[0].reference == '' and route.selections[0].memory_policy == 'none'
    assert model.attempts == 2


@pytest.mark.parametrize('kind,expected', [('historical_required', 'required'), ('historical_optional', 'if_relevant')])
def test_historical_identity_is_not_context_correction(kind, expected):
    q = '지난번 추천한 적금의 가입조건을 알려줘. 설명은 자세히 해줘.'
    tid = 'product_lookup'
    ref = bounds(q, '지난번 추천한 적금의')
    route, _, _ = invoke(q, selection(tid), extraction({tid: row(tid, kind=kind, evidence=ref)}))
    assert route.selections[0].template_id == tid
    assert route.selections[0].reference == '지난번 추천한 적금의'
    assert route.selections[0].memory_policy == expected
    assert not route.selections[0].info['targets']


CORE = '보증금과 월세 비용으로 월세 유지와 전세 전환을 비교해줘.'
LEFT = '월세로 계속 살 때는 정책 "청년월세 특별지원"의 신청방법도 알려줘.'
RIGHT = '전세로 옮길 때는 상품 "청년전용 버팀목전세자금대출"의 가입조건도 알려줘.'


NEW_DEPOSIT = '이번에는 예금을 추천받고 싶어. 여윳돈 1,000만원 중 비상금 300만원은 남기고 6개월 동안 넣을 거야.'
SAVED = {'template_ids': ['saving_recommendation'], 'objective': '적금 추천', 'scenarios': []}


def _after_savings(q, saving_scope, deposit_scope, kind='new'):
    ids = ['saving_recommendation', 'deposit_allocation']
    slots = {ids[0]: row(ids[0], scope=saving_scope), ids[1]: row(ids[1], scope=deposit_scope)}
    evidence = Source(q).full_scope()
    return invoke(q, selection(*ids), *[extraction(slots, continuity={'kind': kind, 'scenario_id': '', 'evidence': evidence})] * 2,
                  active=SAVED)


@pytest.mark.parametrize('scope', [span(), span(0, 13)])
def test_new_consultation_does_not_repeat_the_previous_purpose(scope):
    route, _, _ = _after_savings(NEW_DEPOSIT, scope, Source(NEW_DEPOSIT).full_scope())
    assert [s.template_id for s in route.selections] == ['deposit_allocation']


def test_previous_purpose_stays_when_it_is_asked_for_again():
    q = '이번에는 매달 20만원씩 넣을 적금을 추천해줘. 여윳돈 500만원은 예금으로 추천해줘.'
    first, second = '이번에는 매달 20만원씩 넣을 적금을 추천해줘.', '여윳돈 500만원은 예금으로 추천해줘.'
    route, _, _ = _after_savings(q, bounds(q, first), bounds(q, second))
    assert [s.template_id for s in route.selections] == ['saving_recommendation', 'deposit_allocation']


@pytest.mark.parametrize('scope', [span(), span(0, 13)])
def test_adding_another_amount_request_does_not_drag_the_previous_one_along(scope):
    route, _, _ = _after_savings(NEW_DEPOSIT, scope, Source(NEW_DEPOSIT).full_scope(), kind='extend')
    assert [s.template_id for s in route.selections] == ['deposit_allocation']
    assert route.continuity['kind'] == 'new'


def test_public_facts_can_still_extend_the_previous_consultation():
    q = '여기에 내게 맞는 청년 지원 정책도 같이 찾아줘.'
    ids = ['saving_recommendation', 'policy_eligibility']
    full = Source(q).full_scope()
    raw = extraction({tid: row(tid, scope=full) for tid in ids}, continuity={'kind': 'extend', 'scenario_id': '', 'evidence': full})
    route, _, _ = invoke(q, selection(*ids), raw, active=SAVED)
    assert [s.template_id for s in route.selections] == ids and route.continuity['kind'] == 'extend'


SWITCHED = '적금 말고 예금으로 볼래. 통장에 1,200만원 있고 200만원은 비상금으로 둘 거야. 기간은 12개월.'


@pytest.mark.parametrize('ids', [['deposit_allocation'], ['saving_recommendation', 'deposit_allocation']])
def test_replacing_the_purpose_is_a_new_consultation(ids):
    full = Source(SWITCHED).full_scope()
    slots = {tid: row(tid, scope=full) if len(ids) > 1 else row(tid) for tid in ids}
    raw = extraction(slots, continuity={'kind': 'revise', 'scenario_id': '', 'evidence': full})
    route, _, _ = invoke(SWITCHED, selection(*ids), raw, active=SAVED)
    assert [s.template_id for s in route.selections] == ['deposit_allocation']
    assert route.continuity['kind'] == 'new'


def test_changing_a_condition_stays_a_revision():
    q = '기간을 12개월로 바꿔서 다시 추천해줘'
    tid = 'saving_recommendation'
    raw = extraction({tid: row(tid)}, continuity={'kind': 'revise', 'scenario_id': '', 'evidence': Source(q).full_scope()})
    route, _, _ = invoke(q, selection(tid), raw, active=SAVED)
    assert route.continuity['kind'] == 'revise'


def test_optional_history_without_a_past_consultation_reads_no_memory():
    q = '이번에는 적금의 가입조건을 알려줘. 설명은 자세히 해줘.'
    tid = 'product_lookup'
    route, _, _ = invoke(q, selection(tid), extraction({tid: row(tid, kind='historical_optional', evidence=bounds(q, '이번에는'))}))
    assert route.selections[0].reference == '' and route.selections[0].memory_policy == 'none'


def test_multiple_branch_scopes_restored_without_model_quotes():
    q = CORE + '  ' + LEFT + '\n' + RIGHT
    ids = ['housing_cost_comparison', 'policy_facts_lookup', 'product_facts_lookup']
    slots = {tid: row(tid, scope=bounds(q, literal)) for tid, literal in zip(ids, (CORE, LEFT, RIGHT))}
    route, model, transport = invoke(q, selection(*ids), extraction(slots))
    assert [(s.template_id, s.scenario_branch) for s in route.selections] == [(ids[0], ''), (ids[1], 'rent'), (ids[2], 'jeonse')]
    assert [s.quote for s in route.selections] == [CORE, LEFT, RIGHT]
    assert model.attempts == 2 and model.reuse_observation['additional_required'] is False
    assert [p['text']['format']['name'] for p in transport.calls] == ['supervisor_primary', 'supervisor_extraction']


@pytest.mark.parametrize('owner,child,question', [
    ('loan_repayment', 'loan_prepayment_calculation', '대출 1200만원 중 300만원을 갚을지 유지할지 2년간 이자와 남는 돈을 비교해줘.'),
    ('maintain_and_add', 'saving_recommendation', '기존 적금은 유지하고 추가 월 30만원으로 새 적금 추천해줘.')])
def test_registered_same_scope_inclusion(owner, child, question):
    scope = Source(question).full_scope()
    slots = {tid: row(tid, scope=scope) for tid in (owner, child)}
    route, model, _ = invoke(question, selection(owner, child), extraction(slots))
    assert [s.template_id for s in route.selections] == [owner]
    assert model.reuse_observation['pruned_ids'] == [child]
    assert model.reuse_observation['inclusion_proofs'][0]['reason'] == 'registered_same_scope'


def test_distinct_scope_not_pruned():
    a = '기존 적금은 유지하고 월 30만원 추가 적금을 추천해줘.'
    b = '별도로 동생이 월 20만원 넣을 적금도 추천해줘.'
    q = a + ' ' + b
    owner, child = 'maintain_and_add', 'saving_recommendation'
    route, model, _ = invoke(q, selection(owner, child), extraction({owner: row(owner, scope=bounds(q, a)), child: row(child, scope=bounds(q, b))}))
    assert [s.template_id for s in route.selections] == [owner, child]
    assert not model.reuse_observation['pruned_ids']


def test_exact_lookup_skips_second_request():
    q = '상품 "e-정기예금"의 금리와 가입조건 알려줘'
    route, model, _ = invoke(q, selection('product_facts_lookup'))
    assert route.selections[0].template_id == 'product_facts_lookup'
    assert model.attempts == 1 and model.extraction_observation['skip_reason'] == 'exact_native_parser'


def test_active_context_requires_second_even_if_exact():
    q = '상품 "e-정기예금"의 금리와 가입조건 알려줘'
    tid = 'product_facts_lookup'
    active = {'template_ids': [tid], 'objective': '조회', 'scenarios': []}
    route, model, _ = invoke(q, selection(tid), extraction({tid: row(tid)}, continuity={'kind': 'new', 'scenario_id': '', 'evidence': span()}), active=active)
    assert route.continuity['kind'] == 'new' and model.attempts == 2


def test_numeric_contract_uses_no_catalogue_values_but_preserves_constraints():
    q = '대출 원금을 가정 금리로 역산하되 실제 추천은 하지 말아줘.'
    tid = 'loan_capacity_calculation'
    restriction = bounds(q, '실제 추천은 하지 말아줘.')
    route, model, transport = invoke(q, selection(tid), extraction({tid: row(tid, conditions=[{'strength': 'excluded', 'evidence': restriction}])}))
    assert route.selections[0].constraints[0]['quote'] == '실제 추천은 하지 말아줘.'
    assert not any(route.selections[0].info.values())
    assert model.attempts == 2
    assert 'info' not in transport.calls[1]['text']['format']['schema']['properties']['slots']['properties'][tid]['properties']


@pytest.mark.parametrize('bad', ['extra_id', 'bad_span', 'wrong_domain', 'fabricated_target', 'extra_field', 'raw_memory_policy', 'unrelated_ref'])
def test_bad_enrichment_never_publishes_route(bad):
    q = '하나은행 미래적금의 가입조건을 알려줘.'
    tid = 'product_lookup'
    info = {**empty_slots(tid), 'targets': [{'domain': 'product', 'name': '미래적금', 'institution_name': '하나은행'}]}
    raw = extraction({tid: row(tid, info=info)})
    value = raw['slots'][tid]
    if bad == 'extra_id':
        raw['slots']['policy_search'] = row('policy_search')
    elif bad == 'bad_span':
        value['constraints'] = [{'strength': 'required', 'evidence': span(0, 999)}]
    elif bad == 'wrong_domain':
        info['targets'][0]['domain'] = 'policy'
    elif bad == 'fabricated_target':
        info['targets'][0]['name'] = '없는적금'
    elif bad == 'extra_field':
        info['rate_pct'] = 4
    elif bad == 'raw_memory_policy':
        value['memory_policy'] = 'required'
    else:
        value['reference'] = {'kind': 'historical_required', 'evidence': Source(q).full_scope()}
    # A word index outside the question is asked once more; a second slip is refused.
    again = [raw] if bad == 'bad_span' else []
    with pytest.raises(ContractError):
        invoke(q, selection(tid), raw, *again)


def test_evidence_index_slip_is_asked_once_more():
    q = '하나은행 미래적금의 가입조건을 알려줘.'
    tid = 'product_lookup'
    info = {**empty_slots(tid), 'targets': [{'domain': 'product', 'name': '미래적금', 'institution_name': '하나은행'}]}
    good = extraction({tid: row(tid, info=info)})
    slip = deepcopy(good)
    slip['memory_opt_out'] = span(0, 999)
    route, model, transport = invoke(q, selection(tid), slip, good)
    assert route.selections[0].info['targets'][0]['name'] == '미래적금' and route.memory_opt_out == ''
    assert model.attempts == 3 and model.extraction_observation['evidence_retried'] is True
    assert [p['text']['format']['name'] for p in transport.calls] == ['supervisor_primary'] + ['supervisor_extraction'] * 2


def test_primary_rejects_extraction_and_unknown_ids():
    catalog = from_native()
    for raw in (selection('not_registered'), selection('custom'), selection('general', 'general'),
                {'route': 'template', 'selections': [{'template_id': 'general', 'quote': '원문'}]}):
        with pytest.raises(ContractError):
            choose_ids(raw, catalog)


def test_scope_and_optout_bounds():
    q = '과거 추천은 사용하지 마. 상품 조건을 알려줘.'
    tid = 'product_lookup'
    result = extraction({tid: row(tid)}, memory_opt_out=bounds(q, '과거 추천은 사용하지 마.'))
    route, _, _ = invoke(q, selection(tid), result)
    assert route.memory_opt_out == '과거 추천은 사용하지 마.'
    bad = deepcopy(result)
    bad['memory_opt_out'] = span(-1, 0)
    with pytest.raises(ContractError):
        invoke(q, selection(tid), bad, bad)


def test_schema_numeric_and_policy_catalog_slots():
    catalog = from_native()
    schema = extraction_schema(catalog, ['loan_capacity_calculation', 'policy_search'], Source('정책도 조회해줘.'), 'template', None)
    slots = schema['properties']['slots']['properties']
    assert 'info' not in slots['loan_capacity_calculation']['properties']
    assert set(slots['policy_search']['properties']['info']['properties']) == {'aspects', 'requested_limit'}


def test_explicit_retention_with_a_second_request():
    first = '아까 추천한 건 그대로 두고'
    second = '남은 돈으로 예금도 추천해줘.'
    q = first + ' ' + second
    route, _, _ = _after_savings(q, bounds(q, first), bounds(q, second), kind='extend')
    assert [s.template_id for s in route.selections] == ['saving_recommendation', 'deposit_allocation']
    assert route.continuity['kind'] == 'extend'
