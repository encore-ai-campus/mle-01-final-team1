"""Evaluation-only budgets; no change to production environment settings."""
from __future__ import annotations
import os
from agent.graph.execution_policy import ExecutionBudget, env_int
from .options import Options


def standalone_budget(opts, *, max_calls=100):
    """Fresh protective ceiling per case, no other-agent terminal reservation.
    Specialist call/retry contracts and golden-set assertions remain authoritative.
    """
    return ExecutionBudget(seconds=getattr(opts, 'timeout', Options().timeout),
                           max_calls=max_calls, policy='agent_evaluation')


def graph_budget_mode(mode=None):
    value = (mode or os.getenv('GRAPH_E2E_BUDGET_MODE', 'production')).strip().lower()
    if value not in ('production', 'expanded'):
        raise ValueError('GRAPH_E2E_BUDGET_MODE must be production or expanded')
    return value


def graph_budget(budget_type=ExecutionBudget, *, mode=None):
    if graph_budget_mode(mode) == 'production':
        return budget_type.from_env()
    return budget_type(seconds=300, max_calls=64, terminal_seconds=35,
                       terminal_calls=2, policy='expanded_evaluation')


def graph_budget_settings(mode=None):
    budget = graph_budget(mode=mode)
    return {'mode': graph_budget_mode(mode), 'policy': budget.policy,
            'max_seconds': budget.max_seconds, 'max_llm_calls': budget.max_calls,
            'terminal_reserve_seconds': budget.terminal_seconds, 'terminal_reserve_calls': budget.terminal_calls,
            'max_concurrency': env_int('CONSULTATION_MAX_CONCURRENCY', 4, 1, 12)}
