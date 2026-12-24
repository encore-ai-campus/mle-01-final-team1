"""A minimum term ("3년 이상") answers the question once and stays a minimum downstream."""

import pytest

from agent.consultation.amounts import parse_savings_reply, parse_term_condition, term_operator
from agent.consultation.clarification import answered_values
from agent.consultation.context import collect_context, guided_plan, guided_questions, resolve_questions, values
from agent.consultation.recovery import candidate_maturity_call
from agent.node_agents.search.neo4j_searcher import product_hit
from agent.node_agents.search.validation import filter_and_order
from agent.contracts.search_spec import normalize_spec
from agent.supervisor.engine.nodes.template_gate import direct_decision

QUESTION = '월에 30씩 넣을 만한 적금을 추천해줘'


def reply(text, *, first=QUESTION, explicit=None):
    before = collect_context(None, first, 't1', first=True)
    pending = [dict(row, id=f'q{i}', status='pending', scenario_id=None)
               for i, row in enumerate(guided_questions(before['guided_kind'], before))]
    context = collect_context(before, text, 't2', resume=True)
    done, partial = resolve_questions(pending, context, text, 't2', explicit)
    return context, done, partial


def term_filter(decision):
    product = next(t for t in decision['execution_plan']['tasks'] if t['agent'] == 'product')
    return next(f for f in product['search_spec']['filters'] if f['field'] == 'term_months')


@pytest.mark.parametrize('text', [
    '30만원씩 3년 이상', '월 30만원 3년 이상', '30만원, 36개월 이상', '30만원씩 최소 3년', '3년 이상 매달 30만원씩',
    '매달 30만원씩 3년 이상 넣을게요.', '매달 30만원씩 최소 3년 동안 저축할게요',
])
def test_minimum_term_completes_intake_and_searches_at_least_that_term(text):
    context, done, partial = reply(text)
    assert len(done) == 2 and partial == {}
    assert values(context) == {'monthly_contribution_krw': 300_000, 'term_months': 36}
    assert term_filter(guided_plan('savings', context)) == {'field': 'term_months', 'op': 'gte', 'value': 36}
    source = {'phase': 'planning', 'consultation_id': 'c', 'turn_id': 't2', 'consultation_context': context}
    decision = direct_decision('saving_recommendation', QUESTION, source, simple_proven=True)
    assert term_filter(decision) == {'field': 'term_months', 'op': 'gte', 'value': 36}


def test_exact_term_keeps_exact_search():
    context, done, _ = reply('30만원씩 3년')
    assert len(done) == 2
    assert term_filter(guided_plan('savings', context))['op'] == 'eq'


@pytest.mark.parametrize('text,field,value', [
    ('30만원', 'monthly_contribution_krw', 300_000),
    ('30만원씩 2년에서 3년', 'monthly_contribution_krw', 300_000),
    ('30만원씩 3년 이하', 'monthly_contribution_krw', 300_000),
    ('30만원씩, 기간은 아직 모르겠어요', 'monthly_contribution_krw', 300_000),
    ('3년 이상', 'term_months', 36),
])
def test_one_readable_value_is_kept_and_only_the_other_is_asked_again(text, field, value):
    context, done, _ = reply(text)
    assert values(context) == {field: value}
    assert list(done.values()) == [{field: value}]
    assert {f for q in guided_questions('savings', context) for f in q['fields']} == (
        {'monthly_contribution_krw', 'term_months'} - {field})


@pytest.mark.parametrize('text', [
    '월급 300만원이에요', '30만원 말고 50만원씩 3년 이상', '30만원씩 3년 넣은 적금이 있어요',
    '친구는 30만원씩 3년 이상', '30만원이나 50만원씩 3년 이상', '30만원 이상씩 3년',
])
def test_unrelated_or_ambiguous_numbers_are_not_taken(text):
    assert parse_savings_reply(text) == {}
    assert reply(text)[1] == {}


