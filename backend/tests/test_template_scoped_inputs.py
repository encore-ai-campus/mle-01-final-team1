"""Two independent recommendations in one question keep their own inputs.

Real Profile wire adapters, Supervisor, LangGraph, Search engine and Fund tools.
Only the Profile database, the catalogue rows and the model replies are fixed.
"""
from copy import deepcopy
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from agent.consultation.scope import update_context
from agent.consultation.template_inputs import KEY, bound_facts
from agent.graph.workflow import build_workflow
from agent.node_agents.final_advice_agent.testing.fixtures import ReplayModel
from agent.node_agents.fund_agent.fund_agent_main import build_fund_binding
from agent.node_agents.search.bindings import build_search_bindings
from agent.node_agents.search.neo4j_searcher import product_hit
from agent.supervisor.engine.contracts import SupervisorContractError
from agent.supervisor.engine.semantic_contracts import Route, Selection
from agent.supervisor.testing.regression.test_template_runtime import no_llm
from api.consultation_followup_final import commit_turn, prepare_turn
from api.consultation_sessions import ConsultationSessions
from tests.test_profile_graph_bridge import OfflineProfile, bind, supervisor
from tests.test_replan_budget import AS_OF

SAVING, DEPOSIT = 'saving_recommendation', 'deposit_allocation'
SAVING_QUOTE = '월 25만원으로 12개월 적금 추천과'
DEPOSIT_QUOTE = '별도 현금 700만원 중 비상금 200만원을 뺀 6개월 예금 추천을 모두 받고 싶어.'
QUESTION = SAVING_QUOTE + ' ' + DEPOSIT_QUOTE


def choose(*pairs):
    def select(turn, catalog):
        return Route('template', tuple(Selection(tid, quote, catalog[tid].title) for tid, quote in pairs))
    return select


BOTH = choose((SAVING, SAVING_QUOTE), (DEPOSIT, DEPOSIT_QUOTE))


def profile(owner, *quotes):
    """The scoped extraction model may only point at an expression of the question."""
    agent = OfflineProfile(owner)
    agent.scoped_model = lambda request: {'assignments': [
        {'id': slot['id'], 'quote': quote} for slot in request['slots']
        for quote in quotes if quote in slot['expressions']]}
    return agent


def plan_for(question, select, *quotes):
    with ConsultationSessions().checkout('scoped') as session:
        state, _ = prepare_turn(session, question)
    owner = uuid4()
    ports, *_ = bind(state, owner=owner, agent=profile(owner, *quotes))
    return supervisor(ports, select).run(state, use_graph=False)


def stored(update):
    record = update['consultation_context'][KEY]
    return {scope.split(':')[1]: {k: v['value'] for k, v in entry['facts'].items()}
            for scope, entry in record['scopes'].items()}


EXPECTED = {
    SAVING: {'monthly_contribution_krw': 250000, 'term_months': 12},
    DEPOSIT: {'deposit_total_krw': 7000000, 'emergency_reserve_krw': 2000000,
              'deposit_principal_krw': 5000000, 'term_months': 6},
}


def test_numeric_source_is_bound_to_turn_and_scope():
    from agent.supervisor.context.profile.profile_contract import numeric_source_span
    from agent.supervisor.engine.semantic_contracts import ContractError

    text = '적금에 20만원, 예금에 20만원'
    scope = 'template:' + SAVING
    req = {'turn_id': 't2', 'objectives': [{'scope': scope, 'quote': '적금에 20만원'}]}
    row = {'scope': scope, 'field': 'monthly_contribution_krw', 'source_ref': 't2',
           'value': 200000, 'quote': '20만원'}
    assert numeric_source_span(req, row, text) == (4, 8)
    for span in ([13, 17], [4, 7], [True, 8], "4:8"):
        with pytest.raises(ContractError):
            numeric_source_span(req, dict(row, source_span=span), text)
    for bad in [dict(row, source_ref='t1'), dict(row, value=300000)]:
        with pytest.raises(ContractError):
            numeric_source_span(req, bad, text)
    with pytest.raises(ContractError):
        numeric_source_span(req, row, '적금에 120만원')
    with pytest.raises(ContractError):
        numeric_source_span(req, dict(row, quote='30만원', value=300000), '적금에 20만원, 예금에 30만원')


