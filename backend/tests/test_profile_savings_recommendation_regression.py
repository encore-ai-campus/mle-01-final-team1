from uuid import uuid4

import pytest

from agent.graph.workflow import build_workflow
from agent.consultation.context import collect_context
from agent.node_agents.final_advice_agent.testing.fixtures import ReplayModel
from agent.node_agents.fund_agent.fund_agent_main import build_fund_binding
from agent.node_agents.search.bindings import build_search_bindings
from agent.node_agents.search.neo4j_searcher import product_hit
from agent.supervisor.planning.tasks.router import select_rule
from agent.supervisor.engine.execution.prepared_runtime import resolve_saved_savings_capacity
from agent.supervisor.engine.execution.native_runtime import _ValueValidator
from agent.supervisor.supervisor_main import Supervisor
from agent.supervisor.tools.ports import SupervisorPorts
from agent.supervisor.testing.regression.test_semantic_integration import selector
from agent.supervisor.testing.regression.test_template_runtime import no_llm
from api.consultation_followup_final import commit_turn, prepare_turn
from api.consultation_sessions import ConsultationSessions
from tests.test_profile_graph_bridge import OfflineProfile, bind
from tests.test_replan_budget import AS_OF
from tests.test_template_scoped_inputs import Fund, catalogue_row


CAPACITY_FIELD = 'reported_monthly_savings_capacity_krw'
INCOME_FIELD = 'monthly_net_income_krw'
LIVING_FIELD = 'monthly_living_expenses_krw'
DEBT_FIELD = 'monthly_debt_payment_krw'


def _source(question):
    return {
        'messages': [{'role': 'user', 'content': question}],
        'phase': 'planning',
        'consultation_id': 'profile-savings-regression',
        'turn_id': 'turn-1',
        'memory': {},
        'consultation_context': collect_context({}, question, 'turn-1', first=True),
    }


def _run(question, *, capacity=500_000, profile_failure=False):
    calls = []

    def read(fields):
        calls.append(tuple(fields))
        if profile_failure:
            raise RuntimeError('profile unavailable')
        values = {
            CAPACITY_FIELD: capacity,
            INCOME_FIELD: 2_800_000,
            LIVING_FIELD: None,
            DEBT_FIELD: None,
        }
        return {'financial_profile': {
            field.rsplit('.', 1)[1]: values.get(field.rsplit('.', 1)[1])
            for field in fields
            if field.startswith('financial_profile.')
            and values.get(field.rsplit('.', 1)[1]) is not None
        }}

    supervisor = Supervisor(
        lambda _: (_ for _ in ()).throw(AssertionError('planning model fallback')),
        SupervisorPorts(
            get_profile_fields=read,
            retrieve_memory=lambda _: {'retrieval_status': 'no_match', 'retrieved': []},
        ),
        adaptive=True,
    )
    return supervisor, supervisor.run(_source(question), use_graph=False), calls


def _pending_fields(result):
    return {
        field
        for question in result.update.get('pending_input') or []
        for field in question.get('fields', [])
        if question.get('status') == 'pending'
    }


def _plan_text(result):
    return ' '.join(
        task.get('objective', '')
        for task in (result.update.get('execution_plan') or {}).get('tasks', [])
    )


@pytest.mark.parametrize('question, amount', [
    ('매달 50만 원씩 24개월 적금 상품을 추천해 줘.', 500_000),
    ('내 월 저축 가능액을 기준으로 24개월 적금 상품을 추천해 줘.', 500_000),
    ('내 프로필에 저장된 월 저축 가능액으로 24개월 적금 상품을 추천해 줘.', 500_000),
    ('내 조건에 맞는 24개월 적금 상품을 추천해 줘.', 500_000),
    ('매달 30만 원씩 24개월 적금 상품을 추천해 줘.', 300_000),
])
def test_savings_recommendation_searches_without_optional_cashflow_questions(question, amount):
    supervisor, result, _ = _run(question)

    assert result.next_node == 'plan_validator'
    assert _pending_fields(result) == set()
    assert str(amount) in _plan_text(result)
    assert supervisor.template_gate['template_id'] == 'saving_recommendation'