def test_form_field_accepts_minimum_and_does_not_lose_the_bound_of_the_sentence():
    form = {'q0': {'monthly_contribution_krw': '30만원'}, 'q1': {'term_months': '3년 이상'}}
    context, done, _ = reply('추가 질문에 대한 답변입니다.', explicit=form)
    assert len(done) == 2 and term_operator(context['facts']['term_months']) == 'gte'
    context, _, _ = reply('30만원씩 3년 이상', explicit={'q1': {'term_months': '36'}})
    assert term_operator(context['facts']['term_months']) == 'gte'


def test_deposit_term_accepts_minimum_but_never_guesses_which_amount():
    first = '취업하고 조금씩 모아서 1000만 원 정도가 생겼어요. 당분간 쓸 계획은 없는데 예금에 넣는 게 좋을까요?'
    context, done, _ = reply('1년 이상', first=first)
    assert list(done.values()) == [{'term_months': 12}]
    assert term_operator(context['facts']['term_months']) == 'gte'
    assert reply('300만원 1년 이상', first=first)[1] == {}


def test_term_condition_reads_only_one_complete_expression():
    assert parse_term_condition('최소 1년 6개월') == (18, 'gte')
    assert parse_term_condition('3년') == (36, 'eq')
    assert parse_term_condition('3년 이하') is None
    assert term_operator({'value': 24, 'quote': '3년 이상'}) == 'eq'
    assert term_operator(None) == 'eq'


def test_repeated_unreadable_reply_is_not_reported_as_accepted():
    pending = [{'id': 'a', 'status': 'resolved', 'answers': {'x': 1}}, {'id': 'b', 'status': 'pending'}]
    assert answered_values(pending, {'b': {'y': 2}}) == {('a', 'x'): 1, ('b', 'y'): 2}


def _hit(pid, *options):
    return {**product_hit({
        'id': pid, 'name': pid, 'kind': 'savings', 'institution_id': 'bank',
        'disclosure': {'disclosure_id': pid + ':202610', 'disclosure_month': '202610',
                       'disclosure_start_date': '2026-10-01', 'disclosure_end_date_status': 'not_provided'},
        'options': [{'rate_option_id': f'{pid}-{term}', 'term_months': term, 'base_rate': rate,
                     'base_rate_basis': 'advertised_base_rate'} for term, rate in options],
    }, '2026-10-31'), 'eligibility': {'status': 'needs_check'}}


def test_search_engine_keeps_longer_options_and_drops_shorter_ones():
    context, _, _ = reply('30만원씩 3년 이상')
    spec = normalize_spec('product', {'mode': 'recommendations', 'product_types': ['savings'],
                                      'filters': [term_filter(guided_plan('savings', context))]})
    ordered, _, excluded = filter_and_order(
        [_hit('short', (12, 9.0), (24, 8.0)), _hit('exact', (24, 9.0), (36, 3.0)), _hit('long', (60, 4.0))], spec, 'product')
    assert {h['selected_rate_option_id'] for h in ordered} == {'exact-36', 'long-60'}
    assert excluded == 1


@pytest.mark.parametrize('quote,restated', [('3년 이상', False), ('3년', True)])
def test_candidate_maturity_uses_the_option_term_for_a_minimum(quote, restated):
    scope = {'source_task_id': 's', 'source_run_id': 'r', 'candidate_id': 'c', 'rate_option_id': 'o'}
    facts = {'monthly_contribution_krw': {'value': 300_000, 'quote': '30만원', 'source': 'user_reported', 'source_turn_id': 't'},
             'term_months': {'value': 36, 'quote': quote, 'source': 'user_reported', 'source_turn_id': 't'}}
    request = {'plan_revision': 1, 'candidate_scope': {**scope, 'plan_revision': 1}, 'consultation_inputs': facts,
               'source_quotes': [f'30만원씩 {quote}']}
    entry = {'current_search': True, 'source_task_id': 's', 'source_run_id': 'r',
             'candidate': {'candidate_id': 'c', 'product_type': 'savings', 'selected_rate_option_id': 'o'}}
    (call,) = candidate_maturity_call(request, {'s/r/c': entry})
    assert ('term_months' in call['arguments']['candidate_terms']) is restated