def test_equal_amount_and_term_are_owned_independently():
    saving = '매달 25만원씩 12개월 적금 추천과'
    deposit = '별도 현금 700만원 중 비상금 25만원을 뺀 12개월 예금 추천을 모두 받고 싶어.'
    update = plan_for(saving + ' ' + deposit, choose((SAVING, saving), (DEPOSIT, deposit))).update
    facts = stored(update)
    assert facts[SAVING] == {'monthly_contribution_krw': 250000, 'term_months': 12}
    assert facts[DEPOSIT] == {'deposit_total_krw': 7000000, 'emergency_reserve_krw': 250000,
                              'deposit_principal_krw': 6750000, 'term_months': 12}
    for task in update['execution_plan']['tasks']:
        owner = SAVING if task['task_id'].startswith(SAVING) else DEPOSIT
        bound = bound_facts(update['consultation_context'], task)
        assert {key: row['value'] for key, row in bound.items()} == facts[owner]


def test_each_task_is_bound_to_its_own_inputs():
    update = plan_for(QUESTION, BOTH).update
    context = update['consultation_context']
    assert stored(update) == EXPECTED
    assert 'term_months' not in context['facts']
    tasks = update['execution_plan']['tasks']
    assert {t['task_id'] for t in tasks} == set(context[KEY]['tasks'])
    for task in tasks:
        tid = SAVING if task['task_id'].startswith(SAVING) else DEPOSIT
        assert {k: v['value'] for k, v in bound_facts(context, task).items()} == EXPECTED[tid]
    # An unbound task is given nothing rather than every template's amounts.
    assert bound_facts(context, {'task_id': 'unknown'}) == {}


class Fund:
    """Chooses the calculation from the inputs it was actually given."""

    def bind_tools(self, tools, tool_choice=None):
        return self

    def invoke(self, messages, config=None):
        facts = json.loads(messages[1][1])['consultation_inputs']
        name, fields = (('calculate_deposit_allocation', ('deposit_total_krw', 'emergency_reserve_krw'))
                        if 'deposit_total_krw' in facts else
                        ('calculate_savings_principal', ('monthly_contribution_krw', 'term_months')))
        arguments = {f: {'ref': f'consultation.{f}.value'} for f in fields}
        call = {'name': name, 'args': {'arguments': arguments, 'alias': 'principal'}}
        return SimpleNamespace(tool_calls=[call], invalid_tool_calls=[])


def catalogue_row(request):
    kind, = request['search_spec']['product_types']
    term, = [f['value'] for f in request['search_spec']['filters'] if f['field'] == 'term_months']
    pid = f'fss:{kind}:001'
    option = {'rate_option_id': f'{pid}:S:{term}' + (':S' if kind == 'savings' else ''), 'term_months': term,
              'base_rate': 3.0, 'max_rate': 4.0, 'base_rate_basis': 'advertised_base_rate',
              'rate_type': '단리', 'rate_type_code': 'S'}
    if kind == 'savings':
        option.update(saving_type='정액적립식', saving_type_code='S')
    return {'id': pid, 'name': f'청년{kind}', 'kind': kind, 'institution_id': 'bank', 'institution_name': '은행',
            'additional_note': '', 'options': [option],
            'disclosure': {'disclosure_id': pid + ':202612', 'disclosure_month': '202612',
                           'disclosure_start_date': '2026-12-01', 'disclosure_end_date': '2026-12-31'}}


def run_graph(question, select, *quotes):
    payloads = []

    def retrieve(request):
        return {'outcome': 'found', 'facts': [], 'warnings': [], 'hits': [product_hit(catalogue_row(request), AS_OF)]}

    def pick(context):
        return {'mode': 'recommendations', 'needed_fields': [],
                'selected': [{'source_id': h['source_id'], 'reason': '조건 부합'} for h in context['hits']]}

    agents = build_search_bindings(product_searcher=retrieve, policy_searcher=retrieve,
                                   product_selector=pick, policy_selector=pick)
    agents['fund'] = build_fund_binding(Fund())
    for name, binding in list(agents.items()):
        def record(payload, config=None, *, invoke=binding.invoke):
            payloads.append(deepcopy(payload))
            return invoke(payload, config)
        agents[name] = type(binding)(prepare=binding.prepare, invoke=record)

    with ConsultationSessions().checkout('scoped') as session:
        state, _ = prepare_turn(session, question)
    owner = uuid4()
    ports, *_ = bind(state, owner=owner, agent=profile(owner, *quotes))
    graph = build_workflow(supervisor_factory=lambda: supervisor(ports, select), agents=agents, complete=True,
                           fixed_plan_retries=True, advice_model=ReplayModel())
    return graph.invoke(state, config={'recursion_limit': 128}), payloads


