"""Follow-up turns through the real intake, planner, dispatch and calculation.

Only the LLM selections, the catalog search and the profile store are replaced.
"""
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from agent.consultation.branch_answers import named_branch_answers
from agent.graph.execution_policy import ExecutionBudget
from agent.graph.workflow import build_workflow
from agent.node_agents.final_advice_agent.testing.fixtures import ReplayModel
from agent.node_agents.fund_agent.fund_agent_main import build_finance_bindings
from agent.supervisor import Supervisor
from agent.supervisor.planning.tasks.registry import MAX_USER_INPUTS, REGISTRY
from api.chat import ChatRequest, _questions
from api.consultation_followup_final import commit_turn, prepare_turn
from api.consultation_sessions import ConsultationSessions
from tests.test_prepared_template_routes import _hit, no_model
from tests.test_profile_graph_bridge import bind
from tests.test_template_scoped_inputs import choose, profile

SAVING = {'contract_name': '푸른 정기적금', 'contract_term_months': '24개월', 'contract_elapsed_months': '12개월',
          'contract_principal_krw': '360만원', 'contract_monthly_krw': '30만원', 'contract_rate_pct': '4.2',
          'horizon_months': '12개월'}


class FundModel:
    """Calls one tool; amounts may only point at what the task delivered."""

    def __init__(self, tool=None, arguments=None, seen=None, from_answers=None):
        self.from_answers = from_answers or {}
        self.tool, self.arguments, self.seen = tool, arguments or {}, seen if seen is not None else []

    def bind_tools(self, tools, tool_choice=None):
        return self

    def invoke(self, messages, config=None):
        payload = json.loads(messages[1][1])
        self.seen.append(payload)
        answered = {field: {'ref': f'extra_answers.{qid}.{field}'}
                    for qid, row in (payload.get('extra_answers') or {}).items() for field in row}
        arguments = {**self.arguments, **{name: answered[field] for name, field in self.from_answers.items()
                                          if field in answered}}
        calls = [] if self.tool is None else [{'name': self.tool, 'args': {'arguments': arguments, 'alias': 'result'}}]
        return SimpleNamespace(tool_calls=calls, invalid_tool_calls=[])


def converse(template, question, answer, *, model=None, turns=3, advice=None):
    """answer(questions) -> (message, form answers) for each waiting turn."""
    owner, results = uuid4(), []

    def retrieve(request):
        spec = request['search_spec']
        if spec['mode'] == 'facts':
            return {'outcome': 'no_match', 'hits': [], 'facts': [], 'warnings': []}
        kind = spec['product_types'][0]
        return {'outcome': 'found', 'hits': [_hit(kind, 3.0, 'S') if kind == 'savings' else _hit(kind, 3.0)],
                'facts': [], 'warnings': []}

    agents = build_finance_bindings(
        model=model or FundModel(), product_searcher=retrieve,
        product_selector=lambda c: {'mode': 'recommendations', 'needed_fields': [], 'selected': [
            {'source_id': h['source_id'], 'reason': '조건 확인'} for h in c['hits']]})

    def supervisor(config):
        ports, *_ = bind(state, owner=owner, agent=profile(owner))
        return Supervisor(no_model, ports, adaptive=True, semantic_enabled=True, strict_runtime=True,
                          semantic_selector=lambda turn, catalog: choose(
                              (template(turn.question) if callable(template) else template, turn.question))(turn, catalog),
                          budget=ExecutionBudget(seconds=60, max_calls=20))

    graph = build_workflow(configured_supervisor_factory=supervisor, agents=agents, complete=True,
                           fixed_plan_retries=True, advice_model=advice or ReplayModel())
    with ConsultationSessions().checkout('followup') as session:
        state, _ = prepare_turn(session, question)
        for _ in range(turns):
            result = graph.invoke(state, {'recursion_limit': 128, 'configurable': {
                'execution_budget': ExecutionBudget(seconds=120, max_calls=20)}})
            results.append(result)
            report = result['workflow_report']
            if report['status'] != 'waiting_for_user' or len(results) == turns:
                break
            commit_turn(session, question, result, report['response'])
            pending = [q for q in result['pending_input'] if q['status'] == 'pending']
            message, form = answer(pending)
            state, _ = prepare_turn(session, message, answers=form, clarification_reply=True)
            # The API asks for what is left before it runs the graph again.
            assert not any(q['status'] == 'pending' for q in state['pending_input'])
    return results


