"""Native graph integration tests, no real API/DB. Fault injected after Acceptance.

The native structural checker must recognize the same corrupted value before
any repair. This is not a mocked acceptance verdict or a model-owned route.
"""
from collections import Counter

import pytest

from agent.graph import workflow
from agent.graph.execution_policy import ExecutionBudget
from agent.node_agents.final_advice_agent.testing.fixtures import ReplayModel
from agent.node_agents.reflection.contracts import Settings
from agent.supervisor.runtime import make_input
from test_consultation_workflow import build, calculate, decision, task

QUESTION = '비상금과 여행비를 위해 각각 매월 십만원씩 일년 저축하면 각 원금은 얼마인가요?'


def inject_after_acceptance(monkeypatch, *, always=False):
    original = workflow.run_acceptance
    damaged = set()
    def acceptance(state, **kwargs):
        reviews, counts = original(state, **kwargs)
        out = state.get('agent_results', {}).get('bad')
        review = reviews.get('bad', {})
        if (out and review.get('acceptance', {}).get('status') == 'passed'
                and out['run_id'] not in damaged and (always or not damaged)):
            # Simulate a previously accepted envelope whose metric changes later
            # in the same run. The native result resolver detects the mismatch.
            out['data']['metrics'][0]['value'] = -123456789
            damaged.add(out['run_id'])
        return reviews, counts
    monkeypatch.setattr(workflow, 'run_acceptance', acceptance)
    return damaged


def invoke(monkeypatch, mode, *, always=False, max_calls=8, terminal_calls=1, fail_repair=False):
    monkeypatch.setattr(Settings, 'for_runtime', classmethod(lambda cls: cls(mode)))
    damaged = inject_after_acceptance(monkeypatch, always=always)
    calls = Counter()
    def work(payload, config):
        tid = payload['task_id']; calls[tid] += 1
        if tid == 'bad' and calls[tid] > 1 and fail_repair:
            return {'status': 'completed'}  # invalid envelope, no extra execution retry
        return calculate(payload, config)
    graph = build(decision(task('bad', '비상금 저축 원금 합계 계산'),
                           task('good', '여행비 저축 원금 합계 계산')),
                  invoke=work, advice_model=ReplayModel(), fixed_plan_retries=True)
    out = graph.invoke(make_input(None, QUESTION), config={'recursion_limit': 128,
        'configurable': {'execution_budget': ExecutionBudget(seconds=120, max_calls=max_calls,
                         terminal_seconds=15, terminal_calls=terminal_calls)}})
    return out, calls, damaged


def test_native_graph_retry_repairs_only_bad_task(monkeypatch):
    out, calls, damaged = invoke(monkeypatch, 'active')
    report = out['workflow_report']; stages = [x['stage'] for x in report['stages']]
    assert calls == {'bad': 2, 'good': 1} and len(damaged) == 1
    assert stages.count('supervisor') == 1 and stages.count('reflection_stage') == 2
    assert stages.index('reflection_stage') < stages.index('replan') < stages.index('final_advice')
    assert report['reflection_repair']['status'] == 'retry_admitted'
    assert report['replans'][0]['affected_task_ids'] == ['bad']
    assert out['execution_plan']['review_retry_count'] == 1
    assert out['final_advice']['validation'] == 'passed'
    assert all(r['acceptance']['status'] == 'passed' for r in out['review_results'].values())
    assert out['agent_results']['bad']['run_id'] not in damaged
    assert '-123456789' not in str(out['final_advice'])
    assert out.get('reflection_advisory') is None


@pytest.mark.parametrize('always,fail_repair', [(True, False), (False, True)])
def test_native_graph_retry_failure_no_second_repair_and_good_result_survives(monkeypatch, always, fail_repair):
    out, calls, _ = invoke(monkeypatch, 'active', always=always, fail_repair=fail_repair)
    report = out['workflow_report']
    assert calls == {'bad': 2, 'good': 1}
    assert len(report['replans']) == 1 and report['status'] == 'partial'
    assert out['review_results']['good']['acceptance']['status'] == 'passed'
    assert out['final_advice']['validation'] == 'passed'
    assert '-123456789' not in str(out['final_advice'])


def test_native_graph_shadow_reports_without_repair(monkeypatch):
    out, calls, _ = invoke(monkeypatch, 'shadow')
    report = out['workflow_report']
    assert calls == {'bad': 1, 'good': 1} and not report['replans']
    assert report['reflection']['integrity']['status'] == 'shadow_confirmed'
    assert out['review_results']['bad']['acceptance']['status'] == 'passed'
    assert out['final_advice']['validation'] == 'passed'


def test_native_graph_no_answer_reserve_means_no_extra_retry(monkeypatch):
    out, calls, _ = invoke(monkeypatch, 'active', terminal_calls=0)
    report = out['workflow_report']
    assert calls == {'bad': 1, 'good': 1} and not report['replans']
    assert report['reflection']['integrity']['status'] == 'confirmed_no_retry'
    assert out['review_results']['bad']['acceptance']['status'] == 'revise'
    assert out['review_results']['good']['acceptance']['status'] == 'passed'
    assert out['final_advice']['validation'] == 'passed'
