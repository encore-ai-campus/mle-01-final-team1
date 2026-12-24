"""Follow-up messages must never keep a condition the user has just replaced."""
from types import SimpleNamespace

import pytest

from agent.consultation.amounts import parse_months
from api.consultation_followup_final import commit_turn, prepare_turn
from api.consultation_sessions import _Session
from agent.consultation.scope import deterministic_calls, derived_comparison_inputs, extract_registry
from agent.consultation.clarification import valid_fact, with_deposit_split
from agent.consultation.policy_identity import policy_label, public_matches, same_name_policies
from agent.node_agents.final_advice_agent.tools.semantic_rules import RULES
from agent.node_agents.fund_agent.inputs.search_adapter import _MATURITY_INDEX, _maturity_catalog
from agent.supervisor.context.continuity.changes import followup_changes
from agent.supervisor.context.continuity.session import KEY, apply_followup_changes
from agent.supervisor.engine.contracts import SupervisorContractError
from agent.supervisor.engine.execution.prepared_resume import restore_selection, update_resume_context
from agent.supervisor.engine.nodes.calculation_gate import calculation_decision
from agent.supervisor.engine.semantic_contracts import Route, Selection
from agent.supervisor.planning.tasks.lookup_catalog import parse_lookup
from agent.supervisor.services.contract_intake import extract_report

SAVING = {'monthly_contribution_krw', 'term_months'}
DEPOSIT = {'deposit_total_krw', 'emergency_reserve_krw', 'term_months'}
KEPT = '우리SUPER주거래적금에 매달 30만원씩 24개월짜리를 6개월째 넣고 있'


@pytest.mark.parametrize('text,values,held', [
    ('기간을 12개월로 바꿔서 다시 추천해줘', {'term_months': 12}, set()),
    ('매달 30만원씩으로 줄여서 다시 추천해줘', {'monthly_contribution_krw': 300000}, set()),
    ('매달 20만원씩 36개월로 다시 추천해줘', {'monthly_contribution_krw': 200000, 'term_months': 36}, set()),
    ('그럼 2년이면?', {'term_months': 24}, set()),
    ('24개월 말고 12개월로', {'term_months': 12}, set()),
    ('45만원에서 30만원으로 줄이면', {'monthly_contribution_krw': 300000}, set()),
    ('금액은 그대로 두고 1년 6개월로', {'term_months': 18}, set()),
    ('월 10만원 더 넣으면', {}, {'monthly_contribution_krw'}),
    ('금액을 절반으로 줄이면', {}, {'monthly_contribution_krw'}),
    ('기간을 좀 늘려서 다시', {}, {'term_months'}),
    ('30만원에서 40만원 사이로', {}, {'monthly_contribution_krw'}),
    ('월급이 300만원으로 올랐어', {}, set()),
    ('우대조건 없는 것만 보여줘', {}, set()),
])
def test_saving_followup(text, values, held):
    changed, waiting = followup_changes(text, SAVING)
    assert {k: v[0] for k, v in changed.items()} == values
    assert waiting == held
    assert all(quote in text for _, quote in changed.values())


@pytest.mark.parametrize('text,values,held', [
    ('비상금을 200만원으로 줄이면', {'emergency_reserve_krw': 2000000}, set()),
    ('총 1,500만원에서 비상금 300만원 빼고 12개월', {'deposit_total_krw': 15000000, 'emergency_reserve_krw': 3000000, 'term_months': 12}, set()),
    ('비상금을 더 늘리면', {}, {'emergency_reserve_krw'}),
    ('1,500만원으로 바꾸면', {}, {'deposit_total_krw', 'emergency_reserve_krw'}),
])
def test_two_amounts_are_bound_by_their_own_label(text, values, held):
    changed, waiting = followup_changes(text, DEPOSIT)
    assert {k: v[0] for k, v in changed.items()} == values
    assert waiting == held


