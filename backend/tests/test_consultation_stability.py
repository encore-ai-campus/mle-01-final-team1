"""Regression suite: scope-local fields, explicit intake, and existing graph/API.

The small policy-unit tests inject scalar validation to isolate the routing logic.
Tests marked by importorskip exercise the real repository, not a copied graph.
No API keys, live LLM, Neo4j or DB calls are required for these tests.
"""
from __future__ import annotations

from copy import deepcopy
from uuid import uuid4

import pytest

import agent.consultation.requirements as req


@pytest.fixture
def policy(monkeypatch):
    """Isolate availability/scope from project validators for portable unit tests."""
    paths = {'age': 'basic_profile.age', 'birth_date': 'basic_profile.birth_date',
             'region_sido': 'basic_profile.region_sido', 'region_sigungu': 'basic_profile.region_sigungu',
             'owns_home': 'basic_profile.owns_home', 'monthly_net_income_krw': 'financial_profile.monthly_net_income_krw',
             'monthly_living_expenses_krw': 'financial_profile.monthly_living_expenses_krw'}
    def path(field):
        return paths.get(field, field if field in paths.values() else None)
    def name(field):
        return path(field) or {'saving_period_months': 'term_months'}.get(field, field)
    def scalar(field, value):
        return value is not None and not isinstance(value, (dict, list, tuple, set)) and value != ''
    def valid(field, row, facts):
        return isinstance(row, dict) and row.get('source') == 'user_reported' and scalar(field, row.get('value')) and (field != 'age' or row.get('self_reported') is True)
    def reported(ctx):
        return {path(k).split('.')[1]: r['value'] for k, r in (ctx or {}).get('facts', {}).items()
                if path(k) and valid(k, r, {})}
    monkeypatch.setattr(req, '_profile_path', path)
    monkeypatch.setattr(req, '_name', name)
    monkeypatch.setattr(req, '_scalar', scalar)
    monkeypatch.setattr(req, '_valid_consultation', valid)
    monkeypatch.setattr(req, 'reported_profile_values', reported)


def fact(value, **kw):
    return {'value': value, 'source': 'user_reported', **kw}


def task(tid='t', run='r', sid=None, agent='fund'):
    return {'task_id': tid, 'run_id': run, 'scenario_id': sid, 'agent': agent}


def payload(**kw):
    return {'run_id': 'r', 'plan_revision': 2, 'scenario_id': None, **kw}


def state_with_manifest(manifest, **kw):
    return {'execution_plan': {'revision': 2},
            'workflow_report': {'input_availability': {'t': manifest}}, **kw}


EMPTY = {'data': {'missing_requirements': []}}


def test_delivered_zero_false_and_no_values_in_manifest(policy):
    p = payload(consultation_inputs={'initial_savings_krw': fact(0), 'term_months': fact(24),
                                    'monthly_contribution_krw': fact(500000)},
                profile_view={'basic_profile': {'owns_home': False}, 'financial_profile': {'monthly_net_income_krw': 3100000}})
    manifest = req.delivery_manifest(p, 'fund')
    assert set(manifest['fields']) == {'initial_savings_krw', 'term_months', 'monthly_contribution_krw',
                                       'basic_profile.owns_home', 'financial_profile.monthly_net_income_krw'}
    assert '3100000' not in repr(manifest) and '500000' not in repr(manifest)
    s = state_with_manifest(manifest)
    assert req.input_state(s, task(), 'initial_savings_krw', EMPTY) == 'delivered'
    assert req.input_state(s, task(), 'monthly_net_income_krw', EMPTY) == 'delivered'
    assert req.input_state(s, task(), 'saving_period_months', EMPTY) == 'delivered'
    assert req.input_state(s, task(), 'basic_profile.owns_home', EMPTY) == 'delivered'