def form(values):
    return lambda pending: ('추가 답변입니다.', {
        q['id']: {f: values[f] for f in q['fields'] if f in values} for q in pending})


def status(result):
    return result['workflow_report']['status']


def calculations(result):
    return {c['alias']: c['data'] for out in result['agent_results'].values()
            for c in out['data'].get('calculations', []) if c['status'] == 'completed'}


# --- a scoped template continues after its own questions -----------------

def test_contract_comparison_runs_from_form_answers():
    results = converse('contract_switch', '기존 적금을 유지할지 해지하고 갈아탈지 비교해줘.', form(SAVING))
    assert status(results[0]) == 'waiting_for_user' and status(results[-1]) in ('completed', 'partial')
    found = calculations(results[-1])
    assert found['keep_assumed_maturity']['principal_krw'] == 7_200_000
    assert {t['scenario_id'] for t in results[-1]['execution_plan']['tasks']} == {'keep', 'switch'}


def test_contradicting_contract_terms_are_restated_once_and_then_calculated():
    stated = ('지금 푸른 정기적금에 매달 30만 원씩 1년 동안 납입해서 원금 {}만 원을 모았어요. 원래 2년짜리 적금이고, '
              '가입 당시 약정금리는 연 4.2%였어요. 기존 적금을 유지하는 게 좋을까요, 해지하고 옮기는 게 유리할까요? '
              '1년 뒤 기준으로 총자산을 비교해 주세요.')
    asked = []

    def reply(pending):
        asked.append([f for q in pending for f in q['fields']])
        return (stated.format(360), None) if asked[-1] == ['intended_subject'] else form(SAVING)(pending)

    results = converse('contract_switch', stated.format(400), reply, turns=4)
    assert asked.count(['intended_subject']) == 1
    assert status(results[-1]) in ('completed', 'partial')
    assert calculations(results[-1])['keep_assumed_maturity']['principal_krw'] == 7_200_000


def test_goal_plan_keeps_each_goal_after_a_budget_answer():
    question = '1년 뒤 여행자금 300만원, 2년 뒤 독립자금 2,000만원을 모으고 싶어. 목표별 저축 계획을 세워줘. 모아둔 돈은 없어.'
    results = converse('multi_goal_planning', question, form({'monthly_budget_krw': '100만원'}))
    assert status(results[-1]) in ('completed', 'partial')
    goals = {row['target_amount_krw'] for out in results[-1]['agent_results'].values()
             for row in out['data'].get('roadmap', [])}
    assert goals == {3_000_000, 20_000_000}


@pytest.mark.parametrize(('template', 'question'), [
    ('deposit_switch', '기존 정기예금을 유지할지 해지 후 다시 예치할지 비교해줘.'),
    ('policy_switch', '기존 적금을 정책금융상품으로 전환할지 비교해줘.'),
    ('contract_maturity', '기존 정기예금 만기 후 재운용할 방법 알려줘.'),
])
def test_unsupported_comparison_says_so_before_asking_for_amounts(template, question):
    first = converse(template, question, None, turns=1)[0]
    pending = [q for q in first['pending_input'] if q['status'] == 'pending']
    assert status(first) == 'waiting_for_user' and [q['fields'] for q in pending] == [['intended_subject']]
    assert '아직 계산해 드리지 못해요' in pending[0]['question'] and REGISTRY[template].title in pending[0]['question']


# --- answers reach the branch that needs them ----------------------------

def test_common_form_answers_reach_every_branch_calculation():
    seen = []
    model = FundModel('calculate_savings_principal', {
        'monthly_contribution_krw': {'quote': '400000원'}, 'term_months': {'quote': '12개월'}}, seen)
    results = converse('debt_vs_savings', '여윳돈을 적금에 넣을지 대출을 더 갚을지 비교해줘.',
                       form({'monthly_budget_krw': '40만원', 'horizon_months': '12개월'}), model=model)
    assert status(results[-1]) in ('completed', 'partial')
    assert {p['scenario_id'] for p in seen} == {'baseline', 'alternative'}
    assert all('월 여유자금 400000원' in p['objective'] and '400000원' in p['source_quotes'] for p in seen)
    assert {c['principal_krw'] for c in calculations(results[-1]).values()} == {4_800_000}