def _snapshot(tid='savings_principal', monthly=200000, term=12):
    rows = [('monthly_contribution_krw', monthly, f'{monthly // 10000}만원'), ('term_months', term, f'{term}개월')]
    return {'version': 1, 'consultation_id': 'c', 'source_turn_id': 't1', 'template_ids': [tid], 'scenarios': [],
            'prior_facts': [{'scope': 'template:' + tid, 'field': f,
                             'fact': {'value': v, 'quote': q, 'source': 'user_reported', 'source_turn_id': 't1'}}
                            for f, v, q in rows]}


def _request(tid='savings_principal'):
    return {'template_ids': [tid], 'optional_information': [], 'conditional_information': [],
            'required_information': [{'scope': 'template:' + tid, 'field': f} for f in SAVING]}


def test_replaced_value_becomes_a_current_quote_and_others_stay_untouched():
    source = {'consultation_id': 'c', 'turn_id': 't2', 'consultation_context': {'facts': {}}}
    out, held = apply_followup_changes(_snapshot(), _request(), 'revise', source, '그럼 2년이면?')
    assert out['consultation_context']['facts'] == {
        'term_months': {'value': 24, 'quote': '2년', 'source': 'user_reported', 'source_turn_id': 't2'}}
    assert not held
    assert source['consultation_context']['facts'] == {}


def test_a_new_consultation_inherits_nothing():
    source = {'consultation_id': 'c', 'turn_id': 't2', 'consultation_context': {'facts': {}}}
    out, held = apply_followup_changes(_snapshot(), _request(), 'new', source, '그럼 2년이면?')
    assert out is source and not held


def _calculation_source(**facts):
    return {'consultation_id': 'c', 'turn_id': 't2', 'phase': 'planning', 'pending_input': [],
            'consultation_context': {'facts': facts}}


def _row(value, quote, turn):
    return {'value': value, 'quote': quote, 'source': 'user_reported', 'source_turn_id': turn}


def test_principal_followup_uses_verified_inputs_without_a_full_sentence():
    source = _calculation_source(monthly_contribution_krw=_row(200000, '20만원', 't1'), term_months=_row(24, '2년', 't2'))
    decision = calculation_decision('savings_principal', '그럼 2년이면?', source)
    task = decision['execution_plan']['tasks'][0]
    assert decision['intent']['operation'] == 'continue'
    calls = deterministic_calls({'task_id': 'calculation', 'user_query': '그럼 2년이면?', 'objective': task['objective'],
                                 'consultation_inputs': source['consultation_context']['facts']})
    assert calls[0]['name'] == 'calculate_savings_principal'


def test_principal_followup_rejects_a_value_its_quote_does_not_support():
    source = _calculation_source(monthly_contribution_krw=_row(300000, '20만원', 't1'), term_months=_row(24, '2년', 't2'))
    assert (calculation_decision('savings_principal', '그럼 2년이면?', source) or {}).get('kind') != 'submit_plan'


@pytest.mark.parametrize('text,months', [('1년 6개월', 18), ('1년 반', 18), ('2년', 24), ('1년 12개월', None)])
def test_compound_period(text, months):
    assert parse_months(text) == months


@pytest.mark.parametrize('text', [
    KEPT + '어. 이건 그대로 두고 매달 20만원씩 12개월짜리 적금을 하나 더 들고 싶어. 추천해줘.',
    KEPT + '어. 해지하지 않고 유지하면서 추가로 매달 20만원씩 12개월 넣을 적금을 추천해줘.',
    KEPT + '는데 매달 20만원씩 12개월짜리로 하나 더 들고 싶어. 추천해줘.',
    '매달 20만원씩 12개월 적금을 하나 더 들고 싶어. 지금은 ' + KEPT + '고 해지할 생각은 없어.',
])
def test_kept_contract_and_new_saving_do_not_share_values(text):
    registry = extract_registry(text, 't1')
    facts, fields = registry['facts'], registry['reported_holding']['fields']
    old = {k: facts[ref]['value'] for k, ref in fields.items()}
    assert (old['monthly_contribution_krw'], old['contract_term_months'], old['elapsed_months']) == (300000, 24, 6)
    assert facts['new_savings:monthly_contribution_krw']['value'] == 200000
    assert facts['new_savings:term_months']['value'] == 12