def test_absent_null_blank_and_ambiguous_age_are_not_available(policy):
    p = payload(consultation_inputs={'age': fact(29), 'term_months': fact(None)},
                profile_view={'financial_profile': {'monthly_net_income_krw': None}, 'basic_profile': {'region_sido': ''}})
    manifest = req.delivery_manifest(p, 'product')
    assert manifest['fields'] == []
    for field in ('basic_profile.birth_date', 'term_months', 'monthly_net_income_krw', 'region_sido'):
        assert req.input_state(state_with_manifest(manifest), task(agent='product'), field, EMPTY) == 'missing'


def test_resolved_answer_in_exact_scope(policy):
    p = payload(extra_answers={'q': {'monthly_net_income_krw': 3000000}})
    s = state_with_manifest(req.delivery_manifest(p, 'fund'))
    assert req.input_state(s, task(), 'financial_profile.monthly_net_income_krw', EMPTY) == 'delivered'
    assert req.input_state(s, task(run='different'), 'monthly_net_income_krw', EMPTY) == 'missing'
    assert req.input_state(s, task(run='different'), 'monthly_net_income_krw', EMPTY,
                           scoped_answers={'q': {'monthly_net_income_krw': 3000000}}) == 'available_upstream'


@pytest.mark.parametrize('changed', ['run', 'revision', 'scenario', 'task'])
def test_stale_manifest_is_not_reused(changed, policy):
    m = req.delivery_manifest(payload(consultation_inputs={'term_months': fact(24)}), 'fund')
    s = state_with_manifest(m)
    t = task()
    if changed == 'run': t['run_id'] = 'r2'
    if changed == 'revision': s['execution_plan']['revision'] = 3
    if changed == 'scenario': t['scenario_id'] = 'b'
    if changed == 'task': t['task_id'] = 'other'
    assert req.current_manifest(s, t) is None
    assert req.input_state(s, t, 'term_months', EMPTY) == 'missing'


def test_actual_profile_missing_from_projection_is_not_user_missing(policy):
    s = state_with_manifest(req.delivery_manifest(payload(), 'fund'),
                            financial_profile={'monthly_net_income_krw': 2800000, 'monthly_living_expenses_krw': None})
    assert req.input_state(s, task(), 'financial_profile.monthly_net_income_krw', EMPTY) == 'available_upstream'
    assert req.input_state(s, task(), 'financial_profile.monthly_living_expenses_krw', EMPTY) == 'missing'


def test_no_common_private_profile_broadcast_in_branched_plan(policy):
    s = {'execution_plan': {'revision': 2}, 'scenario_state': {'scenarios': [
        {'id': 'a', 'overrides': {'monthly_net_income_krw': 3000000}},
        {'id': 'b', 'overrides': {}}]}, 'financial_profile': {'monthly_net_income_krw': None}}
    field = 'financial_profile.monthly_net_income_krw'
    assert req.input_state(s, task(sid='a'), field, EMPTY) == 'available_upstream'
    assert req.input_state(s, task(sid='b'), field, EMPTY) == 'missing'
    assert req.input_state(s, task(sid=None, agent='product'), field, EMPTY) == 'missing'
    assert req.input_state(s, task(sid='unknown'), field, EMPTY) == 'missing'


def test_explicit_invalid_value_can_be_corrected(policy):
    m = req.delivery_manifest(payload(consultation_inputs={'monthly_contribution_krw': fact(0)}), 'fund')
    out = {'data': {'missing_requirements': [{'field': 'monthly_contribution_krw', 'source': 'input', 'reason': 'greater_than'}]}}
    assert req.input_state(state_with_manifest(m), task(), 'monthly_contribution_krw', out) == 'invalid'


def test_search_age_equivalence_only_for_search(policy):
    p = payload(profile_view={'basic_profile': {'age': 29}})
    for agent in ('product', 'policy'):
        assert 'basic_profile.birth_date' in req.delivery_manifest(p, agent)['fields']
    assert 'basic_profile.birth_date' not in req.delivery_manifest(p, 'fund')['fields']


