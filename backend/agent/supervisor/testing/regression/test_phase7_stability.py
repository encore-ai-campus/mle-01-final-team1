"""Fixed responses test source-backed decisions, not live-model accuracy."""
import json

import pytest

from agent.supervisor.context.continuity.historical import latest_strategy, latest_lookup_strategy
from agent.supervisor.engine.decision.structured_decision import Source, historical_lookup, EXTRACTION_INSTRUCTIONS
from agent.supervisor.planning.semantic.catalog import from_native
from agent.supervisor.planning.semantic.template_input_catalog import extraction_model_view, extraction_view
from agent.supervisor.testing.regression.test_structured_decision import (
    bounds, empty_slots, extraction, invoke, row, selection,
)

CAPACITY = '세후 월급 290만원, 생활비 140만원, 월 의무상환액 35만원이야. 지속 가능한 저축액을 정하고'
RECOMMEND = '적금도 추천해줘.'
OWNER = 'savings_capacity_planning'
CHILD = 'saving_recommendation'


@pytest.mark.parametrize('mode', ['same', 'adjacent', 'overlap'])
def test_capacity_inclusion_preserves_scope_and_product_flag(mode):
    q = CAPACITY + ' ' + RECOMMEND
    source = Source(q)
    whole = source.full_scope()
    left, right = bounds(q, CAPACITY), bounds(q, RECOMMEND)
    if mode == 'same':
        left = right = whole
    elif mode == 'overlap':
        right = {'start': left['end'], 'end': right['end']}
    route, model, _ = invoke(q, selection(OWNER, CHILD), extraction({
        OWNER: row(OWNER, scope=left), CHILD: row(CHILD, scope=right)}))
    assert [s.template_id for s in route.selections] == [OWNER]
    assert route.selections[0].quote == q
    assert route.selections[0].info['product_types'] == ['savings']
    assert model.reuse_observation['pruned_ids'] == [CHILD]
    assert model.reuse_observation['inclusion_proofs'] == [
        {'owner': OWNER, 'child': CHILD, 'reason': 'registered_dependent_scope',
         'merged_scope': [whole['start'], whole['end']]}]


@pytest.mark.parametrize('tail', ['별도로 월 30만원 적금 추천해줘.', '동생의 적금도 추천해줘.', '월 20만원으로 적금도 추천해줘.'])
def test_capacity_distinct_recommendation_not_removed(tail):
    q = CAPACITY + ' ' + tail
    route, model, _ = invoke(q, selection(OWNER, CHILD), extraction({
        OWNER: row(OWNER, scope=bounds(q, CAPACITY)), CHILD: row(CHILD, scope=bounds(q, tail))}))
    assert {s.template_id for s in route.selections} == {OWNER, CHILD}
    assert not model.reuse_observation['pruned_ids']


def test_capacity_different_constraints_not_discarded():
    q = CAPACITY + ' ' + RECOMMEND
    full = Source(q).full_scope()
    condition = {'strength': 'required', 'evidence': bounds(q, '적금도')}
    route, model, _ = invoke(q, selection(OWNER, CHILD), extraction({
        OWNER: row(OWNER, scope=full), CHILD: row(CHILD, scope=full, conditions=[condition])}))
    assert len(route.selections) == 2
    assert not model.reuse_observation['pruned_ids']


def test_named_policy_facts_do_not_replace_personal_review():
    q = '청년월세 특별지원으로 매달 지원금을 받게 된다면 1년 동안 생활비 부담이 얼마나 줄어들까? 내가 신청 가능한지도 확인해줘.'
    owner, child = 'policy_benefit_projection', 'policy_eligibility'
    full = Source(q).full_scope()
    info = {**empty_slots(owner), 'targets': [{'domain': 'policy', 'name': '청년월세 특별지원', 'institution_name': ''}]}
    route, model, _ = invoke(q, selection(owner, child), extraction({
        owner: row(owner, scope=full, info=info), child: row(child, scope=full)}))
    assert {s.template_id for s in route.selections} == {owner, child}
    assert not model.reuse_observation['pruned_ids']
    assert model.extraction_observation['inclusion_blockers'][0]['reason'] == 'personal_eligibility_not_proven_by_fact_lookup'


