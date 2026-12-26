"""Hard consultation questions must reach their prepared templates without a planning model.

Offline: real Supervisor controller, consultation scope and template gates; the planning
model is forbidden, so any fallback to the guided LLM route fails the test.
"""
from copy import deepcopy

import pytest

from agent.consultation.context import collect_context
from agent.consultation.reported_contracts import has_existing_statement
from agent.consultation.requirements import drop_unpaired_sido
from agent.consultation.scope import extract_registry, update_context
from agent.graph.execution_policy import ExecutionBudget
from agent.supervisor.supervisor_main import Supervisor
from agent.supervisor.tools.ports import SupervisorPorts
from api.consultation_followup_final import prepare_turn
from api.consultation_sessions import ConsultationSessions

SWITCH = ("서울 송파구에 사는 31살 직장인이에요.\n지금 푸른 정기적금에 매달 30만 원씩 1년 동안 납입해서 원금 360만 원을 모았어요. "
          "원래 2년짜리 적금이고, 가입 당시 약정금리는 연 4.2%였어요.\n그런데 지금은 더 높은 금리의 적금도 있는 것 같아서 고민이에요.\n"
          "기존 적금을 계속 유지하는 게 좋을까요? 아니면 중도해지하고 새로운 상품으로 옮기는 게 유리할까요? "
          "1년 뒤 기준으로 총자산이 어떻게 달라지는지 비교해 주세요.")
ADD = ("서울 동작구에 사는 28살 직장인이에요. 월 실수령액은 290만 원이고, 현재 우리SUPER주거래적금에 매달 30만 원씩 6개월째 납입 중이에요. "
       "계약기간은 2년이에요. 이 적금은 해지하거나 납입액을 변경하지 않고 계속 유지하고 싶어요. "
       "추가로 매달 20만 원을 더 저축할 수 있는데, 추가 저축에 적합한 상품을 추천해 주세요.")
GOALS = ("서울 성동구에 사는 26살 직장인이에요. 취업한 지 8개월 됐고 월 실수령액은 270만 원이에요. 지금 모아둔 돈은 없고 매달 최대 100만 원까지 저축할 수 있어요.\n"
         "1년 뒤 해외여행을 위해 300만 원을 모으고 싶고, 2년 뒤 독립자금도 2,000만 원 마련하고 싶어요.\n"
         "두 목표를 함께 달성할 수 있는 저축 계획을 세워주세요.")
POLICY = "저는 27살이고 영암군에 살아요. 최근에 자격증 시험을 봤는데 응시료 지원을 받을 수 있을까요?"
# The same questions as users type them: line breaks and shorter requests.
ADD_TYPED = ("서울 동작구에 사는 28살 직장인이에요. 월 실수령액은 290만 원이에요.\n"
             "지금 우리SUPER주거래적금에 매달 30만 원씩 6개월째 납입하고 있어요. 계약기간은 2년이고, 이 적금은 해지하거나 납입액을 변경하지 않고 계속 유지하고 싶어요.\n"
             "추가로 매달 20만 원을 더 저축할 수 있는데, 적합한 상품을 추천해 주세요.")
SWITCH_TOTAL = SWITCH.replace("1년 뒤 기준으로 총자산이 어떻게 달라지는지 비교해 주세요.",
                              "앞으로 1년 뒤에 보유하게 될 총자산을 기준으로 두 전략을 비교해 주세요.")


def no_model(_):
    raise AssertionError('prepared template fell back to the planning model')


def _memory(_):
    return {'retrieval_status': 'found', 'retrieved': [{'memory_id': 'm1', 'memory_type': 'consultation_summary',
                                                         'content': '이전 상담에서 적금 후보를 비교함', 'source_ref': 'advice_1'}]}


def _reader(stored):
    # Authenticated read port shape: only the requested fields, with their status.
    def read(fields):
        values = {f.split('.', 1)[1]: stored.get(f.split('.', 1)[1]) for f in fields}
        return {'profile': {'financial_profile': values},
                'field_status': {f: 'missing' if values[f.split('.', 1)[1]] is None else 'available' for f in fields},
                'baseline_ref': 'baseline_1'}
    return read


