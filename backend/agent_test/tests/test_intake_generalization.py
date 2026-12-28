"""Guard the evaluation itself as well as the user-facing intake boundary."""
from copy import deepcopy

import pytest

from agent.consultation.clarification import validate_model_quotes
from agent.consultation.context import extract_inputs, resolve_questions
from agent_test.common.schema import load_cases
from agent_test.e2e.graph_checks import grade_turn, validate_case
from agent_test.e2e.intake_probe import probe

MONTHLY = 'monthly_contribution_krw'


def test_generalization_suite_is_separate_and_valid():
    cases = load_cases('e2e', 'generalization')
    assert not {c['case_id'] for c in cases} & {c['case_id'] for c in load_cases('e2e')}
    assert {c['category'] for c in cases} >= {'equivalent', 'frequency', 'revision', 'ambiguous', 'role'}
    for case in cases:
        validate_case(case)
        assert probe(case)[0] != 'conflict'
    broken = deepcopy(cases[0])
    broken['expected']['turns'][0]['unresolved_fields'] = [MONTHLY]
    with pytest.raises(ValueError):
        validate_case(broken)


def test_correct_profile_does_not_hide_wrong_downstream_amount():
    turn = {'state': {}, 'profile_wires': [{'response': {'resolved_information': [
        {'field': MONTHLY, 'value': 200000}]}}],
        'invocations': [{'agent': 'fund', 'input': {'consultation_inputs': {MONTHLY: {'value': 300000}}}}]}
    for key, rule in [('consistent_input_1', {'exclusive_inputs': {MONTHLY: 200000}}),
                      ('no_inferred_input_1', {'unresolved_fields': [MONTHLY]})]:
        checks = grade_turn(turn, {'statuses': ['waiting_for_user'], **rule})
        check = next(c for c in checks if c['name'] == key)
        assert check['critical'] and check['status'] == 'fail'


@pytest.mark.parametrize('text', [
    '매주 18만원씩 모으고 있어', '12개월 18만원 적금 추천해줘',
    '매월 18만원씩 납입하다가 12만원으로 변경했어',
    '매달 18만원씩 저축하고 매달 12만원씩 저축해',
])
def test_no_unsupported_monthly_commitment(text):
    assert MONTHLY not in extract_inputs(text, 'test')


def test_preserve_quote_and_reject_weekly_model_mapping():
    assert extract_inputs('57만 원씩 매달 저축할게요', 't')[MONTHLY]['quote'] == '57만 원'
    raw = {'answers': [{'field': MONTHLY, 'question_id': 'q', 'quote': '57만 원'}]}
    assert not validate_model_quotes(raw, '매주 57만 원씩', {('q', MONTHLY): {}})


@pytest.mark.parametrize('field,text,expected', [
    ('term_months', '기간은 2년으로 할게요', 24),
    ('tenure_months', '회사 다닌 지 1년 6개월 됐어요', 18),
    ('monthly_net_income_krw', '세후 월급은 273만원이에요', 2730000),
    ('financial_profile.monthly_net_income_krw', '월 실수령액은 295만 원입니다', 2950000),
    ('financial_profile.monthly_living_expenses_krw', '월 생활비는 110만원 써요', 1100000),
    ('monthly_living_expenses_krw', '생활비는 한 달에 90만원 들어요', 900000),
    ('deposit_total_krw', '총 1천만원 있어요', 10000000),
    ('emergency_reserve_krw', '240만원은 비상금으로 남길게요', 2400000),
    ('monthly_net_income_krw', '세전 월급은 273만원이에요', None),
    ('term_months', '회사 다닌 지 2년 됐어요', None),
    ('term_months', '기간은 2년 이상이에요', None),
    ('monthly_living_expenses_krw', '생활비는 한 달에 90만원 정도 들어요', None),
])
def test_answer_only_the_matching_pending_field(field, text, expected):
    pending = [{'id': 'q', 'fields': [field], 'target': 'profile', 'status': 'pending', 'question': field}]
    done, partial = resolve_questions(pending, {}, text, 't')
    assert done == ({} if expected is None else {'q': {field: expected}})
    assert not partial
