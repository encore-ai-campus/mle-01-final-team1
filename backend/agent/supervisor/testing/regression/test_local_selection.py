"""Offline coverage of the actual live factory and local primary wire contract."""
from __future__ import annotations

import io
import json
import os
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError

from agent.graph import execution_policy as policy
from agent.supervisor.engine.decision.selector import OpenAIDecision
from agent.supervisor.engine.decision.structured_decision import choose_ids
from agent.supervisor.engine.execution import native_runtime as native
from agent.supervisor.engine.semantic_contracts import ContractError, Template, Turn
from agent.supervisor.services.llm import local_selection as local
from agent.supervisor.services.llm.model_settings import model_for

MODEL = 'supervisor-qwen3-8b-lora-selection-v2'
ENV = {'OPENAI_API_KEY': 'test-openai', 'OPENAI_MODEL': 'common',
       'SUPERVISOR_DECISION_MODEL': MODEL}
PRIMARY = {'route': 'template', 'selections': [{'template_id': 'product_lookup'}]}
QUESTION = 'Example savings product lookup'
CATALOG = {'product_lookup': Template('product_lookup', 'Product lookup', 'Public product facts')}
MISSING = {'start': -1, 'end': -1}
INFO = {'targets': [{'domain': 'product', 'name': 'Example savings product', 'institution_name': ''}],
        'product_types': [], 'institution_name': '', 'aspects': []}
EXTRACTION = {
    'slots': {'product_lookup': {'constraints': [], 'reference': {'kind': 'none', 'evidence': MISSING}, 'info': INFO}},
    'excluded_agents': [], 'memory_opt_out': MISSING, 'consultation_reality': 'unknown',
    'reality_evidence': MISSING, 'memory_storage_opt_out': MISSING,
}


def chat(raw=PRIMARY, *, model=MODEL, finish='stop'):
    return {'model': model, 'choices': [{'finish_reason': finish, 'message': {
        'content': raw if isinstance(raw, str) else json.dumps(raw)}}],
        'usage': {'prompt_tokens': 40, 'completion_tokens': 17, 'total_tokens': 57}}


def response(raw):
    return {'status': 'completed', 'output': [{'content': [{'type': 'output_text', 'text': json.dumps(raw)}]}]}