_profile = _reader({'holdings': [], 'liabilities': [], 'policy_benefits': []})


# A signed-in user: past consultations are found in memory and the profile is readable.
SIGNED_IN = SupervisorPorts(retrieve_memory=_memory, get_profile_fields=_profile)


def _registered(**terms):
    holding = {'holding_id': 'h1', 'product_type': 'savings', 'product_name': '푸른 정기적금', 'status': 'active', **terms}
    return SupervisorPorts(retrieve_memory=_memory,
                           get_profile_fields=_reader({'holdings': [holding], 'liabilities': [], 'policy_benefits': []}))


# The stated contract is already registered with the same terms / with other terms.
REGISTERED = _registered(monthly_contribution_krw=300_000, annual_rate_pct=4.2)
CONFLICTING = _registered(monthly_contribution_krw=200_000)


def _supervise(question, ports=None):
    with ConsultationSessions().checkout('prepared-template') as session:
        state, _ = prepare_turn(session, question)
    state = {**state, 'consultation_context': update_context(state, question)}
    sup = Supervisor(no_model, ports or SupervisorPorts(), adaptive=True, budget=ExecutionBudget(seconds=60, max_calls=20))
    return sup, state


def decide(question, ports=None):
    sup, state = _supervise(question, ports)
    out = sup.run(state, use_graph=False)
    assert out.next_node == 'plan_validator'
    assert sup.template_gate['decision'] == 'direct'
    return out.update


@pytest.mark.parametrize('ports', [None, SIGNED_IN, REGISTERED], ids=['guest', 'signed_in', 'registered'])
def test_switch_question_runs_keep_and_switch_scenarios(ports):
    update = decide(SWITCH, ports)
    assert {b['id'] for b in update['scenario_state']['scenarios']} == {'keep', 'switch'}
    tasks = {t['task_id']: t for t in update['execution_plan']['tasks']}
    assert tasks['early_terms']['search_spec']['targets'] == [{'kind': 'product_name', 'name': '푸른 정기적금'}]
    assert {tasks[k]['scenario_id'] for k in ('replacement_deposit', 'replacement_saving', 'intake__template_switch')} == {'switch'}
    assert set(tasks['intake__template_switch']['depends_on']) == {'early_terms', 'replacement_deposit', 'replacement_saving'}
    assert all(t['candidate_limit'] == (0 if t['search_spec']['mode'] == 'facts' else 1)
               for t in tasks.values() if t['agent'] == 'product')


@pytest.mark.parametrize('ports', [None, SIGNED_IN], ids=['guest', 'signed_in'])
@pytest.mark.parametrize('question', [ADD, ADD_TYPED])
def test_maintain_and_add_question_searches_only_new_savings(question, ports):
    tasks = {t['task_id']: t for t in decide(question, ports)['execution_plan']['tasks']}
    # The kept contract's principal is a separate, search-free Fund task.
    assert set(tasks) == {'intake__template_existing', 'new_search', 'new_candidate'}
    assert tasks['intake__template_existing']['depends_on'] == []
    assert tasks['new_search']['search_spec']['product_types'] == ['savings']
    assert '20만 원' in tasks['new_candidate']['objective']


@pytest.mark.parametrize('ports', [None, SIGNED_IN], ids=['guest', 'signed_in'])
def test_goal_plan_without_products_uses_roadmap_tool(ports):
    tasks = decide(GOALS, ports)['execution_plan']['tasks']
    assert [t['agent'] for t in tasks] == ['fund'] and tasks[0]['task_id'].endswith('template_roadmap')
    reg = extract_registry(GOALS, 't')
    assert sorted((reg['facts'][g['amount_ref']]['value'], reg['facts'][g['term_ref']]['value']) for g in reg['goals']) == [
        (3000000, 12), (20000000, 24)]


def test_goal_question_asking_for_products_stays_guided():
    question = GOALS.replace('저축 계획을 세워주세요', '적금 상품을 추천해 주세요')
    with pytest.raises(AssertionError, match='planning model'):
        decide(question)