def test_scoped_final_advice_rejects_cross_task_attribution_and_stale_context():
    from agent.node_agents.final_advice_agent.contracts import AdviceContractError
    from agent.node_agents.final_advice_agent.tools.input_conditions import collect_input_conditions, validate_input_usage
    from agent.node_agents.final_advice_agent.tools.result_resolver import resolve_state

    state, _ = run_graph(QUESTION, BOTH)
    state["consultation_context"][KEY]["scopes"]["template:" + SAVING]["facts"]["monthly_contribution_krw"].update(
        value=190000, quote="19만원")
    resolved = resolve_state(state)
    resolved.input_conditions = collect_input_conditions(resolved)
    # A stale request must not displace the 25만원 in the accepted calculation.
    assert not any(item["context"]["field"] == "monthly_contribution_krw"
                   and item["context"]["source"] == "user_question" for item in resolved.input_conditions.values())
    deposit_key = next(k for k, item in resolved.input_conditions.items()
                       if item["context"]["field"] == "deposit_total_krw")
    saving_metric = next(k for k, item in resolved.items.items() if item["kind"] == "M"
                         and item["payload"]["source_task_id"].startswith(SAVING))
    with pytest.raises(AdviceContractError, match="INPUT_SCOPE_MISMATCH"):
        validate_input_usage(resolved, f"[[{deposit_key}]] 기준 [[{saving_metric}]]", field="summary")
    state["consultation_context"][KEY]["consultation_id"] = "unrelated"
    assert not any(item["context"]["source"] == "user_question"
                   for item in collect_input_conditions(resolve_state(state)).values())


def test_question_runs_to_an_answer_without_mixing_amounts():
    result, payloads = run_graph(QUESTION, BOTH)
    single, _ = run_graph(SAVING_QUOTE, choose((SAVING, SAVING_QUOTE)))

    # The catalogue row states no eligibility, so even one recommendation is
    # reported as partial. Combining two must not lower the outcome further.
    assert result['workflow_report']['status'] == single['workflow_report']['status'] == 'partial'
    assert result['final_advice']['validation'] == 'passed'
    assert not result['workflow_report']['replans'] and not result['pending_input']
    tasks = result['execution_plan']['tasks']
    assert len(tasks) == len(payloads) == 6
    assert all(t['status'] == 'completed' for t in tasks)
    assert all(r['acceptance']['status'] == 'passed' for r in result['review_results'].values())

    inputs = {evidence['tool']: evidence['inputs'] for output in result['agent_results'].values()
              for evidence in (output['data'].get('calculation_evidence') or {}).values()}
    assert set(inputs) == {'calculate_savings_principal', 'calculate_savings_maturity',
                           'calculate_deposit_allocation', 'calculate_deposit_maturity'}
    saving, deposit = inputs['calculate_savings_maturity'], inputs['calculate_deposit_maturity']
    assert (saving['monthly_contribution_krw'], saving['term_months']) == (250000, 12)
    assert (deposit['principal_krw'], deposit['term_months']) == (5000000, 6)

    # No agent receives the other recommendation's numbers, not even as text.
    for payload in payloads:
        is_saving = 'monthly_contribution_krw' in payload['consultation_inputs']
        text = ' '.join([payload['user_query'], payload['objective'], *payload['source_quotes']])
        foreign = ('700만원', '200만원', '6개월') if is_saving else ('25만원', '12개월')
        assert not [value for value in foreign if value in text]


def converse(question, select, replies):
    """The real session continuation around the Supervisor, one reply per question."""
    owner, asked = uuid4(), []
    with ConsultationSessions().checkout('scoped') as session:
        reply = question
        for following in [*replies, None]:
            state, partial = prepare_turn(session, reply, clarification_reply=bool(asked))
            assert not partial
            context = update_context(state, reply)
            state = {**state, 'consultation_context': context}
            ports, *_ = bind(state, owner=owner, agent=profile(owner))
            out = supervisor(ports, select if not asked else no_llm).run(state, use_graph=False)
            result = {**state, **out.update}
            if out.next_node != 'ask_user':
                assert following is None
                return result, asked
            pending, = [q for q in result['pending_input'] if q['status'] == 'pending']
            asked.append((pending['question'], pending['fields']))
            assert following is not None, asked
            result.update(phase='waiting_for_user', workflow_report={'status': 'waiting_for_user'})
            commit_turn(session, reply, result, {'answer': pending['question']})
            reply = following


def test_missing_unshared_amount_is_asked_and_the_terms_survive():
    """Ask only for a genuinely missing amount and preserve both periods."""
    deposit = DEPOSIT_QUOTE.replace('현금 700만원 중', '자금 중')
    selection = choose((SAVING, SAVING_QUOTE), (DEPOSIT, deposit))
    result, asked = converse(SAVING_QUOTE + ' ' + deposit, selection, ['700만원'])
    assert [fields for _, fields in asked] == [['deposit_total_krw']]
    assert stored(result) == EXPECTED