def test_reported_profile_is_temporary_and_drops_conflicting_location(policy):
    original = {'basic_profile': {'birth_date': '1997-01-01', 'region_sido': '서울', 'region_sigungu': '강남구'},
                'intent': {'supplied_values': {'monthly_net_income_krw': 2500000}},
                'consultation_context': {'facts': {'age': fact(29, self_reported=True), 'region_sido': fact('부산')}}}
    before = deepcopy(original)
    projected = req.project_reported_profile(original, task(agent='product'), branched=False)
    assert projected['intent']['supplied_values'] == {'monthly_net_income_krw': 2500000, 'age': 29, 'region_sido': '부산'}
    assert 'birth_date' not in projected['basic_profile'] and 'region_sigungu' not in projected['basic_profile']
    assert original == before
    assert req.project_reported_profile(original, task(sid='a'), branched=True) is original
    assert req.project_reported_profile(original, {**task(agent='product'), 'search_spec': {'mode': 'facts'}}, branched=False) is original


@pytest.mark.parametrize('target,origin', [('supervisor','supervisor_required_input'), ('profile','profile_required_input'), ('t','agent_required_input')])
def test_clarification_origin(target, origin):
    result = {'pending_input': [{'target': target, 'status': 'pending'}]}
    assert req.clarification_origin(result, 'waiting_for_user') == origin
    assert req.clarification_origin(result, 'completed') is None
    assert req.clarification_origin({'workflow_report': {'intake_only': True}}, 'waiting_for_user') == 'clarification_resume'


def test_manifest_failure_is_not_fatal(monkeypatch):
    def fail(*args, **kw):
        raise ValueError('bad diagnostic')
    monkeypatch.setattr(req, '_delivery_manifest', fail)
    assert req.delivery_manifest(payload(), 'fund') is None


def test_actual_main_scalar_and_scope_contract():
    pytest.importorskip('agent.consultation.context')
    pytest.importorskip('agent.supervisor.tools.profile_fields')
    facts = {'monthly_contribution_krw': fact(500000), 'term_months': fact(24),
             'initial_savings_krw': fact(0), 'age': fact(29, self_reported=True),
             'region_sido': fact('서울특별시'), 'household_size': fact(1)}
    m = req.delivery_manifest(payload(consultation_inputs=facts,
                                      profile_view={'financial_profile': {'monthly_net_income_krw': 0},
                                                    'basic_profile': {'owns_home': False}}), 'product')
    assert m and {'monthly_contribution_krw', 'term_months', 'initial_savings_krw', 'basic_profile.birth_date',
                  'financial_profile.monthly_net_income_krw', 'basic_profile.owns_home'} <= set(m['fields'])
    assert req.reported_profile_values({'facts': facts}) == {'age': 29, 'region_sido': '서울특별시', 'household_size': 1}
    assert req.reported_profile_values({'facts': {'age': fact(29), 'initial_savings_krw': fact(0)}}) == {}
    assert req.input_state(state_with_manifest(m), task(agent='product'), 'monthly_budget_krw', EMPTY) == 'missing'


def _actual_chat(monkeypatch):
    chat = pytest.importorskip('api.chat')
    from agent.supervisor.tools.ports import SupervisorPorts
    monkeypatch.setattr(chat, 'bind_authenticated_ports', lambda **kw: SupervisorPorts())
    monkeypatch.setattr(chat, 'finish_turn', lambda *a, **kw: None)
    monkeypatch.setattr(chat, 'commit_turn', lambda *a, **kw: None)
    monkeypatch.setattr(chat, 'publish_actions', lambda *a, **kw: None)
    import api.contract_suggestions as suggestions
    monkeypatch.setattr(suggestions, 'collect_suggestions', lambda *a, **kw: [])
    seen = []
    real_prepare_turn = chat.prepare_turn
    def prepare(session, question, **kw):
        seen.append(question)
        return real_prepare_turn(session, question, **kw)
    monkeypatch.setattr(chat, 'prepare_turn', prepare)
    completed = {'workflow_report': {'status': 'completed', 'response': {'answer': 'verified', 'candidate_cards': [], 'comparisons': [], 'dashboard': None}},
                 'final_advice': {'validation': 'passed', 'advice_id': 'advice_1'}}
    monkeypatch.setattr(chat, 'invoke_consultation', lambda *a, **kw: deepcopy(completed))
    chat.sessions._sessions.clear()
    return chat, {'user_id': str(uuid4())}, seen, completed