def test_branch_questions_name_their_strategy_and_accept_named_answers():
    seen = []
    model = FundModel('calculate_funding_gap', {'target_amount_krw': {'quote': '300만원'}}, seen,
                      {'available_assets_krw': 'financial_profile.available_assets_krw'})
    question = '급하게 300만원이 필요해. 현금을 쓸지 적금을 해지할지 비교해줘.'
    replies = []

    def reply(pending):
        replies.append(pending)
        return '가용 현금 사용은 100만원, 기존 계약 해지 등 자금 마련은 250만원이에요.', None

    results = converse('liquidity_crisis', question, reply, model=model, turns=2)
    labels = {'baseline': '가용 현금 사용', 'alternative': '기존 계약 해지 등 자금 마련'}
    asked = [q for q in replies[0] if q['fields'] == ['financial_profile.available_assets_krw']]
    assert {q['scenario_id'] for q in asked} == set(labels)
    assert all(labels[q['scenario_id']] in q['question'] and '지금 사용할 수 있는 자산' in q['question'] for q in asked)
    assert {row['scenario_label'] for row in _questions(results[0])} >= set(labels.values())
    answers = {q['scenario_id']: q['answers'] for q in results[1]['pending_input']
               if q['fields'] == ['financial_profile.available_assets_krw']}
    assert {sid: next(iter(row.values())) for sid, row in answers.items()} == {
        'baseline': 1_000_000, 'alternative': 2_500_000}
    assert {c['scenario_id']: c['data']['calculations'][0]['data']['funding_gap_krw']
            for c in results[1]['agent_results'].values()} == {'baseline': 2_000_000, 'alternative': 500_000}


def test_missing_loan_terms_are_asked_with_choices_and_used():
    model = FundModel('calculate_loan_schedule', {
        'principal_krw': {'quote': '1,000만원'}, 'annual_rate_pct': {'quote': '5%'}, 'term_months': {'quote': '12개월'}},
        from_answers={'repayment_method': 'repayment_method', 'rate_kind': 'rate_kind'})
    specs = []

    def reply(pending):
        specs.extend(spec for row in _questions({'pending_input': pending}) for spec in row['field_specs'])
        return '추가 답변입니다.', {q['id']: {f: {'repayment_method': '만기일시', 'rate_kind': '고정금리', 'horizon_months': '12개월'}[f]
                                         for f in q['fields']} for q in pending}

    results = converse('loan_repayment', '남은 대출 원금 1,000만원, 약정금리 연 5%인데 여유자금 300만원으로 조기상환할지 12개월 비교해줘.',
                       reply, model=model)
    asked = {spec['key']: spec for spec in specs}
    assert {c['label'] for c in asked['repayment_method']['choices']} == {'원리금균등상환', '원금균등상환', '만기일시상환'}
    assert {c['value'] for c in asked['rate_kind']['choices']} == {'fixed', 'variable_assumed'}
    assert status(results[-1]) in ('completed', 'partial')
    assert {c['total_interest_krw'] for c in calculations(results[-1]).values()} == {500_004}


SCENARIOS = {'scenarios': [{'id': 'a', 'label': '소액 저축'}, {'id': 'b', 'label': '고액 저축'}]}
ROWS = [{'id': 'qa', 'fields': ['monthly_contribution_krw'], 'scenario_id': 'a'},
        {'id': 'qb', 'fields': ['monthly_contribution_krw'], 'scenario_id': 'b'},
        {'id': 'qt', 'fields': ['contribution_timing'], 'scenario_id': 'b'}]