def test_policy_question_carries_district_only_residence():
    update = decide(POLICY)
    assert [t['agent'] for t in update['execution_plan']['tasks']] == ['policy']
    facts = collect_context({}, POLICY, 't', first=True)['facts']
    assert facts['region_sigungu']['value'] == '영암군' and 'region_sido' not in facts


@pytest.mark.parametrize(('text', 'expected'), [
    ('영암군에 거주하는 27세입니다.', {'region_sigungu': '영암군'}),
    ('서울 동작구에 사는 28살 직장인이에요.', {'region_sido': '서울', 'region_sigungu': '동작구'}),
    ('부산시에 살아요.', {}),
    ('친구가 영암군에 살아요.', {}),
    ('회사가 강남구에 있어요.', {}),
])
def test_residence_extraction_never_guesses_or_borrows(text, expected):
    facts = collect_context({}, text, 't', first=True)['facts']
    assert {k: facts[k]['value'] for k in ('region_sido', 'region_sigungu') if k in facts} == expected


def test_reported_district_drops_saved_province_of_another_district():
    basic, supplied = {'region_sido': '서울', 'region_sigungu': '마포구'}, {}
    drop_unpaired_sido(basic, supplied, {'region_sigungu': '영암군'})
    assert basic == {'region_sigungu': '마포구'}
    basic = {'region_sido': '전남', 'region_sigungu': '영암군'}
    drop_unpaired_sido(basic, supplied, {'region_sigungu': '영암군'})
    assert basic['region_sido'] == '전남'


@pytest.mark.parametrize('text', ['매달 30만 원씩 1년 동안 납입해서 모았어요.', '30만원씩 6개월째 납입 중이에요.'])
def test_existing_contract_statement_forms(text):
    assert has_existing_statement(text)


# --- The switch branch is computed by the server and compared on one basis ---------

from datetime import date

from agent.graph.workflow import build_workflow
from agent.node_agents.final_advice_agent.testing.fixtures import ReplayModel
from agent.node_agents.fund_agent.fund_agent_main import build_finance_bindings
from agent.node_agents.fund_agent.tools.consultation import calculate_strategy_assets
from agent.node_agents.fund_agent.runtime.core import Blocked
from agent.node_agents.search.engine import _eligibility
from agent.node_agents.search.neo4j_searcher import product_hit
from agent.node_agents.search.retrieval_stability import profile_sido, region_info


def _hit(kind, rate, saving_type=None):
    option = {'rate_option_id': kind + ':12', 'term_months': 12, 'base_rate': rate,
              'base_rate_basis': 'advertised_base_rate', 'rate_type_code': 'S'}
    if saving_type:
        option['saving_type_code'] = saving_type
    return product_hit({'id': kind, 'name': kind + ' 상품', 'kind': kind, 'institution_id': 'bank',
                        'disclosure': {'disclosure_id': kind + ':d', 'disclosure_month': '202612',
                                       'disclosure_start_date': '2026-01-01', 'disclosure_end_date': '2099-12-31'},
                        'options': [option]}, date.today().isoformat())


def _run_switch(question, ports=None, seen=None, contract_facts=None):
    def retrieve(request):
        spec = request['search_spec']
        if spec['mode'] == 'facts':  # by default the stated contract is not in the public catalogue
            if contract_facts:
                return contract_facts(spec)
            return {'outcome': 'no_match', 'hits': [], 'facts': [], 'warnings': []}
        hits = [_hit('deposit', 3.0)] if spec['product_types'] == ['deposit'] else [_hit('savings', 3.5, 'S')]
        return {'outcome': 'found', 'hits': hits, 'facts': [], 'warnings': []}

    def select(context):
        if seen is not None:
            seen[context['search_spec']['product_types'][0]] = deepcopy(context.get('consultation_inputs') or {})
        return {'mode': 'recommendations', 'needed_fields': [],
                'selected': [{'source_id': h['source_id'], 'reason': '공시 조건 확인'} for h in context['hits']]}

    class NoFundModel:
        def bind_tools(self, *args, **kwargs):
            raise AssertionError('switch branch fell back to the Fund model')

    agents = build_finance_bindings(model=NoFundModel(), product_searcher=retrieve, product_selector=select)
    graph = build_workflow(
        configured_supervisor_factory=lambda _: Supervisor(no_model, ports or SupervisorPorts(), adaptive=True,
                                                            budget=ExecutionBudget(seconds=60, max_calls=20)),
        agents=agents, complete=True, advice_model=ReplayModel())
    with ConsultationSessions().checkout('prepared-switch') as session:
        state, _ = prepare_turn(session, question)
    return graph.invoke(state, {'configurable': {'execution_budget': ExecutionBudget(seconds=120, max_calls=20)}})