RICH = '저는 29세 직장인이고 세후 월급은 280만 원입니다. 매달 50만 원씩 2년 동안 저축할 적금 추천해줘.'


def test_actual_chat_rich_normal_request_skips_preflight(monkeypatch):
    chat, user, seen, _ = _actual_chat(monkeypatch)
    def forbidden(*a, **kw):
        pytest.fail('normal advice must not enter the separate confirmation workflow or save')
    monkeypatch.setattr(chat, 'prepare_consultation_confirmation', forbidden)
    monkeypatch.setattr(chat, 'save_confirmed_profile_fields', forbidden)
    result = chat.chat(chat.ChatRequest(message=RICH), current_user=user)
    assert result['status'] == 'completed' and seen == [RICH]


def _explicit_confirmation(chat, user, monkeypatch):
    conf = {'type': 'consultation_inputs', 'original_question': RICH,
            'fields': {'monthly_net_income_krw': 2800000}, 'labels': {'monthly_net_income_krw': '월급'},
            'profile_candidates': [{'field': 'monthly_net_income_krw', 'value': 2800000, 'approval_supported': True}],
            'consultation_only': [], 'save_consent_required': True}
    monkeypatch.setattr(chat, 'prepare_consultation_confirmation', lambda *a, **kw: {'confirmation': conf, 'pending_input': []})
    result = chat.chat(chat.ChatRequest(message=RICH, request_profile_confirmation=True), current_user=user)
    assert result['status'] == 'waiting_for_user'
    assert result['execution']['clarification_origin'] == 'api_profile_confirmation'
    return result['consultation_id']


def test_actual_chat_consult_only_uses_server_question_without_save(monkeypatch):
    chat, user, seen, _ = _actual_chat(monkeypatch)
    sid = _explicit_confirmation(chat, user, monkeypatch)
    monkeypatch.setattr(chat, 'save_confirmed_profile_fields', lambda *a, **kw: pytest.fail('consult_only must not save'))
    result = chat.chat(chat.ChatRequest(message='replaced by client', consultation_id=sid, confirmation_action='consult_only'), current_user=user)
    assert result['status'] == 'completed' and seen == [RICH]


def test_actual_chat_retry_does_not_repeat_successful_save(monkeypatch):
    chat, user, seen, completed = _actual_chat(monkeypatch)
    sid = _explicit_confirmation(chat, user, monkeypatch)
    saves = []
    monkeypatch.setattr(chat, 'save_confirmed_profile_fields', lambda *a, **kw: saves.append(True) or {'status': 'approved'})
    monkeypatch.setattr(chat, 'invoke_consultation', lambda *a, **kw: {'phase': 'failed', 'workflow_report': {'status': 'failed'}})
    body = chat.ChatRequest(message='retry', consultation_id=sid, confirmation_action='confirm')
    assert chat.chat(body, current_user=user)['status'] == 'failed'
    monkeypatch.setattr(chat, 'invoke_consultation', lambda *a, **kw: deepcopy(completed))
    assert chat.chat(body, current_user=user)['status'] == 'completed'
    assert saves == [True] and seen == [RICH, RICH]


