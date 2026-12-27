"""A truncated Decision response leaves a counter-only diagnostic; offline, fake keys."""
from contextlib import contextmanager
from io import BytesIO
import json

import pytest

from agent.graph.execution_policy import ExecutionBudget
from agent.supervisor.engine.decision.selector import OpenAIDecision
from agent.supervisor.engine.semantic_contracts import ContractError


def model_returning(raw, budget):
    @contextmanager
    def opener(req, *, timeout):
        yield BytesIO(json.dumps(raw).encode())
    return OpenAIDecision(model='fake', key='fake', opener=opener, budget=budget)


def test_truncation_reason_and_token_counts_are_noted():
    raw = {'status': 'incomplete', 'incomplete_details': {'reason': 'max_output_tokens'},
           'usage': {'input_tokens': 9000, 'output_tokens': 6000, 'total_tokens': 15000,
                     'output_tokens_details': {'reasoning_tokens': 2300}},
           'output': [{'content': [{'type': 'output_text', 'text': '{"route": "temp'}]}]}
    budget = ExecutionBudget(seconds=60, max_calls=6, terminal_calls=1)
    with pytest.raises(ContractError, match='DECISION_INCOMPLETE'):
        model_returning(raw, budget)._request({}, 'test', {'type': 'object'}, 'supervisor_extraction')
    note, = [n for n in budget.report()['diagnostics'] if n['code'] == 'DECISION_INCOMPLETE']
    assert note == {'code': 'DECISION_INCOMPLETE', 'stage': 'supervisor_extraction', 'model': 'fake',
                    'reason': 'max_output_tokens', 'max_output_tokens': 6000,
                    'output_tokens': 6000, 'reasoning_tokens': 2300}
    # The partial response body never reaches diagnostics.
    assert 'temp' not in json.dumps(budget.report()['diagnostics'])


def test_missing_details_still_noted_without_values():
    budget = ExecutionBudget(seconds=60, max_calls=6, terminal_calls=1)
    with pytest.raises(ContractError, match='DECISION_INCOMPLETE'):
        model_returning({'status': 'failed'}, budget)._request({}, 'test', {'type': 'object'}, 'supervisor_primary')
    note, = [n for n in budget.report()['diagnostics'] if n['code'] == 'DECISION_INCOMPLETE']
    assert note['reason'] == 'failed' and note['output_tokens'] is None
