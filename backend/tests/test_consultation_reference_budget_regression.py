"""Regression tests for nominal task budgets; no live model or DB required."""
from copy import deepcopy
from unittest.mock import Mock

import pytest

from agent.consultation.reference_budget import FIELD, SCOPE, budget_source_span, budget_value, candidates
from agent.profile.scoped_consultation_adapter import extract_scoped_consultation_information
from agent.profile.scoped_extraction import build_scoped_request, supplement_scoped_information
from agent.supervisor.context.profile.profile_contract import numeric_source_span
from agent.supervisor.engine.semantic_contracts import ContractError
from agent.supervisor.engine.execution.prepared_runtime import _defer_provisional_inputs
from tests.test_scoped_extraction import saving_request


@pytest.mark.parametrize('text,quote', [
    ('매달 30만원 정도 넣을거라면 어떤 적금이 좋을까?', '30만원 정도'),
    ('한 달에 대략 삼십만 원, 그쯤 부을 생각이야', '대략 삼십만 원'),
    ('적금에 월 30만 원가량 넣고 싶어', '30만 원가량'),
    ('매달 약 30만원씩 모으고 싶은데', '약 30만원'),
])
def test_model_reviews_a_nominal_budget_without_literal_autofill(text, quote):
    req = saving_request(text)
    assert not extract_scoped_consultation_information(req)
    wire, _ = build_scoped_request(req, [])
    slot = next(s for s in wire['slots'] if s['field'] == FIELD)
    assert quote in slot['expressions']
    assert text in wire['user_text']
    model = Mock(return_value={'assignments': [{'id': slot['id'], 'quote': quote, 'interpretation': 'nominal_budget'}]})
    row, = supplement_scoped_information(req, [], model=model)
    model.assert_called_once()
    assert row['value'] == 300_000 and row['quote'] == quote
    assert row['scope'] == {'scope_type': 'task', 'scope_id': 'saving_recommendation'}
    assert row['source'] == 'user_input'
    wire_row = {**row, 'scope': SCOPE, 'source': 'current_message'}
    turn = {'objectives': req['objectives'], 'turn_id': req['turn_id']}
    assert numeric_source_span(turn, wire_row, text) == (text.index(quote), text.index(quote) + len(quote))
    for bad in (dict(wire_row, value=1), dict(wire_row, source_ref='old'), dict(wire_row, scope='template:deposit_allocation')):
        with pytest.raises(ContractError):
            numeric_source_span(turn, bad, text)


@pytest.mark.parametrize('text', [
    '월 20~30만원 정도', '월 약 30만원 이하', '월 최대 약 30만원',
    '월 마이너스 약 30만원', '월 30만원 정도까지', '월 30만원 정도 또는 40만원',
    '월 2,00만원 정도', '월 - 30만원 정도',
])
def test_bound_range_and_invalid_amount_are_not_nominal_estimates(text):
    assert candidates(text) == []


@pytest.mark.parametrize('text', [
    '친구는 매달 30만원 정도 적금', '매주 30만원 정도 적금',
    '매달 30만원 정도 넣을 거야. 저축하지 않을래.',
    '월 30만원 정도 적금. 금액은 아직 정하지 못했어.',
])
def test_existing_owner_cadence_and_negation_protection_remains(text):
    req = saving_request(text)
    request, _ = build_scoped_request(req, [])
    assert not request or all(s['field'] != FIELD for s in request['slots'])


def test_independent_exact_period_is_not_erased_by_estimate():
    text = '매달 삼십만원 정도로 18개월간'
    req = saving_request(text)
    request, _ = build_scoped_request(req, [])
    rows = [{'id': s['id'], 'quote': s['expressions'][0],
             'interpretation': 'nominal_budget' if s.get('nominal_expressions') else 'task_value'}
            for s in request['slots']]
    result = supplement_scoped_information(req, [], model=Mock(return_value={'assignments': rows}))
    assert {r['field']: r['value'] for r in result} == {FIELD: 300_000, 'term_months': 18}


def test_no_forged_quote_or_unconfirmed_model_result():
    text = '매달 30만원 정도 적금'
    req = saving_request(text)
    request, _ = build_scoped_request(req, [])
    slot = next(s for s in request['slots'] if s['field'] == FIELD)
    for quote in ('30만원', '40만원 정도', '30만원 이상'):
        result = supplement_scoped_information(req, [], model=Mock(return_value={'assignments': [{'id': slot['id'], 'quote': quote, 'interpretation': 'nominal_budget'}]}))
        assert not result
    assert not supplement_scoped_information(req, [], model=Mock(side_effect=TimeoutError))
    assert budget_value('authenticated_profile', FIELD, '30만원 정도') is None
    assert budget_value(SCOPE, 'term_months', '30만원 정도') is None
    assert budget_source_span(text, text, '30만원 정도', selected=[0, 2]) is None


