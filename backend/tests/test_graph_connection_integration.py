"""Actual StateGraph fixtures. External model/DB requests are not used."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from agent.graph.execution_policy import ExecutionBudget, current_budget
from agent.supervisor.runtime import make_input
from test_consultation_workflow import build, calculate, decision, run, task


def run_independent_tasks(other_id, invoke):
    # Same contribution and period, but two genuinely independent saving goals.
    plan = decision(task('good', '비상금 저축 원금 합계 계산'),
                    task(other_id, '여행비 저축 원금 합계 계산'))
    question = '비상금과 여행비를 위해 각각 매월 십만원씩 일년 저축하면 각 원금은 얼마인가요?'
    return run(build(plan, invoke=invoke, fixed_plan_retries=True), question=question)


def test_fixed_review_retry_does_not_recall_supervisor_or_successful_agent():
    calls = Counter()
    def invoke(payload, config):
        tid = payload['task_id']; calls[tid] += 1
        out = calculate(payload, config)
        if tid == 'retry' and calls[tid] == 1:
            out['data']['metrics'][0]['value'] = -1
        return out
    result = run_independent_tasks('retry', invoke)
    report = result['workflow_report']
    assert calls == {'good': 1, 'retry': 2}
    assert report['status'] == 'completed'
    assert sum(s['stage'] == 'supervisor' for s in report['stages']) == 1
    assert report['replans'][0]['affected_task_ids'] == ['retry']
    assert report['replans'][0]['plan_revision'] == result['execution_plan']['revision']
    assert report['replans'][0]['previous_runs']['retry'] != result['agent_results']['retry']['run_id']
    assert result['review_results']['good']['acceptance']['status'] == 'passed'


def test_fixed_execution_retry_only_on_invalid_envelope():
    calls = Counter()
    def invoke(payload, config):
        tid = payload['task_id']; calls[tid] += 1
        if tid == 'retry' and calls[tid] == 1:
            return {'status':'completed'}  # deliberately invalid common envelope
        return calculate(payload, config)
    result = run_independent_tasks('retry', invoke)
    assert calls == {'good': 1, 'retry': 2}
    assert result['workflow_report']['replans'][0]['mode'] == 'fixed_plan'
    assert result['workflow_report']['status'] == 'completed'


def test_permanent_failure_does_not_repeat_unrelated_tasks():
    from agent.graph.control import failed_output
    calls = Counter()
    def invoke(payload, config):
        tid = payload['task_id']; calls[tid] += 1
        return failed_output(payload, 'E2E_INJECTED_FAILURE') if tid == 'bad' else calculate(payload, config)
    result = run_independent_tasks('bad', invoke)
    assert calls == {'good': 1, 'bad': 1}
    assert not result['workflow_report']['replans']
    assert result['workflow_report']['status'] == 'partial'
    assert result['final_advice']['validation'] == 'passed'


def test_collector_expansion_failure_retains_accepted_wave(monkeypatch):
    from agent.graph import workflow
    original = workflow.expand_ready
    def fail_after_wave(plan, results, *args, **kwargs):
        if results:
            raise RuntimeError('synthetic expansion failure')
        return original(plan, results, *args, **kwargs)
    monkeypatch.setattr(workflow, 'expand_ready', fail_after_wave)
    result = run(build(decision(task()), fixed_plan_retries=True))
    report = result['workflow_report']
    assert report['connection_failure']['stage'] == 'collector_expansion'
    assert result['review_results']['fund']['acceptance']['status'] == 'passed'
    assert report['status'] == 'partial'
    assert result['final_advice']['validation'] == 'passed'


def test_invalid_plan_does_not_dispatch(monkeypatch):
    from agent.graph import workflow
    def fail(*args, **kwargs):
        raise ValueError('synthetic invalid plan')
    monkeypatch.setattr(workflow, 'validate_candidate_limits', fail)
    result = run(build(decision(task()), fixed_plan_retries=True))
    report = result['workflow_report']
    assert report['connection_failure']['stage'] == 'plan_validator'
    assert report['status'] == 'failed'
    assert result['final_advice'] is None
    assert not any(s['stage'] == 'dispatcher' for s in report['stages'])
    assert report['stages'][-1]['stage'] == 'output_guardrail'


def test_one_compiled_graph_two_independent_budgets_and_turns():
    barrier = Barrier(2)
    def invoke(payload, config):
        budget = config['configurable']['execution_budget']
        assert current_budget() is budget
        barrier.wait(timeout=10)
        budget.reserve('fund_fixture', 1)  # simulate one transport admission; no HTTP
        return calculate(payload, config)
    graph = build(decision(task()), invoke=invoke, fixed_plan_retries=True)
    def call(_):
        budget = ExecutionBudget(seconds=60, max_calls=3, terminal_calls=1)
        result = graph.invoke(make_input(None,'매월 십만원을 일년 저축하면 원금은 얼마인가요?'),
                              config={'configurable':{'execution_budget':budget}, 'recursion_limit':128})
        return result, budget.report()
    with ThreadPoolExecutor(max_workers=2) as pool:
        (a, ab), (b, bb) = list(pool.map(call, range(2)))
    assert a['consultation_id'] != b['consultation_id'] and a['turn_id'] != b['turn_id']
    assert a['workflow_report']['status'] == b['workflow_report']['status'] == 'completed'
    assert ab['llm_calls_by_role'] == bb['llm_calls_by_role'] == {'fund_fixture':1}
    assert len(ab['task_costs']) == len(bb['task_costs']) == 1
    assert set(ab['task_costs']).isdisjoint(bb['task_costs'])
