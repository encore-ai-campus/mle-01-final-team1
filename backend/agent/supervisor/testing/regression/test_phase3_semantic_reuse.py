"""Fixed responses isolate semantic selection from deterministic plan binding."""
from copy import deepcopy
import json

import pytest

from agent.supervisor.engine.decision import staged
from agent.supervisor.engine.decision.selector import OpenAIDecision
from agent.supervisor.engine.decision.semantic_reuse import branch_candidates
from agent.supervisor.engine.semantic_contracts import ContractError, Turn
from agent.supervisor.planning.semantic.catalog import from_native
from agent.supervisor.engine.execution.scenario_options import resolve_options, _expected_tasks
from agent.supervisor.testing.regression.test_staged_decision import first, pick, Transport


def invoke(question, *responses):
    transport = Transport(*responses)
    model = OpenAIDecision(model='fixture-model', key='fixture-key', opener=transport)
    route = model(Turn('session', 'turn', question), from_native())
    return route, model, transport


CORE = '현금 3000만원으로 월세 유지와 전세 전환 비용을 비교해줘.'
RENT = '월세로 계속 살 경우에만 청년 주거비 지원 정책도 따로 찾아줘.'
LEFT = '월세로 계속 살 때는 정책 "청년월세 특별지원"의 신청방법도 알려줘.'
RIGHT = '전세로 옮길 때는 상품 "청년전용 버팀목전세자금대출"의 가입조건도 알려줘.'


@pytest.mark.parametrize('quote,hint', [(RENT, ''), (RENT, RENT),
    ('청년 주거비 지원 정책도 따로 찾아줘.', ''), (RENT, '   ')])
def test_first_reuses_independent_policy_purpose(quote, hint):
    route, model, transport = invoke(CORE + ' ' + RENT,
        first(pick('housing_cost_comparison', CORE), pick('policy_search', quote), extra=hint))
    assert [(s.template_id, s.scenario_branch) for s in route.selections] == [
        ('housing_cost_comparison', ''), ('policy_search', 'rent')]
    assert route.selections[1].quote == RENT
    assert model.attempts == len(transport.calls) == 1
    assert model.reuse_observation['additional_required'] is False
    assert 'scenario_branch' not in json.dumps(transport.calls[0]['text']['format']['schema'])
    assert [(x.template_id, x.branch_id) for x in resolve_options(route.selections)] == [('policy_search', 'rent')]


@pytest.mark.parametrize('hint', ['', LEFT + '\n' + RIGHT])
def test_first_reuses_two_explicit_lookup_purposes(hint):
    q = CORE + ' ' + LEFT + '\n' + RIGHT
    route, model, _ = invoke(q, first(pick('housing_cost_comparison', CORE),
        pick('policy_facts_lookup', LEFT), pick('product_facts_lookup', RIGHT), extra=hint))
    assert model.attempts == 1
    opts = resolve_options(route.selections)
    assert [(o.template_id, o.branch_id) for o in opts] == [('policy_facts_lookup', 'rent'), ('product_facts_lookup', 'jeonse')]
    tasks = _expected_tasks(opts)
    assert {(t['agent'], t['scenario_id']) for t in tasks} == {('policy', 'rent'), ('product', 'jeonse')}
    assert all(not t['depends_on'] for t in tasks)


@pytest.mark.parametrize('hint', [RIGHT, LEFT + '\n' + RIGHT])
def test_partial_first_uses_second_only_for_unresolved_purpose(hint):
    q = CORE + ' ' + LEFT + '\n' + RIGHT
    route, model, transport = invoke(q, first(pick('housing_cost_comparison', CORE), pick('policy_facts_lookup', LEFT), extra=hint),
        {'selections': [pick('product_facts_lookup', RIGHT, 'jeonse')], 'ambiguity': ''})
    assert [s.template_id for s in route.selections] == ['housing_cost_comparison', 'policy_facts_lookup', 'product_facts_lookup']
    assert model.attempts == 2
    assert model.reuse_observation['primary_keys'] == ['housing_cost_comparison', 'policy_facts_lookup@rent']
    assert model.reuse_observation['additional_required'] is True
    secondary = json.loads(transport.calls[1]['input'])
    assert secondary['additional_work_quote'] == RIGHT
    assert all('policy_facts_lookup' not in ids for ids in secondary['allowed_by_branch'].values())


def test_core_duplicate_is_pruned_without_second_call():
    core = '기존 예금 유지와 해지 비교. '
    extra = '해지해서 더 좋은 예금에 넣을지 비교해줘.'
    route, model, _ = invoke(core + extra, first(pick('deposit_switch', core),
        pick('product_search', extra, kinds=('deposit',)), extra=extra))
    assert [s.template_id for s in route.selections] == ['deposit_switch']
    assert model.attempts == 1
    assert model.reuse_observation['pruned_ids'] == ['product_search']


def test_distinct_search_not_pruned_just_because_same_agent():
    core = '기존 예금 유지와 전환을 비교. '
    extra = '전환하면 별도로 정기예금 목록도 알려줘.'
    route, model, _ = invoke(core + extra, first(pick('deposit_switch', core),
        pick('product_search', extra, kinds=('deposit',))))
    assert [(s.template_id, s.scenario_branch) for s in route.selections] == [('deposit_switch', ''), ('product_search', 'switch')]
    assert model.attempts == 1