@pytest.mark.parametrize('replies', [('12개월', '6개월'), ('12개월 동안 저축', '6개월 동안 예치')])
def test_a_shared_field_is_asked_once_per_recommendation(replies):
    first, second = '월 25만원 적금 추천', '보유자금 700만원 비상금 200만원 예금 추천'
    result, asked = converse(first + '. ' + second, choose((SAVING, first), (DEPOSIT, second)), replies)
    assert [fields for _, fields in asked] == [['term_months'], ['term_months']]
    assert '적금' in asked[0][0] and '예금' in asked[1][0]
    assert stored(result) == EXPECTED


@pytest.mark.parametrize('pairs', [
    # The router quoted one phrase for both purposes. Their own words still
    # separate the sentence into two parts, so each amount keeps one owner.
    ((SAVING, QUESTION), (DEPOSIT, QUESTION)),
    ((SAVING, QUESTION), (DEPOSIT, DEPOSIT_QUOTE)),
])
def test_one_quote_for_two_separable_requests_is_split(pairs):
    assert stored(plan_for(QUESTION, choose(*pairs), '700만원').update) == EXPECTED


def test_unproven_combinations_stay_blocked():
    # Interleaved: no evidence of which amount belongs to which purpose.
    mixed = '적금과 예금을 매달 25만원, 현금 700만원, 비상금 200만원, 12개월과 6개월로 추천해줘'
    with pytest.raises(SupervisorContractError, match='LOCKED_|UNSUPPORTED'):
        plan_for(mixed, choose((SAVING, mixed), (DEPOSIT, mixed)), '700만원')


def test_other_monetary_work_is_not_treated_as_independent():
    update = plan_for(QUESTION, choose((SAVING, SAVING_QUOTE), ('financial_goal', DEPOSIT_QUOTE))).update
    assert not update.get('execution_plan')
    assert KEY not in update['consultation_context']


def test_single_recommendation_keeps_the_common_inputs():
    question = '월 25만원으로 12개월 적금 추천해줘'
    update = plan_for(question, choose((SAVING, question))).update
    assert update['execution_plan']['tasks']
    assert KEY not in update.get('consultation_context', {})


@pytest.mark.parametrize("question", [
    "2년동안매달25만원씩적금추천",
    "매 달 25 만 원 씩 24 개 월 적금 추천",
    "25만원씩 적금 추천해줘 기간은 2년",
    "적금으로생각중인데2년간매달25만원씩가능해",
    "기존 월 25만원 유지하고 새 적금 월 25만원 24개월 추천",
])
def test_structured_transport_to_plan_preserves_word_order_and_spacing(monkeypatch, question):
    """Real schema, HTTP serialization, parser, Profile wire and planner. Replay only HTTP."""
    from unittest.mock import Mock
    from agent.profile.scoped_extraction import OpenAIScopedExtractor
    from tests.test_fallback_extraction_api import MODULE, make_budget, mock_http_response

    def build(owner, *args):
        agent = OfflineProfile(owner)
        agent.scoped_model = OpenAIScopedExtractor(api_key="test-key", model="test-model")
        return agent

    def reply(req, **kwargs):
        payload = json.loads(req.data)
        tool, = payload["tools"]
        assert tool["strict"] and tool["name"] == "assign_expressions"
        slots = json.loads(payload["input"])["slots"]
        schema = tool["parameters"]["properties"]["assignments"]["items"]
        rows = []
        for slot in reversed(slots):
            quote, = slot["expressions"]
            row = {"id": slot["id"], "quote": quote}
            if "occurrences" in slot:
                # The fixture describes the existing contract first.
                row["evidence_id"] = slot["occurrences"][-1]["id"]
            assert set(row) == set(schema["required"])
            assert all(v in schema["properties"][k]["enum"] for k, v in row.items())
            rows.append(row)
        return mock_http_response({"status": "completed", "output": [{
            "type": "function_call", "name": tool["name"],
            "arguments": json.dumps({"assignments": rows}, ensure_ascii=False),
        }]})

    opened = Mock(side_effect=reply)
    monkeypatch.setattr(MODULE + ".urlopen", opened)
    # Production supplies the budget in Supervisor.from_env. The offline helper
    # otherwise has no budget and the HTTP client correctly refuses to run.
    with ConsultationSessions().checkout('structured') as session:
        state, _ = prepare_turn(session, question)
    owner = uuid4()
    ports, *_ = bind(state, owner=owner, agent=build(owner))
    planner = supervisor(ports, choose((SAVING, question)))
    planner.budget = make_budget(max_calls=8)
    result = planner.run(state, use_graph=False).update
    opened.assert_called_once()
    assert planner.budget.report()["llm_calls_by_role"]["profile_scoped"] == 1
    assert result.get("execution_plan") and not result.get("pending_input")
    facts = result["consultation_context"]["facts"]
    for key, value in (("monthly_contribution_krw", 250000), ("term_months", 24)):
        assert facts[key]["value"] == value
        assert facts[key]["quote"] in question