@pytest.mark.parametrize(('question', 'ports'), [(SWITCH, None), (SWITCH_TOTAL, None), (SWITCH_TOTAL, SIGNED_IN), (SWITCH_TOTAL, REGISTERED)],
                         ids=['guest', 'guest_total', 'signed_in_total', 'registered_total'])
def test_switch_question_compares_both_strategies_at_the_same_basis(question, ports):
    result = _run_switch(question, ports)
    assert result['workflow_report']['template_gate'] == {'template_id': 'contract_switch', 'decision': 'direct', 'continuity_template_ids': ['contract_switch']}
    assert result['agent_results']['intake__template_switch']['status'] == 'completed'
    comparison, = result['workflow_report']['response']['comparisons']
    assert comparison['kind'] == 'scenario' and comparison['status'] == 'comparable_metrics'
    rows = {row['name']: {c['scenario_id']: c['metric']['value'] for c in row['cells']} for row in comparison['rows']}
    # keep: 30만 x 24, 4.2% simple, start of month -> 7,200,000 + 315,000
    # switch: refund floor 3,600,000 re-deposited at 3.0% (108,000) + 30만 x 12 at 3.5% (68,250)
    assert rows['projected_total_assets_krw'] == {'keep': 7_515_000, 'switch': 7_376_250}
    assert rows['total_product_interest_krw'] == {'keep': 315_000, 'switch': 176_250}
    switch = result['agent_results']['intake__template_switch']
    assert any('보수적 가정' in w for w in switch['warnings'])
    # Keep also answers "from what new rate is switching better" from the quotes alone:
    # 315,000 keep interest / (3,600,000 x 12/12 + 300,000 x 78/12) per 1 = 5.676% -> 5.68%.
    keep = result['agent_results']['intake__template_keep']
    breakeven, = [m for m in keep['data']['metrics'] if m['name'] == 'break_even_rate_pct']
    assert breakeven['value'] == 5.68 and breakeven['scenario_id'] == 'keep'


def test_break_even_rate_is_the_exact_threshold():
    from decimal import Decimal
    from agent.node_agents.fund_agent.runtime.arithmetic import switch_break_even
    out = switch_break_even(300_000, 24, 12, Decimal('4.2'), Decimal(0))
    assert out == {'remaining_months': 12, 'keep_interest_krw': 315_000, 'refund_krw': 3_600_000,
                   'break_even_rate_pct': Decimal('5.68')}

    def switch_interest(rate):  # re-deposit + new savings at the same new rate
        return 3_600_000 * rate / 100 + 300_000 * rate / 100 / 12 * 78
    assert switch_interest(Decimal('5.68')) >= 315_000 > switch_interest(Decimal('5.67'))
    # A known early-termination rate lowers the threshold; a high one makes switching free.
    assert switch_break_even(300_000, 24, 12, Decimal('4.2'), Decimal('1.0'))['break_even_rate_pct'] < Decimal('5.68')
    assert switch_break_even(300_000, 24, 12, Decimal('4.2'), Decimal('20'))['break_even_rate_pct'] == 0


def test_replacement_searches_know_the_amounts_the_switch_invests():
    # Without these the selector asked for the user's assets to judge deposit limits.
    seen = {}
    _run_switch(SWITCH_TOTAL, None, seen)
    values = {kind: {k: v['value'] for k, v in inputs.items()} for kind, inputs in seen.items()}
    assert values == {'deposit': {'deposit_principal_krw': 3_600_000, 'term_months': 12},
                      'savings': {'monthly_contribution_krw': 300_000, 'term_months': 12}}


