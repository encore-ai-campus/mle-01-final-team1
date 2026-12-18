"""No real external models. Policy placeholders and independent budgets."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Barrier

import pytest

from agent.graph.execution_policy import BudgetExceeded, ExecutionBudget, budget_scope, current_budget, model_open
from agent.nodes.guardrail_hooks import GuardrailHooks, blocked_update, check_guardrail
from agent_test.common.evaluation_budget import graph_budget, standalone_budget
from agent_test.common.options import Options


def config(hooks):
    return {'configurable': {'guardrail_hooks': hooks}}


def test_placeholder_pass_without_llm_or_payload_mutation():
    budget = ExecutionBudget(max_calls=1)
    response = {'answer': 'verified', 'candidate_cards': [{'id': 'c1'}]}
    with budget_scope(budget):
        for _ in range(30):
            assert check_guardrail(None, 'input', 'normal question')['mode'] == 'placeholder'
            assert check_guardrail(None, 'output', response)['status'] == 'pass'
    assert budget.report()['llm_calls'] == 0
    assert response == {'answer': 'verified', 'candidate_cards': [{'id': 'c1'}]}


def test_configured_check_cannot_modify_output():
    response = {'answer': 'verified', 'cards': [{'id': 'c1'}]}

    def mutate(copy):
        copy['answer'] = 'changed'
        copy['cards'].clear()
        return True

    hooks = GuardrailHooks(input_check=lambda q: q == 'normal', output_check=mutate)
    assert check_guardrail(config(hooks), 'input', 'normal')['status'] == 'pass'
    assert check_guardrail(config(hooks), 'output', response)['status'] == 'pass'
    assert response == {'answer': 'verified', 'cards': [{'id': 'c1'}]}


@pytest.mark.parametrize('hook', [lambda _: False, lambda _: 'PASS', lambda _: None, lambda _: 1])
def test_configured_hook_rejects_invalid_or_blocked_return(hook):
    assert check_guardrail(config(GuardrailHooks(input_check=hook)), 'input', 'question')['status'] == 'block'


def test_configured_hook_exception_is_not_silent_pass():
    def fail(_):
        raise RuntimeError('private exception content')

    result = check_guardrail(config(GuardrailHooks(output_check=fail)), 'output', {'answer': 'secret'})
    assert result == {'status': 'block', 'mode': 'configured', 'code': 'GUARDRAIL_CHECK_FAILED'}
    assert check_guardrail(config('bad configuration'), 'input', 'q')['status'] == 'block'


def test_blocked_update_removes_response_and_actionable_state():
    report = {'response': {'answer': 'must not return'}, 'partial_followup': 'available'}
    update = blocked_update(report)
    assert update['phase'] == 'failed' and update['final_advice'] is None
    assert update['pending_input'] == update['memory_candidates'] == []
    assert update['basic_profile_changes'] == update['financial_profile_changes'] == []
    assert 'must not return' not in str(update)
    assert 'partial_followup' not in report


def test_role_accounting_reservation_denials_and_terminal_slot():
    budget = ExecutionBudget(seconds=60, max_calls=3, terminal_calls=1)
    calls = []

    @contextmanager
    def opener(request, *, timeout):
        calls.append((request, timeout))
        yield None

    with budget_scope(budget):
        for role in ('product_planner', 'policy_selector'):
            with model_open(role, timeout=90, role=role, opener=opener):
                pass
        assert budget.can_work(min_calls=0)
        with pytest.raises(BudgetExceeded, match='WORK_BUDGET_RESERVED'):
            with model_open('denied', timeout=90, role='product_planner', opener=opener):
                pytest.fail('Denied HTTP attempt opened')
        with model_open('answer', timeout=90, role='final_advice', opener=opener):
            pass
    report = budget.report()
    assert len(calls) == report['llm_calls'] == 3
    assert report['llm_calls_by_role'] == {'product_planner': 1, 'policy_selector': 1, 'final_advice': 1}
    assert report['denied_reservations'] == [{'role': 'product_planner', 'code': 'WORK_BUDGET_RESERVED', 'count': 1}]


def test_role_counters_are_atomic():
    budget = ExecutionBudget(seconds=30, max_calls=5)
    barrier = Barrier(12)

    def attempt(i):
        barrier.wait()
        try:
            budget.reserve('product_planner' if i % 2 else 'policy_planner', 30)
            return True
        except BudgetExceeded:
            return False

    with ThreadPoolExecutor(max_workers=12) as pool:
        assert sum(pool.map(attempt, range(12))) == 5
    report = budget.report()
    assert sum(report['llm_calls_by_role'].values()) == 5
    assert sum(row['count'] for row in report['denied_reservations']) == 7


def test_independent_evaluation_cases_and_expanded_graph_modes(monkeypatch):
    monkeypatch.setenv('CONSULTATION_MAX_LLM_CALLS', '1')
    monkeypatch.setenv('CONSULTATION_SOFT_DEADLINE_SECONDS', '5')
    for _ in range(20):
        evaluation = standalone_budget(Options(mode='live', timeout=90))
        assert evaluation.report()['budget_policy'] == 'agent_evaluation'
        assert evaluation.report()['llm_calls'] == 0
        assert evaluation.max_calls == 100 and evaluation.terminal_calls == 0
        assert evaluation.max_seconds == 90
        with budget_scope(evaluation):
            assert current_budget() is evaluation
            evaluation.reserve('profile_classification', 30)
            evaluation.reserve('profile_fallback', 30)
        assert current_budget() is None
    monkeypatch.setenv('GRAPH_E2E_BUDGET_MODE', 'production')
    one = graph_budget()
    assert one.report()['budget_policy'] == 'production' and one.max_calls == 1
    one.reserve('decision', 20)
    assert graph_budget().report()['llm_calls'] == 0
    monkeypatch.setenv('GRAPH_E2E_BUDGET_MODE', 'expanded')
    expanded = graph_budget()
    assert expanded.report()['budget_policy'] == 'expanded_evaluation'
    assert expanded.max_calls == 64 and expanded.terminal_calls == 2
    assert expanded.max_seconds == 300
    monkeypatch.setenv('GRAPH_E2E_BUDGET_MODE', 'invalid')
    with pytest.raises(ValueError):
        graph_budget()
