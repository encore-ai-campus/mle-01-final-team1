from uuid import uuid4

import pytest

from agent.consultation.context import collect_context, guided_plan, guided_questions, resolve_questions, values
from agent.consultation.scope import update_context
from agent.graph.execution_policy import ExecutionBudget
from agent.supervisor.supervisor_main import Supervisor
from api.consultation_followup_final import prepare_turn, commit_turn
from api.consultation_sessions import ConsultationSessions
from tests.test_prepared_template_routes import no_model
from tests.test_profile_graph_bridge import bind
from tests.test_template_scoped_inputs import choose, profile
from tests.test_search_agent_stability import FakeNeo4j, product, fixed_agent, build_financial_product_agent, payload

QUESTION = '저한테 맞는 적금 추천해줘'
MONTHLY = 'monthly_contribution_krw'
TERM = 'term_months'


def intake(text, form=None):
    ctx = collect_context(None, QUESTION, 't1', first=True)
    pending = [dict(q, id=q['fields'][0], status='pending') for q in guided_questions('savings', ctx)]
    ctx = collect_context(ctx, text, 't2', resume=True)
    done, _ = resolve_questions(pending, ctx, text, 't2', explicit=form)
    return ctx, done


@pytest.mark.parametrize('text,form,op', [
    ('30만원씩 3년 이상', None, 'gte'),
    ('30만원씩 최소 3년', None, 'gte'),
    ('30만원씩 3년', None, 'eq'),
    ('추가 답변', {MONTHLY: {MONTHLY: '30만원'}, TERM: {TERM: '3년 이상'}}, 'gte'),
    ('추가 답변', {MONTHLY: {MONTHLY: '30만원'}, TERM: {TERM: '3년'}}, 'eq'),
])
def test_savings_bounds(text, form, op):
    ctx, done = intake(text, form)
    assert set(done) == {TERM, MONTHLY}
    assert values(ctx) == {TERM: 36, MONTHLY: 300000}
    tasks = guided_plan('savings', ctx)['execution_plan']['tasks']
    assert tasks[0]['search_spec']['filters'] == [{'field': TERM, 'op': op, 'value': 36}]
    assert any(t['task_id'] == 'guided_principal' for t in tasks) == (op == 'eq')


def test_unresolved_term_keeps_amount():
    ctx, done = intake('30만원씩 3년 정도')
    assert done == {MONTHLY: {MONTHLY: 300000}}
    assert values(ctx) == {MONTHLY: 300000}


def test_product_options_keep_longer_terms():
    ctx, _ = intake('30만원씩 3년 이상')
    db = FakeNeo4j([product(str(term), term=term) for term in (24, 36, 48)])
    spec = guided_plan('savings', ctx)['execution_plan']['tasks'][0]['search_spec']
    request = payload('product', spec)
    request['consultation_inputs'] = ctx['facts']
    out = fixed_agent(build_financial_product_agent, db).invoke(request)
    assert {c['selected_rate_option_id'] for c in out['data']['candidates']} == {'36:36', '48:48'}, out


@pytest.mark.parametrize('mode', ['natural', 'form', 'partial'])
def test_session_resume_strict_savings(mode):
    owner = uuid4()
    agent = profile(owner)
    def run(state, text):
        state['consultation_context'] = update_context(state, text)
        ports, *_ = bind(state, owner=owner, agent=agent)
        sup = Supervisor(no_model, ports, adaptive=True, semantic_selector=choose(('saving_recommendation', QUESTION)),
                         semantic_enabled=True, strict_runtime=True, budget=ExecutionBudget(seconds=60, max_calls=20))
        return sup.run(state, use_graph=False)

    with ConsultationSessions().checkout('test') as session:
        state, _ = prepare_turn(session, QUESTION)
        first = run(state, QUESTION)
        assert first.next_node == 'ask_user', first
        state.update(first.update)
        state['phase'] = 'waiting_for_user'
        commit_turn(session, QUESTION, state, {'answer': '희망 조건을 알려주세요.'})
        if mode == 'partial':
            reply = '30만원씩 3년 정도'
            waiting, saved = prepare_turn(session, reply, clarification_reply=True)
            assert [q['fields'] for q in waiting['pending_input'] if q['status'] == 'pending'] == [[TERM]]
            waiting['workflow_report'] = {'status': 'waiting_for_user', 'intake_only': True}
            commit_turn(session, reply, waiting, {'answer': '기간을 알려주세요.'}, partial_answers=saved,
                        clarification_reply=True)
        text = {'form': '추가 답변', 'partial': '최소 3년', 'natural': '30만원씩 3년 이상'}[mode]
        answers = None
        if mode == 'form':
            raw = {MONTHLY: '30만원', TERM: '3년 이상'}
            answers = {q['id']: {f: raw[f] for f in q['fields']} for q in state['pending_input']}
        resumed, partial = prepare_turn(session, text, answers=answers, clarification_reply=True)
        assert not partial and all(q['status'] == 'resolved' for q in resumed['pending_input']), resumed['pending_input']
        second = run(resumed, text)
        assert second.next_node == 'plan_validator', second
        tasks = second.update['execution_plan']['tasks']
        assert tasks[0]['search_spec']['filters'] == [{'field': TERM, 'op': 'gte', 'value': 36}]
        assert len(tasks) == 2


@pytest.mark.parametrize('months,principal', [(36, 10800000), (48, 14400000)])
def test_fund_maturity_uses_disclosed_option(months, principal):
    from agent.node_agents.fund_agent.inputs.adapters import candidate_terms
    from agent.node_agents.fund_agent.tools.deposits import calculate_savings_maturity
    option = {'rate_option_id': 'opt', 'term_months': months, 'base_rate': 4,
              'saving_type': 'fixed', 'rate_type': 'simple'}
    entry = {'source_task_id': 'product', 'source_run_id': 'run',
             'candidate': {'candidate_id': 's', 'product_type': 'savings', 'rate_options': [option]}}
    args, _ = candidate_terms(entry, kind='savings', rate_option_id='opt', monthly_contribution_krw=300000,
                              contribution_timing='end')
    result = calculate_savings_maturity(args)
    assert result['principal_krw'] == principal
    assert result['gross_maturity_krw'] == principal + 500 * months * (months - 1)


def test_bound_is_not_an_exact_period_for_principal_calculation():
    ctx = {'facts': {}, 'profile_preparation': {'route': {'selections': [{'template_id': 'savings_principal'}]}}}
    pending = [{'id': 't', 'fields': [TERM], 'status': 'pending', 'question': '기간', 'target': 'supervisor'}]
    assert resolve_questions(pending, ctx, '3년 이상', 't2') == ({}, {})


@pytest.mark.parametrize('reply', ['30만원씩 기간은 미정', '30만원씩 3년~5년', '30만원씩 3년 이하'])
def test_open_or_ranged_term_does_not_discard_monthly_amount(reply):
    ctx, done = intake(reply)
    assert done == {MONTHLY: {MONTHLY: 300000}}
    assert values(ctx) == {MONTHLY: 300000}


def test_invalid_separate_term_preserves_amount():
    ctx, done = intake('추가 답변', {MONTHLY: {MONTHLY: '30만원'}, TERM: {TERM: '모름'}})
    assert done == {MONTHLY: {MONTHLY: 300000}}
    assert values(ctx) == {MONTHLY: 300000}