def test_profile_saved_wording_is_recommendation_not_profile_update():
    assert select_rule('내 프로필에 저장된 월 저축 가능액으로 24개월 적금 상품을 추천해 줘.') == 'saving_recommendation'


def test_explicit_profile_update_wording_remains_profile_update():
    assert select_rule('푸른 적금에 가입했어요. 등록해 줘.') == 'profile_update'


def test_assuming_amount_overrides_saved_capacity_and_only_missing_term_is_asked():
    _, result, _ = _run('매달 100만 원이라고 가정하고 적금 상품을 추천해 줘.')

    assert _pending_fields(result) == {'term_months'}
    assert 'monthly_contribution_krw' not in _pending_fields(result)


def test_actual_capacity_request_selects_capacity_planning():
    question = '내 월급과 생활비를 기준으로 실제 저축 가능액을 계산해 줘.'

    assert select_rule(question) == 'savings_capacity_planning'


def test_saved_capacity_skips_cashflow_questions_on_capacity_recommendation_route():
    question = (
        '\ud604\uc7ac \uc2e4\uc81c\ub85c \ubaa8\uc544\ub454 \uc0ac\uc6a9 \uac00\ub2a5 \uc790\uc0b0\uc740 500\ub9cc \uc6d0\uc774\uc57c. '
        '\uc774 \ub3c8\uacfc \ub9e4\ub2ec \uc800\ucd95\ud560 \uc218 \uc788\ub294 \uae08\uc561\uc744 \uace0\ub824\ud574\uc11c '
        '1\ub144 \ub3d9\uc548 \uc800\ucd95\ud560 \uc218 \uc788\ub294 \uc801\uae08 \uc0c1\ud488\uc744 \ucd94\ucc9c\ud574 \uc918.'
    )

    def read(fields):
        values = {
            CAPACITY_FIELD: 500_000,
            INCOME_FIELD: 2_800_000,
            'available_assets_krw': 5_000_000,
        }
        return {'financial_profile': {
            field.rsplit('.', 1)[1]: values[field.rsplit('.', 1)[1]]
            for field in fields
            if field.startswith('financial_profile.')
            and field.rsplit('.', 1)[1] in values
        }}

    choose, _ = selector(
        'savings_capacity_planning',
        info={'product_types': ['savings']},
    )
    supervisor = Supervisor(
        lambda _: (_ for _ in ()).throw(AssertionError('planning model fallback')),
        SupervisorPorts(
            get_profile_fields=read,
            retrieve_memory=lambda _: {'retrieval_status': 'no_match', 'retrieved': []},
        ),
        adaptive=True,
        semantic_selector=choose,
        semantic_enabled=True,
    )

    result = supervisor.run(_source(question), use_graph=False)

    assert result.next_node == 'plan_validator'
    assert _pending_fields(result) == set()
    assert supervisor.template_gate['template_id'] == 'savings_capacity_planning'
    assert {task['agent'] for task in result.update['execution_plan']['tasks']} == {'fund', 'product'}
    assert result.update['financial_profile']['available_assets_krw'] == 5_000_000
    assert '500000' in _plan_text(result)


def test_saved_capacity_skips_cashflow_questions_in_profile_bridge():
    question = (
        '\ud604\uc7ac \uc2e4\uc81c\ub85c \ubaa8\uc544\ub454 \uc0ac\uc6a9 \uac00\ub2a5 \uc790\uc0b0\uc740 500\ub9cc \uc6d0\uc774\uc57c. '
        '\uc774 \ub3c8\uacfc \ub9e4\ub2ec \uc800\ucd95\ud560 \uc218 \uc788\ub294 \uae08\uc561\uc744 \uace0\ub824\ud574\uc11c '
        '1\ub144 \ub3d9\uc548 \uc800\ucd95\ud560 \uc218 \uc788\ub294 \uc801\uae08 \uc0c1\ud488\uc744 \ucd94\ucc9c\ud574 \uc918.'
    )
    choose, _ = selector('savings_capacity_planning', info={'product_types': ['savings']})
    state = _source(question)
    owner = uuid4()
    profile = _SavedCapacityProfile(owner)
    ports, *_ = bind(state, owner=owner, agent=profile)

    result = Supervisor(
        no_llm,
        ports,
        adaptive=True,
        semantic_selector=choose,
        semantic_enabled=True,
    ).run(state, use_graph=False)

    assert result.next_node == 'plan_validator'
    assert _pending_fields(result) == set()
    assert result.update['financial_profile']['reported_monthly_savings_capacity_krw'] == 500_000