SWITCH = ('지금 푸른 정기적금에 매달 30만원씩 24개월짜리를 12개월째 넣고 있어. 약정금리는 단리 연 4.2%야. '
          '유지하는 게 나을지 해지하고 새 적금으로 갈아타는 게 나을지 비교해줘.')


def _switch_state(text):
    return {'consultation_context': {'scoped_registry': extract_registry(text, 't1')}}


def test_paid_principal_and_remaining_term_follow_from_the_contract():
    derived = derived_comparison_inputs(_switch_state(SWITCH), SWITCH)
    assert {k: row['value'] for k, row in derived.items()} == {'contract_principal_krw': 3600000, 'horizon_months': 12}


def test_an_unplaced_amount_blocks_the_derived_principal():
    text = SWITCH + ' 지금까지 350만원 모였어.'
    assert derived_comparison_inputs(_switch_state(text), text) == {}


@pytest.mark.parametrize('text,template,name', [
    ('카카오뱅크 자유적금 금리랑 가입조건 알려줘', 'product_facts_lookup', '카카오뱅크 자유적금'),
    ('국민취업지원제도는 신청 자격이 어떻게 돼?', 'policy_facts_lookup', '국민취업지원제도'),
])
def test_plain_name_lookup(text, template, name):
    assert parse_lookup(text) is None
    assert parse_lookup(text, template_id=template)[1]['lookup_name']['value'] == name


@pytest.mark.parametrize('text', ['적금 금리 알려줘', '카카오뱅크 자유적금 금리 알려주고 추천도 해줘', '그 상품 금리 알려줘'])
def test_plain_lookup_needs_one_real_name_and_nothing_else(text):
    assert parse_lookup(text, template_id='product_facts_lookup') is None


def test_same_name_policies_are_told_apart_without_the_repository_data_folder():
    ids = public_matches('국민취업지원제도')
    assert len(ids) == 3
    assert len({policy_label(pid, '국민취업지원제도') for pid in ids}) == 3
    assert len(same_name_policies()) > 1000


@pytest.mark.parametrize('text,tid', [
    (KEPT + '어. 이건 그대로 두고 매달 20만원씩 12개월짜리 적금을 하나 더 들고 싶어. 추천해줘.', 'maintain_and_add'),
    (KEPT + '어. 해지하지 않고 유지하면서 추가로 매달 20만원씩 12개월 넣을 적금을 추천해줘.', 'maintain_and_add'),
    (SWITCH, 'contract_switch'),
])
def test_contract_request_is_planned_without_asking_what_follows_from_it(text, tid):
    from tests.test_e2e_intake_recovery import strict_plan
    result, _ = strict_plan(text, tid)
    assert not result.update.get('pending_input')
    assert result.next_node == 'plan_validator'


@pytest.mark.parametrize('text,saving,deposit', [
    ('적금은 월 25만원씩 12개월로, 예금은 현금 700만원에서 비상금 200만원을 빼고 6개월로 각각 추천해줘.', '12개월', '6개월'),
    ('월 25만원으로 12개월 적금 추천과 별도 현금 700만원 중 비상금 200만원을 뺀 6개월 예금 추천을 모두 받고 싶어.', '12개월', '6개월'),
    ('현금 700만원 중 비상금 200만원을 뺀 돈은 6개월 예금에 넣고 매달 25만원씩은 12개월 적금에 넣고 싶어. 추천해줘.', '12개월', '6개월'),
])
def test_two_requests_quoted_as_one_sentence_get_their_own_part(text, saving, deposit):
    from agent.supervisor.engine.execution.template_scopes import separate_quotes
    from agent.supervisor.engine.semantic_contracts import Selection
    rows = tuple(Selection(template_id=t, quote=text, purpose=t) for t in ('saving_recommendation', 'deposit_allocation'))
    parted = {c.template_id: c.quote for c in separate_quotes(rows, text)}
    assert saving in parted['saving_recommendation'] and deposit not in parted['saving_recommendation'].replace(saving, '')
    assert deposit in parted['deposit_allocation'].replace(saving, '') and saving not in parted['deposit_allocation']
    assert all(part in text for part in parted.values())


