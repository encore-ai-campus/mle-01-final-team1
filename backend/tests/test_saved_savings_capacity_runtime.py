from copy import deepcopy
import pytest
from agent.consultation.context import collect_context
from agent.supervisor.supervisor_main import Supervisor
from agent.supervisor.tools.ports import SupervisorPorts

FIELD = 'reported_monthly_savings_capacity_krw'

def source(question):
    return {'messages': [{'role': 'user', 'content': question}], 'phase': 'planning',
            'consultation_id': 'capacity-test', 'turn_id': 'turn-1', 'memory': {},
            'consultation_context': collect_context({}, question, 'turn-1', first=True)}

def run(question, saved):
    def read(fields):
        return {'financial_profile': {FIELD: saved} if 'financial_profile.' + FIELD in fields else {}}
    sup = Supervisor(lambda _: (_ for _ in ()).throw(AssertionError('unexpected model')), SupervisorPorts(
        get_profile_fields=read, retrieve_memory=lambda _: {'retrieval_status':'no_match','retrieved':[]}), adaptive=True)
    return sup.run(source(question), use_graph=False)

def test_saved_capacity_replaces_question():
    result = run('저한테 맞는 적금 추천해줘', 500000)
    fields = {f for q in result.update['pending_input'] for f in q['fields']}
    assert 'monthly_contribution_krw' not in fields
    assert 'term_months' in fields

def test_missing_capacity_is_still_asked():
    result = run('저한테 맞는 적금 추천해줘', None)
    assert 'monthly_contribution_krw' in {f for q in result.update['pending_input'] for f in q['fields']}

def test_explicit_amount_overrides_profile_in_plan():
    result = run('매달 30만원씩 2년 동안 적금 추천해줘', 500000)
    assert result.next_node == 'plan_validator'
    tasks = result.update['execution_plan']['tasks']
    assert any('300000' in task['objective'] for task in tasks)
    assert all('500000' not in task['objective'] for task in tasks)

def test_saved_capacity_is_used_in_plan_when_period_is_given():
    result = run('2년 동안 적금 추천해줘', 500000)
    assert result.next_node == 'plan_validator'
    assert any('500000' in task['objective'] for task in result.update['execution_plan']['tasks'])

def test_profile_read_failure_does_not_invent_capacity():
    def fail(_):
        raise RuntimeError('unavailable')
    sup = Supervisor(lambda _: (_ for _ in ()).throw(AssertionError('unexpected model')), SupervisorPorts(
        get_profile_fields=fail, retrieve_memory=lambda _: {'retrieval_status':'no_match','retrieved':[]}), adaptive=True)
    result = sup.run(source('저한테 맞는 적금 추천해줘'), use_graph=False)
    assert 'monthly_contribution_krw' in {f for q in result.update['pending_input'] for f in q['fields']}