@pytest.mark.parametrize(('ports', 'status'), [(SIGNED_IN, 'no_matching_loaded_record'), (REGISTERED, 'possible_match')])
def test_signed_in_profile_is_actually_read(ports, status):
    sup, state = _supervise(SWITCH_TOTAL, ports)
    sup.run(state, use_graph=False)
    match = sup.phase2_context['records'][0]['profile_match']
    assert match['field_status'] == 'available' and match['status'] == status and not match.get('conflict_fields')


def test_conflicting_registered_contract_stays_guided_and_says_why():
    sup, state = _supervise(SWITCH_TOTAL, CONFLICTING)
    with pytest.raises(AssertionError, match='planning model'):
        sup.run(state, use_graph=False)
    assert sup.template_gate == {'template_id': 'contract_switch', 'decision': 'guided', 'reason': 'PROFILE_MATCH_CONFLICT'}


def test_template_gate_reaches_the_evaluation_summary():
    from agent.consultation.recovery import execution_diagnostics
    from agent.dev_evaluation.summary_sheet import diagnostic_summary
    report = {'template_gate': {'template_id': 'contract_switch', 'decision': 'guided', 'reason': 'PROFILE_MATCH_CONFLICT'},
              'contract_intake': {'count': 1, 'statuses': [{'kind': 'savings', 'profile': 'conflict', 'catalog': 'no_match'}]}}
    diag = execution_diagnostics({'workflow_report': report})
    text = diagnostic_summary({'execution_diagnostics': diag})
    assert 'template_gate: contract_switch → guided (PROFILE_MATCH_CONFLICT)' in text
    assert 'contract_intake: savings / profile=conflict / catalog=no_match' in text


def test_strategy_total_requires_the_strategy_principal():
    position = {'position_id': 'a', 'principal_krw': 3_600_000, 'value_krw': 3_708_000}
    out = calculate_strategy_assets({'horizon_months': 12, 'principal_krw': 3_600_000, 'positions': [position], 'amount_basis': 'gross'})
    assert out['projected_total_assets_krw'] == 3_708_000 and out['total_product_interest_krw'] == 108_000
    with pytest.raises(Blocked):
        calculate_strategy_assets({'horizon_months': 12, 'principal_krw': 7_200_000, 'positions': [position], 'amount_basis': 'gross'})


BOOK = {'source': 'test', 'nationwide_codes': [], 'regions': {
    '12800': {'sido': '전남광주통합특별시', 'sigungu': '영암군'}, '43111': {'sido': '충청북도', 'sigungu': '청주시 상당구'},
    '26140': {'sido': '부산광역시', 'sigungu': '중구'}, '11140': {'sido': '서울특별시', 'sigungu': '중구'}}}


@pytest.mark.parametrize(('basic', 'expected'), [
    ({'region_sigungu': '영암군'}, '전남광주통합특별시'),
    ({'region_sigungu': '중구'}, None),
    ({'region_sido': '서울', 'region_sigungu': '중구'}, '서울'),
    ({}, None),
])
def test_district_alone_resolves_only_a_unique_province(basic, expected):
    assert profile_sido({'basic_profile': basic}, BOOK) == expected


def test_district_alone_ranks_its_own_area_and_flags_other_areas():
    profile = {'basic_profile': {'age': 27, 'region_sigungu': '영암군'}}
    assert region_info(['12800'], profile, BOOK)['status'] == 'matched_area'
    other = region_info(['43111'], profile, BOOK)
    assert other['status'] == 'different_area'
    hit = {'conditions': [], 'conditions_complete': True, 'availability': 'active',
           'key_attributes': {'region_match': other}}
    eligibility = _eligibility(hit, profile)
    assert eligibility['status'] == 'needs_check'
    assert any('거주 지역' in c and '청주시' in c for c in eligibility['unverified_conditions'])


# --- Flexible slots: the same templates under other phrasings ---------------------

