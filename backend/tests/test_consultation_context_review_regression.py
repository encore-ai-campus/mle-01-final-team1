"""Contextual review must not discard independently grounded consultation fields."""
from unittest.mock import Mock

import pytest

from agent.profile.scoped_consultation_adapter import (
    extract_scoped_consultation_information,
    provisional_fields,
    scoped_targets,
)
from agent.profile.scoped_extraction import build_scoped_request, supplement_scoped_information
from tests.test_scoped_consultation_adapter import field, objective
from tests.test_scoped_extraction import deposit, saving_request


@pytest.mark.parametrize('rate_clause', [
    '중도해지 이율은 연 1.5%로 가정해 주세요.',
    '중도해지 이율은 연 2.3% 또는 3%로 가정해 주세요.',
    '해지 후의 수익률은 연 3.8%로 가정하겠습니다.',
])
@pytest.mark.parametrize('inside_objective', [True, False])
def test_rate_assumption_preserves_independent_contract_periods(rate_clause, inside_objective):
    tid = 'contract_switch'
    holding = ('현재 하늘 자유적금에 매월 20만 원씩 2년 동안 납입했고 원금은 480만 원이에요. '
               '원래 3년짜리 적금이고 약정금리는 연 3.8%예요. '
               '앞으로 2년 뒤 자산 기준으로 유지와 해지 중 무엇이 나을까요?')
    text = holding + ' ' + rate_clause
    req = {
        'user_text': text,
        'turn_id': 'turn_b',
        'objectives': [objective(tid, text if inside_objective else holding)],
        'internal_request': {'information_requests': [
            field(name, tid) for name in ('contract_elapsed_months', 'contract_term_months', 'horizon_months')
        ]},
    }
    rows = extract_scoped_consultation_information(req)
    assert {r['field']: r['value'] for r in rows} == {
        'contract_elapsed_months': 24, 'contract_term_months': 36, 'horizon_months': 24,
    }
    assert all(r['quote'] in text for r in rows)


@pytest.mark.parametrize('inside_objective', [True, False])
def test_unrelated_rate_does_not_defer_current_evidence(inside_objective):
    main = '매달 25만원씩 18개월 적금 추천'
    text = main + '. 예상 수익률은 연 3.5%로 가정해줘.'
    scope = 'template:saving_recommendation'
    req = {
        'user_query': text,
        'objectives': [objective('saving_recommendation', text if inside_objective else main)],
        'required_information': [{'scope': scope, 'field': name} for name in (
            'monthly_contribution_krw', 'term_months')],
        'optional_information': [],
    }
    facts = {'monthly_contribution_krw': {'quote': '25만원', 'value': 250000},
             'term_months': {'quote': '18개월', 'value': 18}}
    assert not set(provisional_fields(req, facts=facts))


def test_only_the_affected_current_evidence_is_deferred():
    tid = 'deposit_allocation'
    scope = 'template:' + tid
    text = '운용할 현금 700만원. 비상금은 200만원으로 가정해줘. 6개월 예금 추천'
    facts = {'deposit_total_krw': {'quote': '700만원', 'value': 7000000},
             'emergency_reserve_krw': {'quote': '200만원', 'value': 2000000},
             'term_months': {'quote': '6개월', 'value': 6}}
    req = {'user_query': text, 'objectives': [objective(tid, text)],
           'required_information': [{'scope': scope, 'field': name} for name in facts],
           'optional_information': []}
    assert set(provisional_fields(req, facts=facts)) == {(scope, 'emergency_reserve_krw')}


def test_open_nonplan_field_keeps_context_and_uses_the_existing_model_call():
    text = ('별도로 굴릴 수 있는 700만원 중 비상금 200만원을 뺀 6개월 예금 추천. '
            '예상 수익률은 연 3.5%로 가정해줘.')
    req = deposit(text)
    literal = extract_scoped_consultation_information(req)
    wire, _ = build_scoped_request(req, literal)
    slot, = wire['slots']
    assert slot['field'] == 'deposit_total_krw'
    assert slot['expressions'] == ['700만원']
    assert wire['user_text'] == text and slot['sentence'] == text
    assert slot['semantic_review']
    assignment = {'id': slot['id'], 'quote': '700만원', 'interpretation': 'task_value'}
    model = Mock(return_value={'assignments': [assignment]})
    row, = supplement_scoped_information(req, literal, model=model)
    model.assert_called_once()
    assert row['value'] == 7000000 and row['quote'] == '700만원'
    assert row['scope']['scope_type'] == 'task'
    for rejected in (dict(assignment, interpretation='not_applicable'), dict(assignment, quote='900만원')):
        assert not supplement_scoped_information(req, literal, model=Mock(return_value={'assignments': [rejected]}))


def test_unresolved_condition_is_reviewed_not_discarded():
    text = '만약 별도로 굴릴 수 있는 700만원 중 비상금 200만원을 뺀 6개월 예금을 계산하면 어떨까?'
    req = deposit(text)
    assert not extract_scoped_consultation_information(req)
    wire, _ = build_scoped_request(req, [])
    assert wire['user_text'] == text
    assert all(s['sentence'] == text and s['semantic_review'] for s in wire['slots'])
    assert {s['field'] for s in wire['slots']} == {
        'deposit_total_krw', 'emergency_reserve_krw', 'term_months',
    }
    # The server still owns field/quote/value validation; the model can decline.
    selected = {'deposit_total_krw': '700만원', 'emergency_reserve_krw': '200만원', 'term_months': '6개월'}
    roles = any(len(slot['expressions']) > 1 for slot in wire['slots'])
    rows = []
    for slot in wire['slots']:
        quote = selected[slot['field']]
        assert quote in slot['expressions']
        row = {'id': slot['id'], 'quote': quote, 'interpretation': 'task_value'}
        if roles:
            row.update(role='current', previous_quote='')
        if 'occurrences' in slot:
            row['evidence_id'] = slot['evidence'][quote]
        rows.append(row)
    model = Mock(return_value={'assignments': rows})
    result = supplement_scoped_information(req, [], model=model)
    model.assert_called_once()
    assert {r['field']: r['value'] for r in result} == {
        'deposit_total_krw': 7000000, 'emergency_reserve_krw': 2000000, 'term_months': 6,
    }
    assert not supplement_scoped_information(req, [], model=Mock(return_value={'assignments': [
        dict(row, interpretation='not_applicable') for row in rows]}))


def test_explicit_global_assumption_is_not_automatically_promoted():
    text = '매달 25만원씩 18개월 적금 추천. 가정해 주세요.'
    req = saving_request(text)
    assert not extract_scoped_consultation_information(req)
    targets, quotes = scoped_targets(req, semantic=True)
    assert 'saving_recommendation' in targets and quotes['saving_recommendation'] == text


def test_masked_objective_cannot_donate_overlapping_evidence():
    from tests.test_scoped_consultation_adapter import converted

    left = '만약 월 25만원 적금'
    right = '25만원 적금, 별도로 현금 700만원 예금'
    text = '만약 월 ' + right
    req = converted()
    req.update(user_text=text, objectives=[objective('saving_recommendation', left),
                                          objective('deposit_allocation', right)])
    for semantic in (False, True):
        _, quotes = scoped_targets(req, semantic=semantic)
        deposit_quote = quotes['deposit_allocation']
        assert '700만원' in deposit_quote and '25만원' not in deposit_quote