@pytest.mark.parametrize(('text', 'expected'), [
    ('소액 저축은 11만 원, 고액 저축은 33만 원이고 월말', {'qa': 110000, 'qb': 330000, 'qt': 'end'}),
    ('고액 저축: 월말', {'qt': 'end'}),
    ('둘 다 11만 원', {}),
    ('소액 저축은 격주로 통장에 10만원씩, 고액 저축은 매달 25만원', {'qb': 250000}),
    ('소액 저축은 약 10만원, 고액 저축은 10만원', {'qb': 100000}),
    ('소액 저축은 3천5백만원, 고액 저축은 - 10만원', {}),
    ('소액 저축은 11만 원 아니면 12만 원', {}),
    ('소액 저축은 11만 원, 소액 저축은 12만 원', {}),
    ('소액 저축은 11만 원 말고 다른 금액', {}),
])
def test_only_a_named_unambiguous_value_belongs_to_a_branch(text, expected):
    found = named_branch_answers(ROWS, SCENARIOS, text)
    assert {qid: value for (qid, _), (value, _) in found.items()} == expected


def test_branch_period_bound_keeps_only_exact_sibling_values():
    rows = ROWS + [{'id': 'term', 'fields': ['term_months'], 'scenario_id': 'a'}]
    found = named_branch_answers(rows, SCENARIOS, '소액 저축은 월 12만원, 기간은 2년 이상. 고액 저축은 월 12만원')
    assert {qid: value for (qid, _), (value, _) in found.items()} == {'qa': 120000, 'qb': 120000}


def test_timing_reply_is_not_broadcast_to_other_branches():
    from agent.consultation.context import resolve_questions
    rows = [{'id': f'q{sid}', 'question': '납입 시점', 'fields': ['contribution_timing'], 'target': f'calc_{sid}',
             'scenario_id': sid, 'status': 'pending'} for sid in 'ab']
    done, _ = resolve_questions(rows, {'facts': {}}, '소액 저축: 월말', 't2', scenario_state=SCENARIOS)
    assert done == {'qa': {'contribution_timing': 'end'}}
    assert resolve_questions(rows, {'facts': {}}, '월말', 't2', scenario_state=SCENARIOS)[0] == {}


# --- the form itself -----------------------------------------------------

def test_every_input_a_template_can_ask_for_has_a_korean_name():
    from agent.candidates.partial_fund import FUND_USER_FIELDS
    from agent.consultation.context import field_info
    from agent.supervisor.services.profile_fields import READ_FIELDS
    fields = {r.field for t in REGISTRY.values() for r in t.requirements if r.source != 'catalog'}
    unnamed = [f for f in fields | FUND_USER_FIELDS | set(READ_FIELDS)
               if not any('가' <= ch <= '힣' for ch in field_info(f)[0])]
    assert unnamed == []


def test_one_request_can_answer_every_question_of_the_largest_template():
    answers = {f'ask_{i}': {'x': 1} for i in range(MAX_USER_INPUTS)}
    assert MAX_USER_INPUTS >= 13 and len(ChatRequest(message='답변', answers=answers).answers) == MAX_USER_INPUTS
    with pytest.raises(ValueError):
        ChatRequest(message='답변', answers={**answers, 'more': {'x': 1}})


@pytest.mark.parametrize("text, expected", [
    ("월급 약 300만원, 적금 월 20만원", {"monthly_contribution_krw": 200000}),
    ("월 20~30만원, 기간은 2년", {"term_months": 24}),
    ("월 30만원에서 20만원으로 바꿨어", {"monthly_contribution_krw": 200000}),
    ("20만원 말고 30만원으로, 기간 2년", {"monthly_contribution_krw": 300000, "term_months": 24}),
    ("월 10만원 더", {}),
    ("월급은 매달 300만원", {}),
    ("생활비 월 20만원", {}),
    ("월 20만원에서 30만원으로 바꾸지 마", {}),
    ("격주로 통장에 10만원씩", {}),
])
def test_partial_guided_savings_reply(text, expected):
    from agent.consultation.clarification import resolve_intake
    q = {"id": "q", "fields": ["monthly_contribution_krw", "term_months"],
         "target": "supervisor", "status": "pending", "question": "납입액과 기간"}
    context = {"guided_kind": "savings", "facts": {}}
    done, partial = resolve_intake([q], context, text, "t")
    assert (done or partial).get("q", {}) == expected
    assert {k: v["value"] for k, v in context["facts"].items()} == expected