def test_capacity_planning_without_saved_capacity_keeps_cashflow_questions():
    question = (
        '\ud604\uc7ac \uc2e4\uc81c\ub85c \ubaa8\uc544\ub454 \uc0ac\uc6a9 \uac00\ub2a5 \uc790\uc0b0\uc740 500\ub9cc \uc6d0\uc774\uc57c. '
        '\uc774 \ub3c8\uacfc \ub9e4\ub2ec \uc800\ucd95\ud560 \uc218 \uc788\ub294 \uae08\uc561\uc744 \uace0\ub824\ud574\uc11c '
        '1\ub144 \ub3d9\uc548 \uc800\ucd95\ud560 \uc218 \uc788\ub294 \uc801\uae08 \uc0c1\ud488\uc744 \ucd94\ucc9c\ud574 \uc918.'
    )

    def read(fields):
        return {'financial_profile': {
            'monthly_net_income_krw': 2_800_000
            for field in fields
            if field == 'financial_profile.monthly_net_income_krw'
        }}

    choose, _ = selector('savings_capacity_planning', info={'product_types': ['savings']})
    supervisor = Supervisor(
        lambda _: (_ for _ in ()).throw(AssertionError('planning model fallback')),
        SupervisorPorts(
            get_profile_fields=read,
            retrieve_memory=lambda _: {'retrieval_status': 'no_match', 'retrieved': []},
        ),
        adaptive=True,
        semantic_selector=choose,
        semantic_enabled=True,
    )

    result = supervisor.run(_source(question), use_graph=False)

    assert result.next_node == 'ask_user'
    assert _pending_fields(result) == {
        'financial_profile.monthly_living_expenses_krw',
        'financial_profile.monthly_debt_payment_krw',
    }


def test_missing_saved_capacity_asks_only_for_monthly_contribution():
    _, result, _ = _run('내 조건에 맞는 24개월 적금 상품을 추천해 줘.', capacity=None)

    assert _pending_fields(result) == {'monthly_contribution_krw'}


def test_zero_saved_capacity_is_not_used_as_a_contribution():
    _, result, _ = _run('내 조건에 맞는 24개월 적금 상품을 추천해 줘.', capacity=0)

    assert _pending_fields(result) == {'monthly_contribution_krw'}


def test_profile_read_failure_does_not_invent_or_assume_capacity():
    _, result, _ = _run(
        '내 조건에 맞는 24개월 적금 상품을 추천해 줘.',
        profile_failure=True,
    )

    assert _pending_fields(result) == {'monthly_contribution_krw'}


def test_prepared_runtime_projects_saved_capacity_with_profile_provenance():
    request = {
        'template_ids': ['saving_recommendation'],
        'required_information': [
            {'scope': 'template:saving_recommendation', 'field': 'monthly_contribution_krw'},
            {'scope': 'template:saving_recommendation', 'field': 'term_months'},
        ],
    }
    contribution = ('template:saving_recommendation', 'monthly_contribution_krw')
    context = {
        'status': 'needs_user_input',
        'resolved': {
            ('authenticated_profile', 'financial_profile.reported_monthly_savings_capacity_krw'):
                {'scope': 'authenticated_profile',
                 'field': 'financial_profile.reported_monthly_savings_capacity_krw',
                 'value': 500_000, 'source': 'authenticated_profile',
                 'source_ref': 'profile-snapshot-7'},
        },
        'missing': {contribution: 'missing'},
        'questions': [{'id': 'q', 'scope': contribution[0], 'fields': [contribution[1]],
                       'question': '월 납입액을 알려주세요.'}],
    }

    resolved = resolve_saved_savings_capacity(
        context, request, validator=_ValueValidator(), held=set(), provisional=set(),
    )

    assert resolved['resolved'][contribution]['value'] == 500_000
    assert resolved['resolved'][contribution]['source'] == 'derived'
    assert resolved['resolved'][contribution]['source_ref'] == 'profile-snapshot-7'
    assert contribution not in resolved['missing']
    assert resolved['questions'] == []


