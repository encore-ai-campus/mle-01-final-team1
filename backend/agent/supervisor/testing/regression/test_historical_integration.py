"""Run after apply_v6 in the real backend. Mock retrieval I/O only."""
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from agent.profile.scoped_memory_adapter import retrieve_scoped_memory
from agent.contracts.search_spec import delegate_spec, executable_request
from agent.supervisor.engine.execution.historical_runtime import historical_targets, history_tasks
from agent.supervisor.testing.regression.test_historical_reference import item, memory, select
from agent.supervisor.context.profile.profile_contract import prepare_request, decode_response
from agent.supervisor.testing.regression.test_profile_prepare_contract import Validator, response


class HistoricalIntegrationTests(TestCase):
    def test_profile_to_current_catalog_contract(self):
        s, _, _ = select()
        wire = prepare_request(s.request)
        converted = {'memory_scopes': wire['memory_scopes'], 'allow_long_term_memory': True}
        record = {**memory(item()), 'memory_id': 'memory-old', 'consultation_id': 'old-consult'}
        with patch('agent.profile.scoped_memory_adapter.retrieve_consultation_memory',
                   return_value={'retrieval_status': 'found', 'retrieved_memories': [record]}) as retrieve:
            rows = retrieve_scoped_memory(converted, memory_service=object(), authenticated_user_id=uuid4())
            retrieve.assert_called_once()
        s.prepared_context = decode_response(s.request, response(s.request, memory_context=rows), Validator())
        c = s.route.selections[0]
        tasks = history_tasks(c, historical_targets(s)[c.scope])
        spec = executable_request('product', delegate_spec('product', tasks[0]['search_spec']))
        self.assertEqual(spec['targets'], [{'kind': 'product_id', 'id': 'old1'}])
        self.assertNotIn('99', str(spec))

    def test_no_retrieval_when_disabled(self):
        s, _, _ = select()
        wire = prepare_request(s.request)
        converted = {'memory_scopes': wire['memory_scopes'], 'allow_long_term_memory': False}
        with patch('agent.profile.scoped_memory_adapter.retrieve_consultation_memory') as retrieve:
            rows = retrieve_scoped_memory(converted, memory_service=object(), authenticated_user_id=uuid4())
            retrieve.assert_not_called()
        self.assertEqual(rows[0]['retrieval_status'], 'not_requested')
        self.assertFalse(rows[0].get('reference_targets'))