def test_interleaved_requests_are_left_as_quoted():
    from agent.supervisor.engine.execution.template_scopes import separate_quotes
    from agent.supervisor.engine.semantic_contracts import Selection
    text = '적금과 예금을 매달 25만원, 현금 500만원으로 추천해줘'
    rows = tuple(Selection(template_id=t, quote=text, purpose=t) for t in ('saving_recommendation', 'deposit_allocation'))
    assert separate_quotes(rows, text) is rows


@pytest.mark.parametrize('text,old,new', [
    # The terms written before "새 적금" belong to it, not to the contract stated later.
    ('월 25만원씩 12개월 넣을 새 적금을 추천해줘. 지금은 청포도 정기적금 24개월짜리에 매달 10만원씩 8개월째 넣고 있고, 이건 계속 유지할 거야.',
     (100000, 24, 8), (250000, 12)),
    ('지금 청포도 정기적금 24개월짜리에 매달 10만원씩 8개월째 넣고 있는데 월 25만원씩 12개월짜리 새 적금도 추천해줘.', (100000, 24, 8), (250000, 12)),
    ('청포도 정기적금 36개월짜리를 매달 20만원씩 10개월째 붓고 있어. 이 적금은 해지할 생각이 없고, 월 15만원씩 24개월짜리 적금을 하나 더 가입하고 싶어.',
     (200000, 36, 10), (150000, 24)),
])
def test_contract_is_named_and_owned_wherever_the_new_wish_stands(text, old, new):
    report = extract_report(text, 't')
    assert report['reported_name'] == '청포도 정기적금'
    assert tuple(report['fields'][f]['value'] for f in ('monthly_contribution_krw', 'contract_term_months', 'elapsed_months')) == old
    facts = extract_registry(text, 't')['facts']
    assert tuple(facts['new_savings:' + f]['value'] for f in ('monthly_contribution_krw', 'term_months')) == new


@pytest.mark.parametrize('text', [
    '푸른 정기적금에 가입하고 싶어. 매달 20만원씩 넣을 거야',
    '청년도약계좌에 가입하고 싶은데 지금 매달 20만원씩 10개월째 납입 중인 적금이 있어.',
    '만약 푸른 정기적금에 가입했다면 어떨까? 매달 10만원씩 하나 더 가입하고 싶어',
])
def test_a_wished_product_is_never_reported_as_a_contract(text):
    assert extract_report(text, 't') is None


def test_choosing_among_options_is_not_a_second_contract():
    text = ('지금 청포도 정기적금 36개월짜리에 매달 10만원씩 24개월째 납입 중이야. '
            '유지하는 것과 해지 후 새 적금 가입 중 어느 쪽이 유리한지 비교해줘.')
    assert extract_report(text, 't')['reported_name'] == '청포도 정기적금'


@pytest.mark.parametrize('text,tid,fields', [
    ('국민취업지원제도는 언제 신청하고 어떻게 신청해?', 'policy_facts_lookup', {'application_period', 'application_method'}),
    ('국민취업지원제도 신청은 언제까지고 어디서 신청해?', 'policy_facts_lookup', {'application_period', 'application_method'}),
    ('카카오뱅크 자유적금 금리는 얼마고 가입대상은 누구야?', 'product_facts_lookup', {'rate_options', 'eligible_member'}),
])
def test_question_shaped_lookup(text, tid, fields):
    assert fields <= set(parse_lookup(text, template_id=tid)[1]['lookup_fields']['value'])


@pytest.mark.parametrize('text', [
    '카카오뱅크 자유적금 금리 알려주고 내가 가입할 수 있는지 봐줘', '카카오뱅크 자유적금 금리로 매달 30만원 넣으면 얼마야?',
    '카카오뱅크 자유적금 금리가 제일 높은 거 맞아?', '카카오뱅크 자유적금 금리 알려줘. 다른 적금도 추천해줘',
])
def test_a_lookup_never_swallows_another_request(text):
    assert parse_lookup(text, template_id='product_facts_lookup') is None


def _said(**values):
    return {k: {'value': v, 'source': 'user_reported', 'quote': str(v), 'source_turn_id': 't'} for k, v in values.items()}


