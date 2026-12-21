"""Native preparation / advice / Output Guard boundary tests, offline ReplayModel."""
from copy import deepcopy

import pytest

from agent.graph.execution_policy import ExecutionBudget
from agent.node_agents.final_advice_agent import agent as advice_agent
from agent.node_agents.final_advice_agent.testing.fixtures import case, ReplayModel
from agent.node_agents.reflection import agent as reflection_agent
from agent.node_agents.reflection.contracts import Settings
from agent.node_agents.reflection.node import evaluate_stage, take_advisory
from agent.nodes.output_guard import validate_advice


class ReplayReview:
    def __init__(self, behavior):
        self.behavior = behavior
        self.calls = 0

    def invoke(self, projection, risks, *, timeout):
        self.calls += 1
        if self.behavior == 'timeout':
            raise TimeoutError('simulated')
        if self.behavior == 'invalid':
            return {'assessment': 'possible_issue', 'findings': [{'type': 'reject'}]}
        if self.behavior == 'none':
            return {'assessment': 'no_issue_detected', 'findings': []}
        return {'assessment': 'possible_issue', 'findings': [{
            'type': 'objective_gap', 'question_quote': projection['question'],
            'task_refs': [], 'evidence_refs': [],
        }]}


def config():
    return {'configurable': {'execution_budget': ExecutionBudget(
        seconds=120, max_calls=5, terminal_seconds=15, terminal_calls=1)}}


def run(state, advisory=None):
    model = ReplayModel()
    drafts = []
    out = advice_agent.run_final_advice(state, model=model, config=config(), draft_sink=drafts.append,
                                       reflection_advisory=advisory)
    return out, model, drafts


def advice_body(out):
    return {k: v for k, v in out['final_advice'].items() if k != 'advice_id'}


@pytest.mark.parametrize('behavior,mode,expected_execution,hint', [
    ('issue', 'active', 'reviewed', True),
    ('issue', 'shadow', 'reviewed', False),
    ('none', 'active', 'reviewed', False),
    ('invalid', 'active', 'unavailable', False),
    ('timeout', 'active', 'unavailable', False),
])
def test_native_advice_and_output_guard_preserved(behavior, mode, expected_execution, hint):
    state = case('scenario')
    old = deepcopy(state)
    baseline, baseline_model, _ = run(state)
    assert baseline['status'] == 'draft_ready'
    fake = ReplayReview(behavior)
    handoff, diag = evaluate_stage(state, config=config(), settings=Settings(mode, 'mock', 5), reviewer=fake)
    assert fake.calls == 1 and diag['execution'] == expected_execution
    assert bool(handoff) is hint
    advisory = take_advisory({**state, 'reflection_advisory': handoff})
    out, model, drafts = run(state, advisory)
    assert model.calls == 1 and out['status'] == baseline['status']
    assert advice_body(out) == advice_body(baseline)
    assert state == old
    assert ('reflection_review' in model.context) is hint
    assert {k: v for k, v in model.context.items() if k != 'reflection_review'} == baseline_model.context
    verified, issues = validate_advice({**state, 'final_advice': out['final_advice']}, drafts[0])
    assert verified is not None and verified['validation'] == 'passed' and not issues


def test_direct_final_advice_never_invokes_reflection(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail('Final Advice must not execute Reflection')
    monkeypatch.setattr(reflection_agent, 'review_for_advice', forbidden)
    out, model, _ = run(case('scenario'))
    assert out['status'] == 'draft_ready' and model.calls == 1
    assert 'reflection_review' not in model.context


def test_optional_hint_context_overflow_does_not_reject_advice(monkeypatch):
    state = case('scenario')
    baseline, _, _ = run(state)
    fake = ReplayReview('issue')
    handoff, _ = evaluate_stage(state, config=config(), settings=Settings('active', 'mock', 5), reviewer=fake)
    assert handoff is not None
    native = advice_agent.validate_context_size
    def limit(context):
        if 'reflection_review' in context:
            raise ValueError('optional input too large')
        return native(context)
    monkeypatch.setattr(advice_agent, 'validate_context_size', limit)
    out, model, _ = run(state, take_advisory({**state, 'reflection_advisory': handoff}))
    assert advice_body(out) == advice_body(baseline)
    assert 'reflection_review' not in model.context