PARAPHRASES = {
    'contract_switch': [
        "푸른 정기적금을 매달 30만 원씩 12개월째 넣고 있어요. 2년 만기이고 금리는 연 4.2%예요. 해지하고 다른 적금으로 옮기는 게 나을지 유지하는 게 나을지 1년 뒤 기준으로 비교해줘.",
        "푸른 정기적금(2년 만기, 연 4.2%)에 매월 30만원 납입 중이고 1년 지났어요. 지금 해지하고 금리 높은 적금으로 옮길지 고민이에요. 비교해 주세요.",
        "현재 푸른 정기적금에 매달 30만 원씩 넣은 지 1년 됐어요. 계약기간은 2년이고 금리는 연 4.2%입니다. 유지랑 중도해지 후 갈아타기 중 어떤 게 유리한지 남은 1년 기준으로 알려주세요.",
        "푸른 정기적금 월 30만원, 24개월 계약, 12개월 납입, 금리 4.2%. 해지 vs 유지 비교 부탁해요. 1년 후 총자산으로요.",
        "푸른 정기적금에 1년 동안 매달 30만원을 넣어서 360만원이 모였습니다. 2년 상품이고 연 4.2% 금리예요. 해지하고 갈아탈지 유지할지 비교해주세요.",
    ],
    'maintain_and_add': [
        "우리SUPER주거래적금에 월 30만원씩 6개월째 넣고 있어요(2년 만기). 이건 그대로 두고, 매달 20만원을 추가로 저축하고 싶은데 적금 추천해줘.",
        "지금 가입한 적금(월 30만 원, 2년 계약, 6개월 납입)은 유지하고 싶어요. 추가로 월 20만 원 넣을 새 적금을 추천해 주세요.",
        "기존 적금은 계속 유지하면서 매달 20만 원씩 더 저축할 수 있는 신규 적금을 찾고 있어요. 기존 적금은 매달 30만 원씩 6개월째 납입 중이고 계약 기간은 2년이에요.",
        "현재 적금에 매월 30만원 6개월째 납입하고 있고 2년짜리예요. 해지할 생각은 없고 여유자금으로 매달 20만원 더 모을 수 있는데 어떤 적금이 좋을까요?",
    ],
    'multi_goal_planning': [
        "현재 저축액 0원, 월 최대 100만원 저축 가능. 목표는 1년 후 여행 300만원, 2년 후 독립 2천만원입니다. 저축 계획 짜주세요.",
        "월 100만 원씩 저축할 수 있고 지금 모은 돈은 없어요. 여행 비용 300만 원은 1년 뒤에, 독립 자금 2,000만 원은 2년 뒤에 필요해요. 월별로 얼마씩 나눠야 할지 알려주세요.",
        "지금 모아둔 돈 없이 매달 최대 100만 원을 저축하려고 해요. 1년 후 여행 자금 300만 원, 2년 후 독립 자금 2000만 원을 마련하는 계획 세워줘.",
    ],
}


@pytest.mark.parametrize(('template_id', 'question'), [(t, q) for t, qs in PARAPHRASES.items() for q in qs])
def test_paraphrased_questions_reach_the_same_template(template_id, question):
    decide(question, SIGNED_IN)
    sup, state = _supervise(question, SIGNED_IN)
    sup.run(state, use_graph=False)
    assert sup.template_gate == {'template_id': template_id, 'decision': 'direct', 'continuity_template_ids': [template_id]}


@pytest.mark.parametrize(('question', 'reason'), [
    # The contract rate is not stated: the keep projection cannot be computed.
    ("푸른 정기적금을 매달 30만 원씩 12개월째 넣고 있어요. 2년 만기예요. 해지하고 갈아타는 게 나을지 비교해줘.", 'CONTRACT_QUOTE_UNVERIFIED'),
    # A stated basis that is not the remaining term is not replaced by a derived one.
    ("푸른 정기적금을 매달 30만 원씩 12개월째 넣고 있어요. 2년 만기이고 금리는 연 4.2%예요. 해지하고 갈아타는 게 나을지 3년 뒤 기준으로 비교해줘.", 'CONTRACT_FACTS_INCONSISTENT'),
])
def test_unprovable_slots_stay_guided_and_say_why(question, reason):
    sup, state = _supervise(question, SIGNED_IN)
    with pytest.raises(AssertionError, match='planning model'):
        sup.run(state, use_graph=False)
    assert sup.template_gate == {'template_id': 'contract_switch', 'decision': 'guided', 'reason': reason}