def test_actual_main_workflow_known_vs_missing_profile():
    pytest.importorskip('langgraph')
    from agent.supervisor import Supervisor
    from agent.supervisor.runtime import make_input
    from agent.graph.workflow import AgentBinding, build_workflow, profile_view_for_task
    from agent.graph.execution_policy import ExecutionBudget
    from agent.node_agents.final_advice_agent.testing.fixtures import ReplayModel
    decision = {'kind': 'submit_plan', 'reason': '원금 계산 검증',
                'intent': {'purpose': '원금 계산', 'operation': 'new', 'supplied_values': {}, 'profile_update_status': 'not_needed'},
                'execution_plan': {'tasks': [{'task_id': 'test_fund', 'agent': 'fund', 'objective': '원금 계산에 필요한 정보 점검', 'scenario_id': None, 'depends_on': []}]}}
    def invoke(p, config):
        field = 'financial_profile.monthly_net_income_krw'
        return {**{k: p[k] for k in ('task_id', 'run_id', 'plan_revision', 'scenario_id')},
                'status': 'needs_input', 'summary': 'input check', 'data': {'missing_requirements': [{'field': field, 'source': 'profile', 'reason': 'missing'}]},
                'evidence_refs': [], 'warnings': [], 'needed_fields': [field]}
    def build():
        return build_workflow(supervisor_factory=lambda: Supervisor(decide=lambda _: deepcopy(decision)),
                              agents={'fund': AgentBinding(prepare=lambda s,t: {'profile_view': profile_view_for_task(s,t,'fund')}, invoke=invoke)},
                              complete=True, max_execution_replans=0, max_advice_repairs=0, advice_model=ReplayModel())
    for known in (True, False):
        initial = make_input({'financial_profile': {'monthly_net_income_krw': 2800000 if known else None}}, '월 저축 원금을 알려주세요.')
        result = build().invoke(initial, config={'recursion_limit': 128, 'configurable': {'execution_budget': ExecutionBudget(seconds=30,max_calls=1)}})
        pending = [q for q in result.get('pending_input') or [] if q.get('status')=='pending']
        if known:
            assert not any('financial_profile.monthly_net_income_krw' in q.get('fields',[]) for q in pending)
            assert 'financial_profile.monthly_net_income_krw' in result['workflow_report']['input_availability']['test_fund']['fields']
        else:
            assert result['phase']=='waiting_for_user'
            assert any('financial_profile.monthly_net_income_krw' in q.get('fields',[]) for q in pending)


def test_literal_dotted_answer_path_and_false_zero():
    answers = {'q1': {'financial_profile.monthly_net_income_krw': 0,
                      'basic_profile.owns_home': False, 'term_months': 24},
               'q2': {'term_months': 12}}
    assert req.read_scoped_answer(answers, 'q1.financial_profile.monthly_net_income_krw') == 0
    assert req.read_scoped_answer(answers, 'q1.basic_profile.owns_home') is False
    assert req.read_scoped_answer(answers, 'q1.term_months') == 24
    assert req.read_scoped_answer(answers, 'q2.term_months') == 12
    with pytest.raises(KeyError): req.read_scoped_answer(answers, 'q2.financial_profile.monthly_net_income_krw')
    with pytest.raises(ValueError): req.read_scoped_answer(answers, 'q1')


def test_actual_fund_resolves_literal_profile_answer():
    manager_module = pytest.importorskip('agent.node_agents.fund_agent.runtime.tool_manager')
    manager = manager_module.ToolManager.__new__(manager_module.ToolManager)
    manager.request = {'extra_answers': {'q1': {'financial_profile.monthly_net_income_krw': 2800000}}}
    provenance = []
    ref = 'extra_answers.q1.financial_profile.monthly_net_income_krw'
    assert manager.resolve({'ref': ref}, 'monthly_net_income_krw', provenance) == 2800000
    assert provenance == [{'field': 'monthly_net_income_krw', 'ref': ref}]