def test_prepared_runtime_keeps_current_turn_amount_over_saved_capacity():
    contribution = ('template:saving_recommendation', 'monthly_contribution_krw')
    request = {
        'template_ids': ['saving_recommendation'],
        'required_information': [{'scope': contribution[0], 'field': contribution[1]}],
    }
    context = {
        'status': 'ready',
        'resolved': {contribution: {'scope': contribution[0], 'field': contribution[1],
                                   'value': 300_000, 'source': 'current_message',
                                   'source_ref': 'turn-1'}},
        'missing': {}, 'questions': [],
    }

    resolved = resolve_saved_savings_capacity(
        context, request, validator=_ValueValidator(), held=set(), provisional=set(),
    )

    assert resolved is context
    assert resolved['resolved'][contribution]['value'] == 300_000


def test_prepared_runtime_does_not_drop_a_combined_question():
    contribution = ('template:saving_recommendation', 'monthly_contribution_krw')
    request = {
        'template_ids': ['saving_recommendation'],
        'required_information': [
            {'scope': contribution[0], 'field': contribution[1]},
            {'scope': contribution[0], 'field': 'term_months'},
        ],
    }
    question = {'id': 'q', 'scope': contribution[0],
                'fields': [contribution[1], 'term_months'], 'question': '조건을 알려 주세요.'}
    context = {
        'status': 'needs_user_input',
        'resolved': {
            ('authenticated_profile', 'financial_profile.reported_monthly_savings_capacity_krw'):
                {'scope': 'authenticated_profile',
                 'field': 'financial_profile.reported_monthly_savings_capacity_krw',
                 'value': 500_000, 'source': 'authenticated_profile',
                 'source_ref': 'profile-snapshot-7'},
        },
        'missing': {contribution: 'missing',
                    (contribution[0], 'term_months'): 'missing'},
        'questions': [question],
    }

    resolved = resolve_saved_savings_capacity(
        context, request, validator=_ValueValidator(), held=set(), provisional=set(),
    )

    assert resolved is context
    assert resolved['questions'] == [question]


class _SavedCapacityProfile(OfflineProfile):
    capacity = 500_000

    def prepare_context(self, request, *, prior_observations, answer_observations, **context):
        result = super().prepare_context(
            request,
            prior_observations=prior_observations,
            answer_observations=answer_observations,
            **context,
        )
        capacity_field = 'financial_profile.reported_monthly_savings_capacity_krw'
        for requested in request['information_requests']:
            if requested['field'] != capacity_field:
                continue
            result['resolved_information'] = [
                ({**row, 'status': 'available', 'source': 'profile_db', 'value': self.capacity}
                 if row['field'] == capacity_field else row)
                for row in result['resolved_information']
            ]
            result['missing_required_fields'] = [
                row for row in result['missing_required_fields'] if row['field'] != capacity_field
            ]
            result['pending_questions'] = [
                row for row in result['pending_questions'] if row['field'] != capacity_field
            ]
        if not result['pending_questions']:
            result['status'] = 'ready'
        return result


