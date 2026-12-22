"""Full-checkout native Fund -> Acceptance -> Reflection -> Advice regression."""
from datetime import date
from collections import Counter

import pytest

from agent.graph.execution_policy import ExecutionBudget, current_budget
from agent.node_agents.final_advice_agent.testing.fixtures import ReplayModel
from agent.node_agents.reflection.contracts import Settings
from agent.supervisor.runtime import make_input
from test_consultation_workflow import build, decision, run_calculations, task


@pytest.mark.parametrize("cap, conflict", [(100, True), (120, False)])
def test_real_fund_monthly_contributions_are_advisory_only(monkeypatch, cap, conflict):
    # A genuine calculate_savings_principal output contains the monthly
    # contribution M (not a made-up loan metric from the synthetic golden set).
    monkeypatch.setattr(Settings, 'for_runtime', classmethod(lambda cls: cls('active', 'fixture')))
    calls = Counter()
    amounts = {'emergency': 700000, 'travel': 500000}
    def work(payload, config):
        tid = payload['task_id']
        calls[tid] += 1
        return run_calculations(payload, [{'name': 'calculate_savings_principal',
            'arguments': {'monthly_contribution_krw': amounts[tid], 'term_months': 12},
            'alias': 'principal'}], trusted=True, as_of=date(2026, 11, 30))
    class Miss:
        calls = 0
        def invoke(self, projection, risks, *, timeout):
            self.calls += 1
            current_budget().reserve('reflection', timeout)
            return {'assessment': 'no_issue_detected', 'findings': []}
    reviewer = Miss()
    model = ReplayModel()
    graph = build(decision(task('emergency', '비상금 적금 월 납입 원금 계산'),
                           task('travel', '여행 적금 월 납입 원금 계산')),
                  invoke=work, advice_model=model, fixed_plan_retries=True, reflection_reviewer=reviewer)
    question = f'월 가용 예산은 {cap}만 원입니다. 비상금 적금에 월 70만 원, 여행 적금에 월 50만 원을 동시에 납입할 수 있을까요?'
    out = graph.invoke(make_input(None, question), config={'recursion_limit': 128,
        'configurable': {'execution_budget': ExecutionBudget(seconds=120, max_calls=8,
                         terminal_seconds=15, terminal_calls=1)}})
    report = out['workflow_report']
    assert calls == {'emergency': 1, 'travel': 1} and reviewer.calls == 1
    assert not report['replans']
    assert report['reflection']['decision'] == ('ADVISORY' if conflict else 'PASS')
    assert report['reflection']['hint_consumed'] is conflict
    if conflict:
        assert report['reflection']['consistency']['status'] == 'shared_monthly_budget_conflict'
        finding = model.context['reflection_review']['findings'][0]
        assert finding['type'] == 'combination_uncertain'
        assert set(finding['task_refs']) == set(amounts)
    else:
        assert 'reflection_review' not in model.context
    assert all(r['acceptance']['status'] == 'passed' for r in out['review_results'].values())
    assert out['final_advice']['validation'] == 'passed'
    assert out.get('reflection_advisory') is None
