"""Real StateGraph route/State isolation tests using existing offline fixtures."""
from copy import deepcopy

import pytest

from agent.graph.execution_policy import ExecutionBudget
from agent.graph.workflow import build_workflow
from agent.node_agents.final_advice_agent.testing.fixtures import ReplayModel
from agent.node_agents.reflection.contracts import Settings
from agent.supervisor.runtime import make_input
from test_consultation_workflow import build, decision, task
from test_reflection_advice_integration import ReplayReview

QUESTION = '비상금과 여행비를 위해 각각 매월 십만원씩 일년 저축하면 각 원금은 얼마인가요?'
SIMPLE = '매월 십만원을 일년 저축하면 원금은 얼마인가요?'


def invoke(graph, question=QUESTION):
    return graph.invoke(make_input(None, question), config={'recursion_limit': 128,
        'configurable': {'execution_budget': ExecutionBudget(seconds=120, max_calls=8,
                         terminal_seconds=15, terminal_calls=1)}})


def plan():
    return decision(task('good', '비상금 저축 원금 합계 계산'), task('other', '여행비 저축 원금 합계 계산'))


def install(monkeypatch, mode, behavior):
    fake = ReplayReview(behavior)
    monkeypatch.setattr(Settings, 'for_runtime', classmethod(lambda cls: cls(mode, 'mock-model', 5)))
    return fake


def stages(out):
    return [s['stage'] for s in out['workflow_report']['stages']]


def test_graph_topology_reflection_between_collector_and_advice():
    compiled = build(plan(), fixed_plan_retries=True)
    graph = compiled.get_graph()
    edges = {(e.source, e.target) for e in graph.edges}
    assert 'reflection_stage' in graph.nodes
    assert ('collector', 'reflection_stage') in edges
    assert ('reflection_stage', 'final_advice_stage') in edges
    assert ('collector', 'final_advice_stage') not in edges
    assert ('output_guard', 'reflection_stage') not in edges
    assert ('output_guard', 'final_advice_stage') in edges
    assert 'reflection_stage' not in build_workflow(complete=False).get_graph().nodes


@pytest.mark.parametrize('mode,behavior,reviewed,attached', [
    ('active', 'issue', True, True), ('shadow', 'issue', True, False),
    ('active', 'none', True, False), ('active', 'invalid', False, False),
    ('active', 'timeout', False, False),
])
def test_real_graph_result_and_reviews_preserved(monkeypatch, mode, behavior, reviewed, attached):
    fake = install(monkeypatch, mode, behavior)
    model = ReplayModel()
    out = invoke(build(plan(), advice_model=model, fixed_plan_retries=True, reflection_reviewer=fake))
    assert out['workflow_report']['status'] == 'completed'
    assert out['final_advice']['validation'] == 'passed'
    assert all(r['acceptance']['status'] == 'passed' for r in out['review_results'].values())
    assert stages(out).count('reflection_stage') == 1
    assert stages(out).index('reflection_stage') < stages(out).index('final_advice') < stages(out).index('output_guard')
    assert fake.calls == 1
    diag = out['workflow_report']['reflection']
    assert (diag['execution'] == 'reviewed') is reviewed
    assert diag['hint_consumed'] is attached
    assert ('reflection_review' in model.context) is attached
    assert out.get('reflection_advisory') is None and out.get('advice_draft') is None
    assert QUESTION not in str(diag)


def test_simple_and_off_do_not_call_review(monkeypatch):
    fake = install(monkeypatch, 'active', 'issue')
    out = invoke(build(decision(task()), fixed_plan_retries=True, reflection_reviewer=fake), SIMPLE)
    assert fake.calls == 0 and out['workflow_report']['status'] == 'completed'
    assert out['workflow_report']['reflection']['execution'] == 'skipped'
    monkeypatch.setattr(Settings, 'for_runtime', classmethod(lambda cls: cls('off')))
    out = invoke(build(plan(), fixed_plan_retries=True, reflection_reviewer=fake))
    assert fake.calls == 0 and 'reflection' not in out['workflow_report']
    assert out['final_advice']['validation'] == 'passed'


def test_repair_bypasses_reflection_and_discards_optional_hint(monkeypatch):
    fake = install(monkeypatch, 'active', 'issue')
    class Repair(ReplayModel):
        def __init__(self):
            super().__init__()
            self.seen = []
        def invoke(self, context, config=None):
            self.seen.append(deepcopy(context))
            if self.calls == 0:
                self.calls += 1
                return {'summary': '원금 9999원', 'sections': [{'title': '답변', 'body': '실패', 'refs': []}], 'warnings': []}
            return super().invoke(context, config)
    model = Repair()
    out = invoke(build(plan(), advice_model=model, fixed_plan_retries=True, reflection_reviewer=fake))
    assert fake.calls == 1 and model.calls == 2
    assert out['workflow_report']['advice_attempts'] == 2
    assert 'reflection_review' in model.seen[0] and 'reflection_review' not in model.seen[1]
    assert stages(out).count('reflection_stage') == 1
    assert out.get('reflection_advisory') is None
    assert out['final_advice']['validation'] == 'passed'


def test_ask_user_route_never_runs_reflection(monkeypatch):
    fake = install(monkeypatch, 'active', 'issue')
    d = {'kind': 'ask_user', 'reason': '소득 확인 필요', 'pending_input': [
        {'question': '세후 월 소득은 얼마인가요?', 'fields': ['financial_profile.monthly_net_income_krw'], 'target': 'profile'}]}
    out = invoke(build(d, reflection_reviewer=fake), '내 자산 계획을 만들어줘')
    assert fake.calls == 0 and 'reflection_stage' not in stages(out)
    assert out['phase'] == 'waiting_for_user' and out.get('reflection_advisory') is None


def test_default_graph_is_active_without_reflection_environment(monkeypatch):
    for key in ('REFLECTION_MODE', 'REFLECTION_OPENAI_MODEL', 'REFLECTION_TIMEOUT_SECONDS',
                'REFLECTION_REASONING_EFFORT'):
        monkeypatch.delenv(key, raising=False)
    fake = ReplayReview('issue')
    model = ReplayModel()
    out = invoke(build(plan(), advice_model=model, fixed_plan_retries=True, reflection_reviewer=fake))
    assert out['workflow_report']['reflection']['mode'] == 'active'
    assert fake.calls == 1 and out['final_advice']['validation'] == 'passed'
    assert 'reflection_review' in model.context


def test_injected_advice_graph_with_credentials_does_not_call_live_reflection(monkeypatch):
    from agent.node_agents.reflection import agent as reflection_agent
    monkeypatch.setenv('OPENAI_API_KEY', 'test-only-not-a-real-key')
    monkeypatch.setenv('SUPERVISOR_PLANNING_MODEL', 'fixture')
    def forbidden(*args, **kwargs):
        pytest.fail('Offline graph must not instantiate a live Reflection model')
    monkeypatch.setattr(reflection_agent, 'OpenAIReflectionModel', forbidden)
    out = invoke(build(plan(), fixed_plan_retries=True))
    assert out['workflow_report']['reflection']['reason'] == 'OFFLINE_MODEL_INJECTED'
    assert out['final_advice']['validation'] == 'passed'