def test_unstated_basis_compares_at_maturity_as_a_stated_assumption():
    question = PARAPHRASES['contract_switch'][1]  # no comparison point, no principal
    result = _run_switch(question)
    comparison, = result['workflow_report']['response']['comparisons']
    rows = {row['name']: {c['scenario_id']: c['metric']['value'] for c in row['cells']} for row in comparison['rows']}
    assert rows['projected_total_assets_krw'] == {'keep': 7_515_000, 'switch': 7_376_250}
    keep = next(t for t in result['execution_plan']['tasks'] if t['task_id'] == 'intake__template_keep')
    assert '만기까지 남은 기간' in keep['objective'] and '월 납입액×경과기간 산출' in keep['objective']


# Regression for the shared intake contract. Keep the existing direct-route and
# memory boundaries, and never replace the specialist selector's decisions.
@pytest.mark.parametrize(('tid','question','expected'), [
    ('saving_recommendation','저에게 맞는 적금 추천해줘',('monthly_contribution_krw','term_months')),
    ('deposit_allocation','예금 추천해줘',('deposit_total_krw','emergency_reserve_krw','term_months')),
    ('product_policy_combination','적금과 정책 추천해줘',('monthly_contribution_krw','term_months')),
    ('product_policy_combination','예금과 정책 추천해줘',('deposit_total_krw','emergency_reserve_krw','term_months')),
    ('policy_eligibility','청년 지원정책 추천해줘',()),
])
def test_minimum_intake_contract_is_deterministic(tid,question,expected):
    from agent.supervisor.context.requirements import required_user_fields
    from agent.supervisor.node_planning.registry import REGISTRY
    for _ in range(10):
        assert required_user_fields(tid,question)==expected
    assert not set(expected)&set(REGISTRY[tid].reads)


def test_minimum_intake_does_not_remove_existing_memory_guard():
    from agent.supervisor.nodes.template_gate import direct_decision
    why=[]
    source={'phase':'planning','memory':{'retrieval_status':'found'},'consultation_context':{'facts':{}}}
    assert direct_decision('saving_recommendation','저에게 맞는 적금 추천해줘',source,simple_proven=True,why=why) is None
    assert 'MEMORY_REVIEW_REQUIRED' in why


def test_optional_profile_reads_use_existing_fields_and_keep_public_routes_empty():
    from agent.supervisor.node_planning.registry import REGISTRY
    from agent.supervisor.tools.profile_fields import READ_FIELDS, PROFILE_FIELD_SETS
    for tid in ('saving_recommendation','deposit_allocation','policy_eligibility','product_policy_combination'):
        assert set(REGISTRY[tid].reads)<=set(READ_FIELDS)
        assert len(REGISTRY[tid].reads)==len(set(REGISTRY[tid].reads))
    assert 'basic_profile.goals' in REGISTRY['saving_recommendation'].reads
    assert 'financial_profile.monthly_living_expenses_krw' in REGISTRY['saving_recommendation'].reads
    assert 'basic_profile.owns_home' in REGISTRY['policy_eligibility'].reads
    assert not REGISTRY['general'].reads and not REGISTRY['public_rate'].reads
    # The shared projection must stay on the main contract.
    assert PROFILE_FIELD_SETS['product_savings']==(('goals','risk_tolerance'),('available_assets_krw','monthly_net_income_krw'))


# Different contract and numbers than the evaluation case: the replacement search
# must look for any new savings, not re-find the contract being terminated.
SWITCH_OTHER = ("부산 해운대구에 사는 35살 직장인이에요.\n지금 한빛 자유적금에 매달 50만 원씩 2년 동안 납입해서 원금 1,200만 원을 모았어요. "
                "원래 3년짜리 적금이고, 가입 당시 약정금리는 연 3.5%였어요.\n"
                "기존 적금을 계속 유지하는 게 좋을까요? 아니면 중도해지하고 새로운 상품으로 옮기는 게 유리할까요? "
                "앞으로 1년 뒤에 보유하게 될 총자산을 기준으로 두 전략을 비교해 주세요.")