def _savings_graph(state, owner, profile, *, count=1, max_basis=False):
    choose, _ = selector('saving_recommendation')

    def retrieve(request):
        hits = []
        for index in range(count):
            row = catalogue_row(request)
            for target in (row, row['options'][0], row['disclosure']):
                for key in ('id', 'rate_option_id', 'disclosure_id'):
                    if key in target:
                        target[key] = target[key].replace(':001', f':{index+1:03d}')
            if max_basis:
                row['options'][0]['max_rate_basis'] = 'advertised_max_rate'
            row['name'] += str(index)
            row['options'][0]['base_rate'] += index / 10
            hits.append(product_hit(row, AS_OF))
        return {
            'outcome': 'found',
            'facts': [],
            'warnings': [],
            'hits': hits,
        }

    def pick(context):
        return {
            'mode': 'recommendations',
            'needed_fields': [],
            'selected': [
                {'source_id': hit['source_id'], 'reason': 'verified test catalogue row'}
                for hit in context['hits']
            ],
        }

    ports, *_ = bind(state, owner=owner, agent=profile)
    agents = build_search_bindings(product_searcher=retrieve, product_selector=pick)
    agents['fund'] = build_fund_binding(Fund())
    return build_workflow(
        supervisor_factory=lambda: Supervisor(
            no_llm,
            ports,
            adaptive=True,
            semantic_selector=choose,
            semantic_enabled=True,
            strict_runtime=True,
        ),
        agents=agents,
        complete=True,
        fixed_plan_retries=True,
        advice_model=ReplayModel(),
    )


def _calculation_inputs(result):
    return [
        evidence['inputs']
        for output in (result.get('agent_results') or {}).values()
        for evidence in (output.get('data', {}).get('calculation_evidence') or {}).values()
    ]


def _assert_product_and_fund_completed(result):
    agent_results = result.get('agent_results') or {}
    assert agent_results['product_search']['status'] == 'completed'
    assert agent_results['principal_check']['status'] == 'completed'
    assert any(
        output.get('status') == 'completed'
        for task_id, output in agent_results.items()
        if task_id.startswith('candidate__')
    )

    principal = next(
        calculation
        for calculation in agent_results['principal_check']['data']['calculations']
        if calculation.get('tool') == 'calculate_savings_principal'
    )
    assert principal['data']['principal_krw'] == 12_000_000

    evidence = principal
    contribution_provenance = next(
        row for row in evidence['provenance']
        if row.get('field') == 'monthly_contribution_krw'
    )
    assert contribution_provenance['input_source'] == 'derived'
    assert contribution_provenance['derivation'] == 'authenticated_profile_savings_capacity'
    assert contribution_provenance['derived_from'] == [
        'financial_profile.reported_monthly_savings_capacity_krw'
    ]
    assert contribution_provenance['source_ref']


def test_saved_capacity_reaches_product_fund_and_final_response():
    question = '\ub0b4 \uc870\uac74\uc5d0 \ub9de\ub294 24\uac1c\uc6d4 \uc801\uae08 \uc0c1\ud488\uc744 \ucd94\ucc9c\ud574 \uc918.'
    with ConsultationSessions().checkout('profile-savings-e2e') as session:
        state, _ = prepare_turn(session, question)
        owner = uuid4()
        result = _savings_graph(state, owner, _SavedCapacityProfile(owner)).invoke(
            state, config={'recursion_limit': 128}
        )

    assert result['workflow_report']['status'] in {'completed', 'partial'}
    assert not [q for q in result.get('pending_input', []) if q.get('status') == 'pending']
    assert result['final_advice']['validation'] == 'passed'
    _assert_product_and_fund_completed(result)
    inputs = _calculation_inputs(result)
    assert any(
        row.get('monthly_contribution_krw') == 500_000
        and row.get('term_months') == 24
        for row in inputs
    )
    assert any(
        row.get('monthly_contribution_krw') == 500_000
        and row.get('term_months') == 24
        and row.get('monthly_contribution_krw') * row.get('term_months') == 12_000_000
        for row in inputs
    )


