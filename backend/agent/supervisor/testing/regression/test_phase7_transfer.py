"""Real repository adapters; only authenticated retrieval I/O is mocked."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest

from agent.profile.scoped_memory_adapter import retrieve_scoped_memory
from agent.profile.supervisor_request_adapter import convert_prepare_request
from agent.supervisor.context.continuity.historical import validate_reference_targets
from agent.supervisor.context.profile.profile_contract import prepare_request, decode_response
from agent.supervisor.engine.execution.historical_runtime import historical_targets, history_tasks
from agent.supervisor.engine.execution.recipe_runtime import blueprint_facts
from agent.supervisor.engine.semantic_contracts import ContractError, Turn
from agent.supervisor.planning.semantic.catalog import from_native
from agent.supervisor.planning.semantic.composer import compose
from agent.supervisor.planning.tasks.commands import Builder, value
from agent.supervisor.planning.tasks.recipes.savings import recipe_savings_capacity_planning
from agent.supervisor.testing.regression.test_historical_reference import item, memory, select
from agent.supervisor.testing.regression.test_profile_prepare_contract import Validator, response
from agent.supervisor.testing.regression.test_structured_decision import (
    bounds, extraction, invoke, row, selection,
)


@pytest.mark.parametrize('ref', ['지난번 추천한 적금의', '지난번 추천한 적금의 가입조건을 다시 알려줘.'])
def test_reference_roundtrip_with_real_profile_adapters(ref):
    q = '지난번 추천한 적금의 가입조건을 다시 알려줘.'
    s, _, _ = select(ref=ref, q=q, info={'aspects': ['가입조건']})
    wire = prepare_request(s.request)
    # Use the real versioned request converter, not a fabricated Profile response.
    converted = convert_prepare_request(wire)
    assert converted['memory_scopes'][0]['reference'] == ref
    assert converted['memory_scopes'][0]['include_reference_targets'] is True
    record = {**memory(item()), 'memory_id': 'memory-old', 'consultation_id': 'old-consult'}
    with patch('agent.profile.scoped_memory_adapter.retrieve_consultation_memory',
               return_value={'retrieval_status': 'found', 'retrieved_memories': [record]}) as retrieve:
        rows = retrieve_scoped_memory(converted, memory_service=object(), authenticated_user_id=uuid4())
        retrieve.assert_called_once()
        assert retrieve.call_args.kwargs['recommendation_category'] == 'savings'
    s.prepared_context = decode_response(s.request, response(s.request, memory_context=rows), Validator())
    c = s.route.selections[0]
    tasks = history_tasks(c, historical_targets(s)[c.scope])
    assert tasks[0]['search_spec']['targets'] == [{'kind': 'product_id', 'id': 'product:old1'}]
    assert tasks[0]['search_spec']['mode'] == 'facts'
    assert 'eligible_member' in tasks[0]['search_spec']['fact_fields']
    assert '99' not in str(tasks)  # old rate never reused
    # Negative controls: even the extended reference cannot waive provenance or permission.
    wrong = deepcopy(rows[0]); wrong['reference_targets'][0]['source_ref'] = 'other-advice'
    spec = s.request['memory']['scopes'][0]
    with pytest.raises(ContractError, match='HISTORICAL_TARGET_PROVENANCE'):
        validate_reference_targets(wrong, spec)
    with pytest.raises(ContractError, match='HISTORICAL_TARGET_NOT_AUTHORIZED'):
        validate_reference_targets(rows[0], {**spec, 'allow_long_term': False})
    with pytest.raises(ContractError, match='HISTORICAL_TARGET_CATEGORY'):
        validate_reference_targets(rows[0], {**spec, 'reference': '지난번 추천한 예금의 가입조건'})


def test_capacity_recipe_activated_after_dependent_prune():
    a, b = '지속 가능한 저축액을 정하고', '적금도 추천해줘.'
    q = a + ' ' + b
    owner, child = 'savings_capacity_planning', 'saving_recommendation'
    route, _, _ = invoke(q, selection(owner, child), extraction({
        owner: row(owner, scope=bounds(q, a)), child: row(child, scope=bounds(q, b))}))
    req = compose(Turn('session', 'turn', q), route, from_native())
    s = SimpleNamespace(route=route, request=req, template_context=None)
    assert req['template_ids'] == [owner]
    facts = blueprint_facts(route.selections[0], s)
    assert facts['recommend_savings']['value'] is True
    builder = Builder()
    recipe_savings_capacity_planning(builder, owner, q, facts, lambda k: value(facts, k),
                                    None, None, None, None, None, None, '')
    assert [t['agent'] for t in builder.tasks] == ['fund', 'product']
    assert builder.tasks[1]['depends_on'] == [builder.tasks[0]['task_id']]
