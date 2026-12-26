"""A rejected semantic selection leaves its fixed contract code; offline, no model."""
from types import SimpleNamespace

import pytest

from agent.graph.execution_policy import ExecutionBudget
from agent.supervisor.engine.contracts import SupervisorContractError
from agent.supervisor.engine.execution import native_runtime
from agent.supervisor.engine.semantic_contracts import ContractError


def failing_choice(exc):
    budget = ExecutionBudget(seconds=60, max_calls=6, terminal_calls=1)

    def selector(turn, catalog):
        raise exc

    supervisor = SimpleNamespace(strict_runtime=True, semantic_selector=selector, budget=budget,
                                 _note=lambda code, **fields: budget.note(code, **fields))
    source = {'consultation_id': 'c', 'turn_id': 't', 'phase': 'planning', 'messages': []}
    with pytest.raises(SupervisorContractError):
        native_runtime.choose(supervisor, source, '질문', 'general', busy=False, continuing=False, fast=None)
    note, = [n for n in budget.report()['diagnostics'] if n['code'] == 'SEMANTIC_SELECTION_FAILED']
    return note


def test_contract_code_is_noted():
    note = failing_choice(ContractError('UNKNOWN_OR_DUPLICATE_TEMPLATE'))
    assert note['error_type'] == 'ContractError' and note['error_code'] == 'UNKNOWN_OR_DUPLICATE_TEMPLATE'


def test_free_text_message_is_reduced_to_type():
    note = failing_choice(ValueError('사용자 문장 일부'))
    assert note['error_code'] == 'ValueError'
    note = failing_choice(ContractError('not a code: 사용자 문장'))
    assert note['error_code'] == 'ContractError'


def test_normalized_relation_label_is_noted():
    from agent.supervisor.context.continuity.relation import validate_relation
    budget = ExecutionBudget(seconds=60, max_calls=6, terminal_calls=1)
    active = {'template_ids': ['saving_recommendation']}

    def selector(turn, catalog):
        validate_relation({'kind': 'continue', 'quote': '질문', 'scenario_id': ''}, '질문', active,
                          ['policy_eligibility'], 'template')
        raise ContractError('STOP_AFTER_RELATION')

    supervisor = SimpleNamespace(strict_runtime=True, semantic_selector=selector, budget=budget,
                                 _note=lambda code, **fields: budget.note(code, **fields))
    source = {'consultation_id': 'c', 'turn_id': 't', 'phase': 'planning', 'messages': []}
    with pytest.raises(SupervisorContractError):
        native_runtime.choose(supervisor, source, '질문', 'general', busy=False, continuing=False, fast=None)
    note, = [n for n in budget.report()['diagnostics'] if n['code'] == 'CONTINUITY_RELATION_NORMALIZED']
    assert (note['original'], note['repaired']) == ('continue', 'new')


def test_locked_template_codes_keep_fixed_identifiers_only():
    code = native_runtime._diagnostic_code
    assert code(SupervisorContractError('LOCKED_SCOPED_NATIVE_BINDING_UNAVAILABLE'), SupervisorContractError) \
        == 'LOCKED_SCOPED_NATIVE_BINDING_UNAVAILABLE'
    assert code(SupervisorContractError('DECISION_SELECTION_REJECTED:INVALID_ROUTE'), SupervisorContractError) \
        == 'DECISION_SELECTION_REJECTED:INVALID_ROUTE'
    assert code(SupervisorContractError('월 50만 원 질문'), SupervisorContractError) == 'SupervisorContractError'
    assert code(ValueError('BAD_VALUE'), SupervisorContractError) == 'ValueError'