def test_provisional_current_amount_is_deferred_but_previous_and_form_are_preserved():
    text = '매달 대략 삼십만 원 적금'
    req = {'objectives': saving_request(text)['objectives'], 'required_information': [{'scope': SCOPE, 'field': FIELD}], 'optional_information': []}
    row = {'source': 'user_reported', 'source_turn_id': 't', 'value': 300_000}
    state = {'turn_id': 't', 'consultation_context': {'facts': {FIELD: row}}}
    original = deepcopy(state)
    prepared, held = _defer_provisional_inputs(req, state)
    assert held == {(SCOPE, FIELD)} and FIELD not in prepared['consultation_context']['facts']
    assert state == original
    assert not _defer_provisional_inputs(req, dict(state, turn_id='next'))[1]
    confirmed = dict(state, pending_input=[{'status': 'resolved', 'answers': {FIELD: 300_000}}])
    assert not _defer_provisional_inputs(req, confirmed)[1]


@pytest.mark.parametrize('text', [
    '월 24만원을 적금에 넣을 거라면 18개월로 알아보고 싶어',
    '만약 매월 24만원씩 18개월 적금을 넣는다면 어떤 게 나을까?',
    '월 24만원씩 18개월간 적금에 넣는 걸 가정하고 추천해줘',
])
def test_conditional_cues_route_to_one_semantic_review_instead_of_discard(text):
    req = saving_request(text)
    assert not extract_scoped_consultation_information(req)
    wire, _ = build_scoped_request(req, [])
    assert all(slot['sentence'] == text for slot in wire['slots'])
    assert all(slot['semantic_review'] for slot in wire['slots'])
    rows = [{'id': slot['id'], 'quote': slot['expressions'][0], 'interpretation': 'task_value'}
            for slot in wire['slots']]
    model = Mock(return_value={'assignments': rows})
    resolved = supplement_scoped_information(req, [], model=model)
    model.assert_called_once()
    assert {r['field']: r['value'] for r in resolved} == {FIELD: 240_000, 'term_months': 18}
    assert not supplement_scoped_information(req, [], model=Mock(return_value={'assignments': [
        {**row, 'interpretation': 'not_applicable'} for row in rows]}))


def test_semantic_model_sees_unmasked_context_when_other_number_is_not_a_scalar():
    text = '매달 21만원씩 적금, 기간은 2년 또는 3년'
    req = saving_request(text)
    wire, _ = build_scoped_request(req, [])
    slot, = wire['slots']
    assert slot['sentence'] == text
    assert slot['expressions'] == ['21만원']


def test_approximate_reply_requires_a_server_owned_savings_scope():
    from agent.consultation.clarification import validate_model_quotes

    ref = ('q', FIELD)
    raw = {'answers': [{'question_id': ref[0], 'field': ref[1], 'quote': '30만원 정도'}]}
    assert not validate_model_quotes(raw, '30만원 정도', {ref: {}})
    assert validate_model_quotes(raw, '30만원 정도', {ref: {}}, allow_reference_budget=True) == {
        ref: (300_000, '30만원 정도'),
    }
    for text in ('친구는 30만원 정도', '30만원 정도까지', '매주 30만원 정도', '30만원 정도 넣지 않아'):
        assert not validate_model_quotes(raw, text, {ref: {}}, allow_reference_budget=True)


def test_recommendation_principal_accepts_reference_but_exact_arithmetic_does_not():
    from agent.consultation.scope import _reported_principal_call

    inputs = {
        FIELD: {'source': 'user_reported', 'source_turn_id': 't', 'value': 300_000, 'quote': '30만원 정도'},
        'term_months': {'source': 'user_reported', 'source_turn_id': 't', 'value': 12, 'quote': '12개월'},
    }
    assert _reported_principal_call(inputs) is None
    call, = _reported_principal_call(inputs, allow_nominal=True)
    assert call['name'] == 'calculate_savings_principal'
    assert call['arguments'][FIELD] == {'ref': f'consultation.{FIELD}.value'}
    bad = {**inputs, FIELD: {**inputs[FIELD], 'value': 500_000}}
    assert _reported_principal_call(bad, allow_nominal=True) is None


def test_conditional_objective_does_not_remove_independent_deposit_fields():
    from tests.test_scoped_consultation_adapter import DEPOSIT, SAVING, converted, objective

    saving = '매월 24만원씩 18개월 적금을 넣을 거라면 추천해줘'
    deposit = '모아둔 돈 500만원은 12개월 예금'
    req = converted()
    req['user_text'] = f'{saving}. {deposit}'
    req['objectives'] = [objective(SAVING, saving), objective(DEPOSIT, deposit)]
    wire, _ = build_scoped_request(req, [])
    assert {s['objective'] for s in wire['slots']} == {SAVING, DEPOSIT}
    assert all(s['sentence'] in req['user_text'] for s in wire['slots'])
    assert {s['field'] for s in wire['slots'] if s['objective'] == DEPOSIT} == {
        'deposit_total_krw', 'term_months',
    }


def test_uncertainty_outside_objectives_does_not_hide_their_exact_candidates():
    from tests.test_scoped_consultation_adapter import converted

    req = converted()
    req['user_text'] += '. 월급은 약 300만원이야.'
    wire, _ = build_scoped_request(req, [])
    assert wire['user_text'] == req['user_text']
    assert len(wire['slots']) == 4
    assert all('300만원' not in s['expressions'] for s in wire['slots'])