@pytest.mark.parametrize('structured', [False, True], ids=['natural-language', 'structured'])
def test_period_followup_resolves_once_and_reaches_fund(structured):
    question = '\ub0b4 \uc870\uac74\uc5d0 \ub9de\ub294 \uc801\uae08 \uc0c1\ud488\uc744 \ucd94\ucc9c\ud574 \uc918.'
    reply = '2\ub144' if not structured else '24\uac1c\uc6d4'
    owner = uuid4()
    profile = _SavedCapacityProfile(owner)
    with ConsultationSessions().checkout('profile-savings-followup') as session:
        first_state, _ = prepare_turn(session, question)
        first = _savings_graph(first_state, owner, profile).invoke(
            first_state, config={'recursion_limit': 128}
        )
        pending = [q for q in first.get('pending_input', []) if q.get('status') == 'pending']
        assert [q['fields'] for q in pending] == [['term_months']]
        commit_turn(session, question, first, first['workflow_report']['response'])

        answers = {pending[0]['id']: {'term_months': 24}} if structured else None
        resumed_state, partial = prepare_turn(
            session,
            reply,
            answers=answers,
            clarification_reply=True,
        )
        assert not partial
        resolved = [q for q in resumed_state['pending_input'] if q['id'] == pending[0]['id']]
        assert resolved and resolved[0]['status'] == 'resolved'
        assert resolved[0]['answers']['term_months'] == 24

        result = _savings_graph(resumed_state, owner, profile).invoke(
            resumed_state, config={'recursion_limit': 128}
        )

    assert result['workflow_report']['status'] in {'completed', 'partial'}
    assert not [q for q in result.get('pending_input', []) if q.get('status') == 'pending']
    assert result['final_advice']['validation'] == 'passed'
    _assert_product_and_fund_completed(result)
    assert any(
        row.get('monthly_contribution_krw') == 500_000 and row.get('term_months') == 24
        for row in _calculation_inputs(result)
    )