def test_switch_replacement_search_objective_omits_existing_contract_name():
    tasks = {t['task_id']: t for t in decide(SWITCH_OTHER)['execution_plan']['tasks']}
    assert tasks['early_terms']['search_spec']['targets'] == [{'kind': 'product_name', 'name': '한빛 자유적금'}]
    for tid in ('replacement_saving', 'replacement_deposit'):
        assert '한빛 자유적금' not in tasks[tid]['objective']
        assert tasks[tid]['search_spec']['mode'] == 'recommendations'
    # The same budget/horizon quotes still reach the search; only the name is withheld.
    assert '50만 원' in tasks['replacement_saving']['objective']
    assert '한빛 자유적금' in tasks['intake__template_switch']['objective']


def _public_contract_record(name, institution):
    """The named product's public record: every catalog field, never the personal terms."""
    from urllib.parse import quote
    pid = 'fss:saving:0000777:5001'; oid = pid + ':202612:S:36:S'
    values = {'product_name': name, 'additional_note': '중도해지 시 경과기간별 중도해지이율 적용',
              'eligible_member': '제한없음',
              'rate_options': [{'rate_option_id': oid, 'disclosure_id': pid + ':202612',
                                'term_months': {'value': 36, 'unit': 'month', 'as_of': '2026-12-01',
                                                'evidence_ref': f"neo4j:RateOption:{quote(oid, safe='')}#term_months"},
                                'base_rate': {'value': 3.5, 'unit': '%/year', 'as_of': '2026-12-01',
                                              'evidence_ref': f'savings|{oid}|base_rate|processed'},
                                'base_rate_basis': 'advertised_base_rate', 'rate_type': '단리', 'rate_type_code': 'S',
                                'saving_type': '정액적립식', 'saving_type_code': 'S'}]}

    def facts(spec):
        rows = [{'fact_id': f'product_id:{pid}:{field}', 'entity_ref': {'kind': 'product_id', 'id': pid},
                 'field': field, 'status': 'verified', 'value': values[field], 'source_kind': 'catalog',
                 'evidence_ref': f'savings|{pid}|{field}|processed', 'target_name': name,
                 'institution_name': institution, 'as_of': '2026-12-01'}
                for field in spec['fact_fields'] if field in values]
        return {'outcome': 'partial', 'hits': [], 'facts': rows, 'warnings': ['DIRECT_GRAPH_PROPERTY_EVIDENCE_REFS']}
    return facts


def test_found_contract_record_without_termination_terms_still_compares_strategy_totals():
    # The public record of the stated product exists, but the catalog cannot
    # confirm the personal termination terms: the lookup stays partial, and
    # the two server-built strategy totals at the same horizon remain compared.
    result = _run_switch(SWITCH_OTHER, contract_facts=_public_contract_record('한빛 자유적금', '한빛저축은행'))
    coverage = {t['task_id']: t for t in result['workflow_report']['response']['dashboard']['objective_coverage']['tasks']}
    assert coverage['early_terms']['status'] == 'partial'
    comparison, = result['workflow_report']['response']['comparisons']
    assert comparison['status'] == 'comparable_metrics'
    rows = {row['name']: {c['scenario_id']: c['metric']['value'] for c in row['cells']} for row in comparison['rows']}
    # keep: 50만 x 36, 3.5% simple, start of month -> 18,000,000 + 50만x3.5%/12x666 = 971,250
    # switch: 12,000,000 at 3.0% (360,000) + 50만 x 12 at 3.5% (50만x3.5%/12x78 = 113,750)
    assert rows['projected_total_assets_krw'] == {'keep': 18_971_250, 'switch': 18_473_750}
    assert any('보수적 가정의 예상 지표만 비교' in w for w in comparison['warnings'])
    # The existing contract's own 36-month term is a position maturing at the
    # 12-month horizon, not a comparison limit.
    assert not any('원본 계산 기간' in w for w in comparison['warnings'])
