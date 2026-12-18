"""Real graph / transport interfaces; no live model calls or real data writes."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from io import StringIO
import json
from threading import Barrier
from types import SimpleNamespace

import pytest

from agent.graph.execution_policy import ExecutionBudget, budget_scope
from agent.nodes.guardrail_hooks import GuardrailHooks


def test_graph_pass_slots_preserve_financial_output():
    # Existing integration fixtures already exercise real graph + Fund + validation.
    from test_consultation_workflow import build, decision, run, task

    result = run(build(decision(task())))
    report = result['workflow_report']
    stages = [s['stage'] for s in report['stages']]
    assert stages.index('entry') < stages.index('input_guardrail') < stages.index('supervisor')
    assert stages.index('output_guard') < stages.index('renderer') < stages.index('output_guardrail')
    assert stages.count('input_guardrail') == stages.count('output_guardrail') == 1
    assert report['guardrails']['input']['mode'] == report['guardrails']['output']['mode'] == 'placeholder'
    assert report['status'] == 'completed'
    assert result['final_advice']['validation'] == 'passed'
    assert 1200000 in [m['value'] for m in result['agent_results']['fund']['data']['metrics']]


def test_input_block_does_not_call_supervisor():
    from agent.graph.workflow import build_workflow
    from agent.supervisor.runtime import make_input

    def forbidden():
        pytest.fail('Blocked input must not call Supervisor')

    graph = build_workflow(supervisor_factory=forbidden, complete=True)
    result = graph.invoke(make_input(None, 'normal test question'), config={'configurable': {
        'guardrail_hooks': GuardrailHooks(input_check=lambda _: False)}})
    assert result['phase'] == 'failed'
    assert result['final_advice'] is None
    assert result['workflow_report']['guardrails']['input']['status'] == 'block'
    assert 'supervisor' not in [s['stage'] for s in result['workflow_report']['stages']]


def test_output_block_prevents_delivering_financial_result():
    from test_consultation_workflow import build, decision, task
    from agent.supervisor.runtime import make_input

    graph = build(decision(task()))
    seen = []

    def reject(response):
        seen.append(response['answer'])
        return False

    result = graph.invoke(make_input(None, '매월 십만원을 일년 저축하면 원금은 얼마인가요?'),
                          config={'configurable': {'guardrail_hooks': GuardrailHooks(output_check=reject)}})
    assert len(seen) == 1
    report = result['workflow_report']
    assert report['output_guard']['status'] == 'passed'  # not bypassed
    assert report['guardrails']['output']['status'] == 'block'
    assert report['status'] == 'failed' and result['final_advice'] is None
    assert report['response']['answer'] != seen[0]


def test_questions_also_pass_delivery_slot():
    from test_consultation_workflow import build, run

    decision = {'kind': 'ask_user', 'reason': 'income', 'pending_input': [
        {'question': '세후 월 소득은 얼마인가요?', 'fields': ['financial_profile.monthly_net_income_krw'], 'target': 'profile'}]}
    result = run(build(decision), '내 자산 계획을 만들어줘')
    report = result['workflow_report']
    assert report['status'] == 'waiting_for_user'
    assert report['response']['questions']
    assert report['stages'][-1]['stage'] == 'output_guardrail'
    assert report['guardrails']['output']['status'] == 'pass'


def test_planner_repair_attempts_are_budgeted_and_standalone_unrestricted(monkeypatch):
    from agent.node_agents.search import planner

    spec = {'mode': 'recommendations', 'product_types': ['savings']}
    good = {'status': 'completed', 'output': [{'type': 'function_call', 'name': 'build_search_plan',
            'arguments': json.dumps({'search_specs': [spec], 'supplied_profile': {}, 'clarification': ''})}]}
    attempts = []

    @contextmanager
    def opener(req, *, timeout):
        attempts.append(timeout)
        # Invalid JSON triggers the existing contract repair, valid on second attempt.
        yield StringIO('not JSON' if len(attempts) % 2 else json.dumps(good))

    monkeypatch.setattr(planner, 'urlopen', opener)
    model = SimpleNamespace(model='fixture', api_key='not-a-real-key', timeout=45)
    budget = ExecutionBudget(seconds=60, max_calls=3, terminal_seconds=15, terminal_calls=1)
    with budget_scope(budget):
        first = planner.AutoPlanner(model)
        assert first('product', '적금 추천')['search_specs']
        assert first.last_calls == 2
        assert budget.report()['llm_calls_by_role'] == {'product_planner': 2}
        second = planner.AutoPlanner(model)
        with pytest.raises(ValueError, match='PLAN_WORK_BUDGET_RESERVED'):
            second('product', '적금 추천')
        assert second.last_calls == 0
    assert len(attempts) == 2
    # Individual tests may repeat with no production budget; native repair is unchanged.
    for _ in range(4):
        assert planner.AutoPlanner(model)('product', '적금 추천')['search_specs']
    assert len(attempts) == 10


def test_cached_runtime_uses_distinct_planner_instances(monkeypatch):
    from agent.graph import runtime

    barrier = Barrier(4)

    class LocalPlanner:
        def __call__(self, domain, question, **kwargs):
            self.question = question
            barrier.wait(timeout=5)
            return self.question

    monkeypatch.setattr(runtime, 'LivePlanner', LocalPlanner)
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(lambda q: runtime._live_plan('product', q), ['a', 'b', 'c', 'd'])) == ['a', 'b', 'c', 'd']