@pytest.mark.parametrize('ref', ['지난번 추천한 적금의', '지난번 추천한 적금의 가입조건', '지난번 추천한 적금의 가입조건을 다시 알려줘.', '지난번 추천받은 적금 이름을 확인해줘.'])
def test_relative_reference_full_and_partial_evidence(ref):
    assert latest_strategy(ref)['recommendation_category'] == 'savings'


@pytest.mark.parametrize('ref', ['지난주 추천한 적금의 가입조건을 알려줘.', '지난번 첫번째 적금의 가입조건을 알려줘.', '지난번 추천한 적금 말고 다른 적금 알려줘.', '지난번 추천한 적금의 가입조건과 새 상품 추천해줘.', '지난번 추천한 미래적금의 가입조건을 알려줘.', '지난번 추천한 적금에 내가 가입 가능한지 알려줘.'])
def test_nonrelative_public_lookup_cannot_skip(ref):
    assert not latest_lookup_strategy(ref)
    assert not historical_lookup('product_lookup', ref)


@pytest.mark.parametrize('question,tid,category', [
    ('지난번 추천한 적금의 가입조건을 다시 알려줘.', 'product_lookup', 'savings'),
    ('지난번 추천한 정책의 신청방법을 알려줘.', 'policy_lookup', 'youth_policy'),
    ('지난번 추천한 예금의 이름을 알려줘.', 'product_lookup', 'deposit'),
])
def test_exact_history_uses_one_selection_call(question, tid, category):
    route, model, transport = invoke(question, selection(tid))
    assert model.attempts == 1 and len(transport.calls) == 1
    c = route.selections[0]
    assert c.reference == question and c.memory_policy == 'required'
    assert not c.info['targets']
    assert model.extraction_observation['skip_reason'] == 'exact_historical_lookup'
    assert model.extraction_observation['reference_bindings'][0]['latest_category'] == category
    assert latest_strategy(c.reference)['recommendation_category'] == category
    if '가입조건' in question:
        assert '가입조건' in c.info['aspects']
    if '신청방법' in question:
        assert '신청방법' in c.info['aspects']


def test_wrong_domain_and_complex_history_keep_extraction():
    q = '지난번 추천한 적금의 가입조건을 다시 알려줘.'
    assert not historical_lookup('policy_lookup', q)
    assert not historical_lookup('product_lookup', q + ' 은행도 추천해줘.')
    active = {'template_ids': ['product_lookup'], 'objective': '조회', 'scenarios': []}
    tid = 'product_lookup'
    from agent.supervisor.testing.regression.test_structured_decision import span
    _, model, _ = invoke(q, selection(tid), extraction({tid: row(tid, kind='historical_required', evidence=Source(q).full_scope())},
                         continuity={'kind': 'new', 'scenario_id': '', 'evidence': span()}), active=active)
    assert model.attempts == 2


def test_model_payload_compact_but_complete_inspection_contract():
    q = '대출은 기존대로 갚고 있어.\n매달 40만원으로 적금을 들지 대출을 더 갚을지 비교해줘.'
    tid = 'debt_vs_savings'
    route, _, transport = invoke(q, selection(tid), extraction({tid: row(tid)}))
    assert route.selections[0].quote == q
    data = json.loads(transport.calls[1]['input'])
    assert 'source_text' not in data and data['line_break_after']
    assert data['selected_templates'] == [extraction_model_view(from_native()[tid])]
    assert len(json.dumps(data['selected_templates'], ensure_ascii=False)) < len(json.dumps([extraction_view(from_native()[tid], q, multiple=False)], ensure_ascii=False))
    assert 'existing_context_fields_not_model_outputs' not in data['selected_templates'][0]
    assert '기억 정책' in EXTRACTION_INSTRUCTIONS
    assert set(transport.calls[0]['text']['format']['schema']['properties']) == {'route', 'selections'}