def test_ambiguity_does_not_reclassify_or_guess_branch():
    q = CORE + ' 정책도 찾아줘.'
    route, model, _ = invoke(q, first(pick('housing_cost_comparison', CORE), pick('policy_search', '정책도 찾아줘.')))
    assert route.kind == 'clarify' and not route.selections
    assert model.attempts == 1
    assert branch_candidates('housing_cost_comparison', '월세와 전세 둘 다의 경우에만 정책도 찾아줘.') != {'rent'}
    assert not branch_candidates('housing_cost_comparison', '월세가 아닌 경우에는 정책도 찾아줘.')
    assert not branch_candidates('housing_cost_comparison', '월세 지원을 신청하면 정책도 찾아줘.')
    assert not branch_candidates('deposit_switch', '해지 수수료가 면제되는 경우 상품도 찾아줘.')


def test_second_cannot_guess_or_override_branch():
    q = CORE + ' ' + RENT
    raw = first(pick('housing_cost_comparison', CORE), extra=RENT)
    with pytest.raises(ContractError, match='STAGE_TWO_SCOPE_REJECTED'):
        invoke(q, raw, {'selections': [pick('policy_search', RENT, 'jeonse')], 'ambiguity': ''})
    vague = '정책도 찾아줘.'
    route, model, _ = invoke(CORE + ' ' + vague, first(pick('housing_cost_comparison', CORE), extra=vague),
        {'selections': [pick('policy_search', vague, 'rent')], 'ambiguity': ''})
    assert route.kind == 'clarify' and model.attempts == 2


def test_primary_cannot_create_branch_or_authorize_new_work():
    q = CORE + ' ' + RENT
    bad = pick('policy_search', RENT, 'rent')
    with pytest.raises(ContractError, match='STAGE_ONE_BRANCH_FORBIDDEN'):
        invoke(q, first(pick('housing_cost_comparison', CORE), bad))
    with pytest.raises(ContractError, match='STAGE_ONE_SCENARIO_LOCK'):
        invoke(q, first(pick('housing_cost_comparison', CORE), pick('deposit_switch', RENT)))
    with pytest.raises(ContractError, match='STAGE_ONE_EXTRA_QUOTE'):
        invoke(q, first(pick('housing_cost_comparison', CORE), pick('policy_search', RENT), extra='원문에 없는 목적'))
    unsupported = '월세로 계속 살 때는 중도상환액도 계산해줘.'
    with pytest.raises(ContractError, match='STAGE_ONE_OPTION_NOT_ALLOWED'):
        invoke(CORE + ' ' + unsupported, first(pick('housing_cost_comparison', CORE),
            pick('loan_prepayment_calculation', unsupported)))


def test_named_lookup_conditional_particle():
    q = '월세로 계속 살 경우에만 정책 "청년월세 특별지원"의 신청방법도 알려줘.'
    route, model, _ = invoke(CORE + ' ' + q, first(pick('housing_cost_comparison', CORE), pick('policy_facts_lookup', q)))
    assert model.attempts == 1
    assert resolve_options(route.selections)[0].facts['lookup_scope']['value'] == q


def test_numeric_info_schema_and_field_specific_diagnostics():
    catalog = from_native()
    question = '연 4% 36개월 원리금균등에 월 상환액 40만원으로 최대 대출 원금은 얼마야?'
    route, model, transport = invoke(question, first(pick('loan_capacity_calculation', question)))
    assert route.selections[0].template_id == 'loan_capacity_calculation' and model.attempts == 1
    wire = transport.calls[0]['text']['format']['schema']
    from agent.supervisor.testing.regression.test_decision_wire_contract import variants
    numeric = next(v['properties']['info']['properties'] for v in variants(wire)
                   if 'loan_capacity_calculation' in v['properties']['template_id']['enum'])
    assert numeric['targets']['maxItems'] == numeric['aspects']['maxItems'] == 0
    assert numeric['requested_limit']['maximum'] == 0
    raw = first(pick('loan_capacity_calculation', question))
    raw['selections'][0]['info']['requested_limit'] = 4
    with pytest.raises(ContractError, match='INFO_BOUNDS') as err:
        staged.split_first(raw, question, catalog)
    assert err.value.diagnostic_context == {'stage': 'primary', 'field': 'info.requested_limit'}


def test_user_alias_is_not_catalog_product_identity():
    q = '적금 A와 적금 B의 유지와 재배분 운용안 A/B를 비교해줘.'
    raw = first(pick('multi_contract_reallocation', q))
    route, _, _ = invoke(q, raw)
    assert route.selections[0].quote == q
    assert not route.selections[0].info['targets']
    bad = deepcopy(raw)
    bad['selections'][0]['info']['targets'] = [{'domain': 'product', 'name': 'A적금', 'institution_name': ''}]
    with pytest.raises(ContractError, match='INFO_UNUSED_CATALOG_SLOT'):
        invoke(q, bad)


def test_intent_boundaries_are_catalog_metadata_not_posthoc_routing():
    catalog = from_native()
    assert '월 상환액' in catalog['loan_prepayment_calculation'].description
    assert '중도상환 전후 수치 계산' in catalog['loan_repayment'].exclusions[0]
    assert '원금' in catalog['savings_plan_comparison'].description
    assert '이전 상담' in catalog['context_correction'].description
    assert '정보가 부족하다는 이유로 선택하지 않는다' in catalog['general'].description
    q = '지난번 비상금을 남기라고 했던 이유를 알려줘.'
    choice = pick('context_correction', q)
    choice['reference'] = '지난번 비상금을 남기라고 했던'
    choice['memory_policy'] = 'required'
    route, model, _ = invoke(q, first(choice))
    assert route.selections[0].template_id == 'context_correction'
    assert model.attempts == 1