def test_review_recomputes_the_deposit_principal_from_what_the_user_said():
    stated = _said(deposit_total_krw=8000000, emergency_reserve_krw=2000000, term_months=6)
    facts = with_deposit_split(stated)
    assert facts['deposit_principal_krw']['value'] == 6000000
    assert valid_fact('deposit_principal_krw', facts['deposit_principal_krw'], facts)
    assert 'deposit_principal_krw' not in stated
    assert 'deposit_principal_krw' not in with_deposit_split(_said(deposit_total_krw=8000000))
    # A stored derived amount is checked as it is, never silently repaired.
    wrong = {**stated, 'deposit_principal_krw': {'value': 7000000, 'source': 'derived', 'derivation': 'deposit_total_minus_reserve',
                                                 'derived_from': ['deposit_total_krw', 'emergency_reserve_krw']}}
    assert not valid_fact('deposit_principal_krw', with_deposit_split(wrong)['deposit_principal_krw'], wrong)


def _followup_route(kind='revise'):
    text = '금액을 좀 줄여서 다시 추천해줘'
    return text, Route('template', (Selection('saving_recommendation', text, '적금 추천'),),
                       continuity={'kind': kind, 'quote': text, 'scenario_id': ''})


def test_an_answered_followup_question_resumes_with_its_own_snapshot():
    text, route = _followup_route()
    active = _snapshot('saving_recommendation')
    context = {KEY: active, 'facts': {}}
    source = {'consultation_id': 'c', 'turn_id': 't2', 'consultation_context': context}
    questions = [{'question': '얼마로 바꿀까요?', 'fields': ['monthly_contribution_krw'], 'target': 'supervisor'}]
    selection = SimpleNamespace(route=route, resolved_guidance={'pending_questions': questions}, scope_collision=False,
                                active_context=active, request={'user_query': text}, template_id='saving_recommendation', guided_only=False)
    assert update_resume_context(context, selection, source)
    waiting = {**source, 'turn_id': 't3', 'phase': 'waiting_for_user', 'pending_input': [
        {**questions[0], 'id': 'q', 'status': 'resolved', 'answers': {'monthly_contribution_krw': 150000}}]}
    supervisor = SimpleNamespace(ports=SimpleNamespace(prepare_context=lambda wire: None), max_tool_calls=4, budget=None)
    restored = restore_selection(supervisor, waiting, text)
    assert restored.active_context == active
    assert restored.request['template_ids'] == ['saving_recommendation']
    # Without that snapshot the follow-up has nothing to continue from.
    lost = {**waiting, 'consultation_context': {k: v for k, v in context.items() if k != KEY}}
    with pytest.raises(SupervisorContractError, match='PROFILE_RESUME_CONTRACT_INVALID'):
        restore_selection(supervisor, lost, text)


def test_break_even_answer_states_the_assumed_termination_rate():
    rule = RULES['calculate_switch_break_even_rate']
    assert 'assumed_early_termination_rate_pct' in rule.conditions
    assert {'break_even_rate_pct', 'refund_krw'} <= set(rule.primary)


def test_maturity_index_is_packaged_with_the_backend():
    products, rates = _maturity_catalog('savings')
    assert products and rates
    assert _MATURITY_INDEX.parent.name == 'config'


def _delivered(status, pending=()):
    rows = _snapshot('deposit_allocation')
    facts = _said(deposit_total_krw=7000000, emergency_reserve_krw=2000000, term_months=6)
    return {'consultation_id': 'c', 'turn_id': 't', 'phase': 'completed', 'pending_input': list(pending),
            'final_advice': {'validation': 'passed', 'advice_id': 'a', 'summary': 's'}, 'execution_plan': {'revision': 1, 'tasks': [{'task_id': 'product_search', 'agent': 'product', 'status': 'completed'}]},
            'intent': {'purpose': '예금 추천'}, 'consultation_context': {'facts': facts},
            'workflow_report': {'status': status, 'partial_followup': 'available',
                                'template_gate': {'continuity_template_ids': rows['template_ids']}}}