@pytest.mark.parametrize('question, amount, term', [
    ('지난번 유럽 여행 경비 상담에서 이번에는 1년 동안 매달 40만 원씩 납입하는 조건으로 다시 추천해 줘.', '40만 원', '1년'),
    ('기존 적금에 가입 중이야. 이번에는 1년 동안 매달 40만 원씩 납입하는 조건으로 다시 추천해 줘.', '40만 원', '1년'),
    ('기존 적금에 가입 중이야. 매월 35만원씩 12개월 적금으로 추천 부탁해요.', '35만원', '12개월'),
])
def test_current_contribution_reaches_each_maturity(question, amount, term):
    from tests.test_template_scoped_inputs import profile
    owner = uuid4()
    account = _SavedCapacityProfile(owner)
    account.capacity = 700_000
    account.scoped_model = profile(owner, amount, term).scoped_model
    with ConsultationSessions().checkout('current-savings') as session:
        state, _ = prepare_turn(session, question)
        result = _savings_graph(state, owner, account, count=3).invoke(state, config={'recursion_limit': 128})
    assert not result.get('pending_input')
    assert result['final_advice']['validation'] == 'passed'
    expected = 400_000 if amount == '40만 원' else 350_000
    assert result['agent_results']['principal_check']['data']['calculations'][0]['data']['principal_krw'] == expected * 12
    rows = [row for row in _calculation_inputs(result) if 'annual_rate_pct' in row]
    assert sorted(float(row['annual_rate_pct']) for row in rows) == [3, 3.1, 3.2]
    assert all(row['monthly_contribution_krw'] == expected and row['term_months'] == 12 for row in rows)
    maturities = [calc['data'] for output in result['agent_results'].values()
                  for calc in output['data'].get('calculations', [])
                  if calc['tool'] == 'calculate_savings_maturity']
    # Simple interest, month-end payments earn a total of 11+10+...+0 months.
    interest = [expected * rate * 66 // 12000 for rate in (30, 31, 32)]
    assert sorted(row['gross_interest_krw'] for row in maturities) == interest
    assert sorted(row['gross_maturity_krw'] for row in maturities) == [12 * expected + i for i in interest]
    assert not result.get('financial_profile_changes')


def test_holding_only_is_not_a_new_contribution():
    from agent.consultation.scope import bind_recommendation_inputs, update_context
    from agent.consultation.context import field_info

    question = '12개월 적금에 매월 40만원씩 납입 중이야. 다른 적금도 추천해 줘.'
    context = update_context({'turn_id': 't'}, question)
    data = {'resolved': {}, 'source_quotes': {}, 'source_spans': {}}
    for field, value, quote in [('monthly_contribution_krw', 400_000, '40만원'), ('term_months', 12, '12개월')]:
        key = ('template:saving_recommendation', field)
        data['resolved'][key] = {'source': 'current_message', 'value': value}
        data['source_quotes'][key] = quote
        start = question.index(quote)
        data['source_spans'][key] = (start, start + len(quote))
    assert not bind_recommendation_inputs(context, data, question, 't')
    assert 'new_savings:monthly_contribution_krw' not in context['scoped_registry']['facts']
    assert field_info('monthly_contribution_krw')[0] == '월 납입액'
    assert field_info('financial_profile.reported_monthly_savings_capacity_krw')[0] == '월 저축 가능액'


@pytest.mark.parametrize('request_text, max_basis, expected_rate', [
    ('18개월 동안, 월 27만원씩 적금 추천해줘', False, 3),
    ('월 27만원씩. 기간은 18개월로 추천해줘', False, 3),
    ('월 27만원씩 18개월로, 최고금리로 계산해줘', True, 4),
    ('18개월 동안 월 27만원씩 최고금리로 계산해서 적금 추천해줘', False, None),
])
def test_scoped_savings_preserve_qualifiers(request_text, max_basis, expected_rate):
    from tests.test_template_scoped_inputs import profile

    owner = uuid4()
    account = _SavedCapacityProfile(owner)
    account.scoped_model = profile(owner, '27만원', '18개월').scoped_model
    with ConsultationSessions().checkout('qualifiers') as session:
        state, _ = prepare_turn(session, '기존 적금에 가입 중이야. ' + request_text)
        result = _savings_graph(state, owner, account, max_basis=max_basis).invoke(
            state, config={'recursion_limit': 128})
    assert not result.get('pending_input')
    assert result['final_advice']['validation'] == 'passed'
    calculation, = [calc for output in result['agent_results'].values()
                    for calc in output['data'].get('calculations', [])
                    if calc['tool'] == 'calculate_savings_maturity']
    if expected_rate is None:
        assert calculation['status'] == 'needs_input'
        assert calculation['issues'][0]['field'] == 'max_rate_basis'
    else:
        assert calculation['data']['principal_krw'] == 270_000 * 18
        assert calculation['data']['gross_interest_krw'] == 270_000 * 153 * expected_rate // 1200


def test_verified_offsets_separate_identical_amounts_and_conflicting_rate_preferences():
    from agent.consultation.scope import bind_recommendation_inputs, projected_quotes, update_context

    holding = '기본금리 기준 매달 27만원씩 기존 적금에 납입 중이야.'
    request = '18개월 동안, 매달 27만원씩 최고금리로 추천해 줘.'
    question = holding + ' ' + request
    context = update_context({'turn_id': 't'}, question)
    data = {'resolved': {}, 'source_quotes': {}, 'source_spans': {}}
    for field, value, quote in [('monthly_contribution_krw', 270_000, '27만원'), ('term_months', 18, '18개월')]:
        key = ('template:saving_recommendation', field)
        data['resolved'][key] = {'source': 'current_message', 'value': value}
        data['source_quotes'][key] = quote
        start = question.index(quote)
        data['source_spans'][key] = (start, start + len(quote))
    assert not bind_recommendation_inputs(context, data, question, 't')
    start = question.rindex('27만원')
    data['source_spans']['template:saving_recommendation', 'monthly_contribution_krw'] = (start, start + len('27만원'))
    assert bind_recommendation_inputs(context, data, question, 't')
    registry = context['scoped_registry']
    payload = {'consultation_inputs': {'monthly_contribution_krw': registry['facts']['new_savings:monthly_contribution_krw']},
               'source_quotes': ['다른 상담에서 기본금리로 해줘', question], 'candidate_scope': {'candidate_id': 'c'}}
    quote, = projected_quotes(payload, registry)
    assert '최고금리' in quote and '기본금리' not in quote and '기존 적금' not in quote


@pytest.mark.parametrize('question, reply, monthly', [
    ('기존 적금에 가입 중인데 이번에는 매달 27만원씩 18개월 적금 추천해줘.', None, 270_000),
    ('기존 적금에 가입 중이야. 월 27만원씩 적금을 추천해줘.', '18개월', 270_000),
    ('기존 적금에 가입 중이야. 18개월 적금 추천해줘.', None, 700_000),
    ('기존 적금에 가입 중이야. 적금을 추천해줘.', '18개월', 700_000),
    ('매달 27만원씩 18개월 적금 추천해줘. 최고금리는 적용하지 마.', None, 270_000),
    ('기존 적금에 가입 중이야. 기존 상품은 최고금리였어. 월 27만원씩 18개월 적금 추천해줘.', None, 270_000),
    ('기존 적금에 가입 중이야. 월 27만원씩 18개월 적금 추천해줘. 최고금리 말고 기본금리로 계산해.', None, 270_000),
    ('기존 적금에 가입 중이야. 월 27만원씩 18개월 적금 추천해줘. 최대 금리는 빼고 계산해줘.', None, 270_000),
])
def test_recommendation_preserves_verified_basis_across_turns(question, reply, monthly):
    from tests.test_template_scoped_inputs import profile

    owner = uuid4()
    account = _SavedCapacityProfile(owner)
    account.capacity = 700_000
    account.scoped_model = profile(owner, '27만원', '18개월').scoped_model

    def invoke(state):
        return _savings_graph(state, owner, account, max_basis=True).invoke(state, config={'recursion_limit': 128})

    with ConsultationSessions().checkout('basis') as session:
        state, _ = prepare_turn(session, question)
        result = invoke(state)
        if reply:
            assert [p['fields'] for p in result['pending_input'] if p['status'] == 'pending'] == [['term_months']]
            commit_turn(session, question, result, result['workflow_report']['response'])
            state, _ = prepare_turn(session, reply, clarification_reply=True)
            result = invoke(state)
    assert not any(p['status'] == 'pending' for p in result.get('pending_input', []))
    assert result['final_advice']['validation'] == 'passed'
    maturity, = [c['data'] for a in result['agent_results'].values()
                 for c in a['data'].get('calculations', []) if c['tool'] == 'calculate_savings_maturity']
    interest = monthly * 153 * 3 // 1200
    assert maturity['gross_interest_krw'] == interest
    assert maturity['gross_maturity_krw'] == monthly * 18 + interest
    answer = result['workflow_report']['response']['answer']
    assert f'{interest:,}원' in answer
    assert f'{monthly * 18 + interest:,}원' in answer
    assert '우대 최고금리 충족을 전제로' not in answer


@pytest.mark.parametrize('profile_value, expected', [(700_000, True), (400_000, False), (None, False)])
def test_resumed_budget_must_still_match_authenticated_profile(profile_value, expected):
    from agent.consultation.scope import bind_recommendation_inputs, update_context

    query = '기존 적금에 가입 중이야. 새로 추천해줘.'
    context = update_context({'turn_id': 'original'}, query)
    amount = 'monthly_contribution_krw'
    capacity = 'financial_profile.reported_monthly_savings_capacity_krw'
    scope = 'template:saving_recommendation'
    context['facts'] = {
        amount: {'value': 700_000, 'source': 'derived', 'source_ref': 'previous-profile',
                 'derivation': 'authenticated_profile_savings_capacity', 'derived_from': [capacity]},
        'term_months': {'value': 24, 'source': 'user_reported', 'quote': '2년', 'source_turn_id': 'reply'},
    }
    resolved = {
        (scope, amount): {'source': 'derived', 'value': 700_000, 'source_ref': 'reply'},
        (scope, 'term_months'): {'source': 'user_confirmation', 'value': 24, 'source_ref': 'pending-term'},
    }
    if profile_value is not None:
        resolved['authenticated_profile', capacity] = {'source': 'authenticated_profile', 'value': profile_value}
    data = {'resolved': resolved, 'source_quotes': {}}
    assert bool(bind_recommendation_inputs(context, data, query, 'reply')) is expected
    facts = context['scoped_registry']['facts']
    assert ('new_savings:' + amount in facts) is expected
    if expected:
        assert facts['new_savings:' + amount]['source_ref'] == 'previous-profile'
        assert facts['new_savings:term_months']['source_turn_id'] == 'reply'
