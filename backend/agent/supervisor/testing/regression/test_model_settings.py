"""Offline regression of model resolution and the real live construction path."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
import os

from agent.supervisor.services.llm.model_settings import model_for, semantic_routing_enabled


class ModelSettingsTests(TestCase):
    def test_common_model_is_enough(self):
        env = {'OPENAI_MODEL': ' common '}
        self.assertEqual(model_for('decision', env), 'common')
        self.assertEqual(model_for('planning', env), 'common')
        self.assertTrue(semantic_routing_enabled(env))

    def test_role_overrides_independent(self):
        env = {'OPENAI_MODEL': 'common', 'SUPERVISOR_DECISION_MODEL': 'classifier',
               'SUPERVISOR_PLANNING_MODEL': 'planner'}
        self.assertEqual(model_for('decision', env), 'classifier')
        self.assertEqual(model_for('planning', env), 'planner')
        env.pop('SUPERVISOR_DECISION_MODEL')
        self.assertEqual(model_for('decision', env), 'common')

    def test_blank_inherits_and_planning_only_legacy(self):
        env = {'OPENAI_MODEL': '  ', 'SUPERVISOR_DECISION_MODEL': '\t',
               'SUPERVISOR_PLANNING_MODEL': 'legacy-planner'}
        self.assertEqual(model_for('decision', env), 'legacy-planner')
        self.assertEqual(model_for('planning', env), 'legacy-planner')

    def test_decision_only_never_used_for_planning(self):
        env = {'SUPERVISOR_DECISION_MODEL': 'classifier'}
        self.assertEqual(model_for('decision', env), 'classifier')
        self.assertEqual(model_for('planning', env), '')
        self.assertEqual(model_for('decision', {}), '')
        with self.assertRaises(ValueError):
            model_for('other', env)

    def test_legacy_opt_out(self):
        for flag in ('false', '0', ' OFF ', 'no'):
            self.assertFalse(semantic_routing_enabled({'SUPERVISOR_SEMANTIC_ROUTING_ENABLED': flag}))
        self.assertTrue(semantic_routing_enabled({}))
        self.assertTrue(semantic_routing_enabled({'SUPERVISOR_SEMANTIC_ROUTING_ENABLED': 'true'}))

    def test_native_selector_inherits_and_mock_injection_does_not_call(self):
        from agent.supervisor.engine.execution import native_runtime as native
        sup = SimpleNamespace(budget=None)
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'fixture-key', 'OPENAI_MODEL': 'common'}, clear=True):
            selector = native.configured_selector(sup, None, None, False)
            self.assertEqual(selector.model, 'common')
            self.assertIsNone(native.configured_selector(sup, None, None, True))
            self.assertEqual(native.configured_selector(sup, None, True, True).model, 'common')
            with patch.dict(os.environ, {'SUPERVISOR_SEMANTIC_ROUTING_ENABLED': 'true'}):
                self.assertIsNone(native.configured_selector(sup, None, None, True))
            with patch.dict(os.environ, {'SUPERVISOR_SEMANTIC_ROUTING_ENABLED': 'false'}):
                self.assertIsNone(native.configured_selector(sup, None, None, False))
            with patch.dict(os.environ, {'SUPERVISOR_DECISION_MODEL': 'classifier'}):
                self.assertEqual(native.make_selector(None).model, 'classifier')
        with patch.dict(os.environ, {'OPENAI_MODEL': 'common'}, clear=True):
            self.assertIsNone(native.make_selector(None))

    def test_common_model_route_payload_and_budget(self):
        import io
        import json
        from agent.graph import execution_policy as policy
        from agent.supervisor.engine.execution import native_runtime as native
        from agent.supervisor.engine.semantic_contracts import Template, Turn

        question = 'Example savings product lookup'
        catalog = {'product_lookup': Template('product_lookup', 'Product lookup', 'Public product facts')}
        response = {'route': 'template', 'selections': [{'template_id': 'product_lookup'}]}
        missing = {'start': -1, 'end': -1}
        info = {'targets': [{'domain': 'product', 'name': 'Example savings product', 'institution_name': ''}],
                'product_types': [], 'institution_name': '', 'aspects': []}
        extraction = {'slots': {'product_lookup': {'constraints': [], 'reference': {'kind': 'none', 'evidence': missing}, 'info': info}},
                      'excluded_agents': [], 'memory_opt_out': missing, 'consultation_reality': 'unknown',
                      'reality_evidence': missing, 'memory_storage_opt_out': missing}
        responses = iter((response, extraction))
        requests = []

        def fake_http(request, *, timeout):
            requests.append(json.loads(request.data))
            return io.BytesIO(json.dumps({'status': 'completed', 'output': [
                {'content': [{'type': 'output_text', 'text': json.dumps(next(responses))}]}
            ]}).encode())

        real_open = policy.model_open

        def counted_open(request, *, timeout, role):
            return real_open(request, timeout=timeout, role=role, opener=fake_http)

        budget = policy.ExecutionBudget(seconds=60, max_calls=5, terminal_calls=1)
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'fixture-key', 'OPENAI_MODEL': 'common'}, clear=True):
            with patch.object(policy, 'model_open', side_effect=counted_open):
                selector = native.make_selector(budget)
                route = selector(Turn('consultation_fixture', 'turn_fixture', question), catalog)
        self.assertEqual(selector.mode, 'structured')
        self.assertEqual(route.selections[0].template_id, 'product_lookup')
        self.assertEqual(route.selections[0].info, {**info, 'requested_limit': 0})
        self.assertEqual(len(requests), 2)
        self.assertEqual([r['model'] for r in requests], ['common', 'common'])
        self.assertEqual([r['text']['format']['name'] for r in requests], ['supervisor_primary', 'supervisor_extraction'])
        schema = requests[0]['text']['format']['schema']
        self.assertEqual(set(response), set(schema['required']))
        self.assertEqual(set(response['selections'][0]), set(schema['properties']['selections']['items']['required']))
        self.assertEqual(budget.report()['llm_calls'], 2)
        self.assertEqual([e['name'] for e in budget.report()['events']].count('llm.decision'), 2)

    def test_live_factory_and_offline_constructor(self):
        from agent.supervisor import Supervisor
        from agent.supervisor.services.llm.openai_api import OpenAIDecider
        planner = OpenAIDecider('fixture-key', 'common')
        env = {'OPENAI_API_KEY': 'fixture-key', 'OPENAI_MODEL': 'common'}
        with patch.dict(os.environ, env, clear=True):
            with patch.object(OpenAIDecider, 'from_env', return_value=planner):
                web = Supervisor.from_env()
                cli = Supervisor.from_env(planner=planner)
            self.assertTrue(web.adaptive and cli.adaptive)
            self.assertEqual(web.semantic_selector.model, 'common')
            self.assertEqual(cli.semantic_selector.model, 'common')
            self.assertIsNone(Supervisor(lambda _: {}).semantic_selector)
            with patch.dict(os.environ, {'SUPERVISOR_SEMANTIC_ROUTING_ENABLED': 'false'}):
                self.assertTrue(Supervisor.from_env(planner=planner).strict_runtime)
            with patch.dict(os.environ, {'SUPERVISOR_ADAPTIVE_ENABLED': 'false'}):
                legacy = Supervisor.from_env(planner=planner)
                self.assertTrue(legacy.adaptive and legacy.strict_runtime)
                self.assertIsNotNone(legacy.semantic_selector)

    def test_auxiliary_schemas_keep_planning_model(self):
        from agent.supervisor.engine.adaptive_decision import ContextDecisionModel
        from agent.supervisor.planning.tasks.info_catalog import LiveInfoClassifier
        from agent.supervisor.planning.tasks.router import ModelSelector
        from agent.supervisor.engine.decision.selector import OpenAIDecision
        env = {'OPENAI_API_KEY': 'fixture-key', 'OPENAI_MODEL': 'common',
               'SUPERVISOR_DECISION_MODEL': 'classifier', 'SUPERVISOR_PLANNING_MODEL': 'planner'}
        with patch.dict(os.environ, env, clear=True):
            self.assertEqual(OpenAIDecision().model, 'classifier')
            self.assertEqual(ContextDecisionModel.from_env().model, 'planner')
            self.assertEqual(LiveInfoClassifier().model, 'planner')
            self.assertEqual(ModelSelector().model, 'planner')