class LocalSelectionTests(TestCase):
    def test_role_resolution_preserves_openai_behavior(self):
        self.assertEqual(model_for('selection', ENV), MODEL)
        self.assertEqual(model_for('decision', ENV), 'common')
        self.assertEqual(model_for('planning', ENV), 'common')
        self.assertEqual(model_for('decision', {'SUPERVISOR_DECISION_MODEL': MODEL,
                                               'SUPERVISOR_PLANNING_MODEL': 'planner'}), 'planner')
        self.assertEqual(model_for('decision', {'SUPERVISOR_DECISION_MODEL': MODEL}), '')
        for override in ('', 'gpt-other'):
            env = {**ENV, 'SUPERVISOR_DECISION_MODEL': override}
            expected = override or 'common'
            self.assertEqual(model_for('selection', env), expected)
            self.assertEqual(model_for('decision', env), expected)

    def test_projection_and_request_security(self):
        projected = local.project_input({'question': QUESTION, 'recent': [], 'templates': ['secret-catalog'],
                                         'active_consultation': {'template_ids': ['product_lookup']},
                                         'reference_context': {'test': True}})
        self.assertEqual(list(projected), ['question', 'recent', 'active_consultation', 'reference_context'])
        req = local.build_request(MODEL, projected, environ=ENV)
        self.assertEqual(req.full_url, 'http://127.0.0.1:8001/v1/chat/completions')
        self.assertIsNone(req.get_header('Authorization'))
        data = json.loads(req.data)
        self.assertEqual(data['model'], MODEL)
        self.assertEqual(data['messages'][0]['content'], local.LEARNED_PROMPT)
        self.assertEqual(json.loads(data['messages'][1]['content']), projected)
        self.assertEqual(data['temperature'], 0)
        self.assertEqual(data['max_tokens'], 192)
        self.assertEqual(data['chat_template_kwargs'], {'enable_thinking': False})
        self.assertNotIn('text', data)
        self.assertEqual(local.endpoint({'SUPERVISOR_SELECTION_BASE_URL': 'https://example.com/proxy'}),
                         'https://example.com/proxy/v1/chat/completions')
        self.assertEqual(local.build_request(MODEL, projected, environ={**ENV, 'SUPERVISOR_SELECTION_API_KEY': 'local'}).get_header('Authorization'), 'Bearer local')
        for url in ('http://example.com/v1', 'https://u:p@example.com/v1', 'https://example.com/v1?secret=x'):
            with self.subTest(url=url), self.assertRaises(ContractError):
                local.endpoint({'SUPERVISOR_SELECTION_BASE_URL': url})

    def test_invalid_local_responses_fail_closed(self):
        for raw in (chat('```json\n{}\n```'), chat('{"route":"template","route":"clarify","selections":[]}'),
                    chat('{"route":NaN,"selections":[]}'), chat('[]'), chat(finish='length'),
                    chat(model='Qwen/Qwen3-8B'), {'choices': []}):
            with self.subTest(raw=raw), self.assertRaises(ContractError):
                local.normalize_response(raw, MODEL)
        normalized = local.normalize_response(chat(), MODEL)
        self.assertEqual(normalized['usage'], {'input_tokens': 40, 'output_tokens': 17, 'total_tokens': 57})
        with self.assertRaises(ContractError):
            choose_ids({'route': 'template', 'selections': [{'template_id': 'unregistered'}]}, CATALOG)

    def test_live_factory_primary_local_extraction_openai(self):
        requests = []
        responses = iter((chat(), response(EXTRACTION)))

        def fake_http(request, *, timeout):
            requests.append(request)
            return io.BytesIO(json.dumps(next(responses)).encode())

        real_open = policy.model_open

        def counted_open(request, *, timeout, role):
            return real_open(request, timeout=timeout, role=role, opener=fake_http)

        budget = policy.ExecutionBudget(seconds=60, max_calls=5, terminal_calls=1)
        with patch.dict(os.environ, ENV, clear=True), patch.object(policy, 'model_open', side_effect=counted_open):
            selector = native.make_selector(budget)
            route = selector(Turn('consultation_fixture', 'turn_fixture', QUESTION), CATALOG)
        self.assertEqual(selector.model, 'common')
        self.assertEqual(selector.selection_model, MODEL)
        self.assertEqual(route.selections[0].template_id, 'product_lookup')
        self.assertEqual(route.selections[0].info, {**INFO, 'requested_limit': 0})
        self.assertEqual(len(requests), 2)
        self.assertEqual(requests[0].full_url, local.DEFAULT_BASE_URL + '/chat/completions')
        self.assertIsNone(requests[0].get_header('Authorization'))
        self.assertEqual(json.loads(requests[0].data)['model'], MODEL)
        self.assertEqual(json.loads(json.loads(requests[0].data)['messages'][1]['content']),
                         {'question': QUESTION, 'recent': []})
        self.assertEqual(requests[1].full_url, 'https://api.openai.com/v1/responses')
        self.assertEqual(requests[1].get_header('Authorization'), 'Bearer test-openai')
        self.assertEqual(json.loads(requests[1].data)['model'], 'common')
        self.assertEqual(json.loads(requests[1].data)['text']['format']['name'], 'supervisor_extraction')
        self.assertEqual(selector.request_sizes[0]['schema_bytes'], 0)
        self.assertEqual(selector.attempts, 2)
        self.assertEqual(selector.transport_attempts, 2)
        self.assertEqual(budget.report()['llm_calls'], 2)

    def test_local_failure_does_not_silently_fallback(self):
        requests = []

        def fake_http(request, *, timeout):
            requests.append(request.full_url)
            raise HTTPError(request.full_url, 404, 'not found', None, None)

        selector = OpenAIDecision('common', 'key', mode='structured', selection_model=MODEL, opener=fake_http)
        with patch.dict(os.environ, ENV, clear=True), self.assertRaises(HTTPError):
            selector._request({'question': QUESTION}, 'original', {}, 'supervisor_primary')
        self.assertEqual(requests, [local.DEFAULT_BASE_URL + '/chat/completions'])
        self.assertEqual(selector.attempts, 1)

    def test_legacy_modes_never_receive_local_wire_contract(self):
        with self.assertRaises(ContractError):
            OpenAIDecision('common', 'key', mode='integrated', selection_model=MODEL)
        with self.assertRaises(ContractError):
            OpenAIDecision(MODEL, 'key', mode='structured')