def test_an_optional_question_does_not_cost_the_next_message_its_conditions():
    session = _Session('owner', 'c', 0.0)
    question = {'id': 'q', 'question': '금리를 알려주세요.', 'fields': ['annual_rate_pct'], 'target': 'principal_check', 'scenario_id': None, 'status': 'pending'}
    commit_turn(session, '여윳돈 700만원 중 비상금 200만원을 남기고 6개월 예금 추천해줘', _delivered('partial', [question]), {'answer': '답변'})
    state, _ = prepare_turn(session, '기간을 12개월로 바꿔줘')
    prior = {r['field'] for r in state['consultation_context'][KEY]['prior_facts']}
    assert {'deposit_total_krw', 'emergency_reserve_krw'} <= prior


@pytest.mark.parametrize('question,proposed,expected', [
    # The classifier missed one of the two items, or the alias table dropped it.
    ('국민취업지원제도 신청은 언제까지고 어디서 신청해?', ['신청기간'], ['신청기간', '신청방법']),
    ('국민취업지원제도 신청은 언제까지고 어디서 신청해?', [], ['신청기간', '신청방법']),
    ('국민취업지원제도 알려줘', [], []),
    # Ruled out by the user: a word in the sentence is not a request.
    ('국민취업지원제도 신청기간은 빼고 지원내용 알려줘', ['지원내용'], ['지원내용']),
])
def test_named_policy_lookup_keeps_every_item_the_question_asks_for(question, proposed, expected):
    from agent.supervisor.planning.tasks.info_catalog import verify_info
    raw = {'template_id': 'policy_lookup', 'targets': [{'domain': 'policy', 'name': '국민취업지원제도', 'institution_name': ''}],
           'product_types': [], 'institution_name': '', 'aspects': proposed, 'requested_limit': 0}
    assert verify_info(question, raw)[1]['info_aspects']['value'] == expected


@pytest.mark.parametrize('text,term', [
    ('2년은 너무 길어. 6개월로 해줘', 6), ('24개월은 너무 길어, 12개월로 바꿔줘', 12)])
def test_replaced_term_is_the_one_that_stays(text, term):
    values, held = followup_changes(text, {'monthly_amount_krw', 'term_months'})
    assert values['term_months'][0] == term and not held


@pytest.mark.parametrize('lead', ['다른 질문인데, ', '그건 그렇고 ', '이번엔 ', '하나 더 물어볼게. '])
def test_an_opening_phrase_is_not_part_of_the_policy_name(lead):
    parsed = parse_lookup(lead + '국민취업지원제도 신청기간이랑 신청방법 알려줘', template_id='policy_facts_lookup')
    assert parsed and parsed[1]['lookup_name']['value'] == '국민취업지원제도'


@pytest.mark.parametrize('text,expected', [
    ('월세가 60만원이야. 기간만 2년으로 바꿔줘', {'term_months': 24}),
    ('친구는 월 80만원씩 넣어. 나는 기간만 2년으로 바꿔줘', {'term_months': 24}),
    ('월 30만원은 아니야. 기간만 2년으로 바꿔줘', {'term_months': 24}),
    ('매달 30만원은 많이 넣는 편이야?', {}),
    ('월 30만원씩 넣을게. 퇴직까지 5년 남았어', {'monthly_contribution_krw': 300000}),
    ('친구는 매달 80만원씩 넣어. 나는 매달 40만원씩 넣을게', {'monthly_contribution_krw': 400000}),
])
def test_only_the_users_own_changes_are_admitted(text, expected):
    changed, held = followup_changes(text, SAVING)
    assert {k: v[0] for k, v in changed.items()} == expected
    assert not held


def test_rejected_amount_does_not_survive_generic_intake():
    source = _calculation_source(monthly_contribution_krw={
        'value': 800000, 'quote': '80만원', 'source': 'user_reported', 'source_turn_id': 't2'})
    out, held = apply_followup_changes(_snapshot(), _request(), 'revise', source,
                                       '친구는 월 80만원씩 넣어. 나는 기간만 2년으로 바꿔줘')
    facts = out['consultation_context']['facts']
    assert facts['monthly_contribution_krw']['value'] == 200000
    assert facts['monthly_contribution_krw']['source_turn_id'] == 't1'
    assert facts['term_months']['value'] == 24
    assert not held
