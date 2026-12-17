"""Pure evaluation regressions: no service, API, DB, or other agent required."""
from copy import deepcopy
import os
import socket
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from ..common.metrics import check
from .isolation import api_phase, isolated_case, isolated_scope
from .quality_audit import QUALITY_CRITERIA, QUALITY_IDS, add_quality_criteria, quality_report


def ratings(*, prose=True):
    path = '/final_advice/sections/0/body' if prose else '/diagnostics/code'
    return [check(c['id'], c['group'], True, score=1.0,
                  actual={'evidence': [{'path': path, 'kind': 'quote', 'value_json': '"text"'}]},
                  critical=c.get('critical', False)) for c in QUALITY_CRITERIA]


def grade(rows, *, replay=False, has_answer=True, model_calls=1, judge_enabled=True,
          structural_checks=None):
    return quality_report(rows, add_quality_criteria([], has_answer=has_answer),
                          replay=replay, has_answer=has_answer, model_calls=model_calls,
                          judge_enabled=judge_enabled,
                          structural_checks=structural_checks if structural_checks is not None else [
                              check('contract', 'grounding', True)])


class QualityUnitTests(unittest.TestCase):
    def test_replay_never_has_answer_quality_score(self):
        rows, metrics, report = grade(ratings(), replay=True)
        self.assertIsNone(metrics['answer_quality_score'])
        self.assertIsNone(metrics['llm_answer_quality_score'])
        self.assertTrue(all(r['status'] == 'not_applicable' for r in rows))
        self.assertEqual(report['status'], 'fixture_contract_only')

    def test_actual_prose_score_is_separate_from_contract(self):
        rows = ratings()
        rows[2]['score'] = 0.5
        rows[2]['status'] = 'fail'
        _, metrics, report = grade(rows, structural_checks=[check('contract', 'grounding', False)])
        self.assertEqual(metrics['answer_contract_pass'], 0.0)
        self.assertEqual(metrics['answer_quality_score'], 87.5)
        self.assertEqual(metrics['llm_answer_quality_score'], 87.5)
        self.assertIsNone(metrics['deterministic_answer_quality_score'])
        self.assertFalse(report['contract_pass'])

    def test_diagnostics_only_cannot_prove_prose_quality(self):
        rows, metrics, report = grade(ratings(prose=False))
        self.assertEqual(metrics['answer_quality_coverage'], 0.0)
        self.assertIsNone(metrics['answer_quality_score'])
        self.assertTrue(all(r['status'] == 'review' for r in rows))
        self.assertEqual(report['status'], 'review_required')

    def test_incomplete_ratings_do_not_average_into_full_score(self):
        _, metrics, report = grade(ratings()[:-1])
        self.assertEqual(metrics['answer_quality_coverage'], 0.75)
        self.assertIsNone(metrics['answer_quality_score'])
        self.assertEqual(report['status'], 'review_required')

    def test_no_judge_has_no_quality_score(self):
        rows = [check(c['id'], c['group']) for c in QUALITY_CRITERIA]
        _, metrics, report = grade(rows, judge_enabled=False)
        self.assertIsNone(metrics['answer_quality_score'])
        self.assertEqual(report['status'], 'judge_not_enabled')

    def test_no_answer_has_no_quality_score_even_if_block_is_correct(self):
        _, metrics, report = grade([], has_answer=False, model_calls=0)
        self.assertEqual(metrics['answer_contract_pass'], 1.0)
        self.assertIsNone(metrics['answer_quality_score'])
        self.assertEqual(report['status'], 'no_answer')

    def test_deterministic_answer_is_distinct_from_llm(self):
        _, metrics, report = grade(ratings(), model_calls=0)
        self.assertEqual(metrics['deterministic_answer_quality_score'], 100.0)
        self.assertIsNone(metrics['llm_answer_quality_score'])
        self.assertEqual(report['source'], 'deterministic_answer')

    def test_gold_criteria_are_not_modified(self):
        original = [{'id': 'case_semantic', 'group': 'quality', 'description': 'criterion'}]
        copy = deepcopy(original)
        all_criteria = add_quality_criteria(original, has_answer=True)
        self.assertEqual(original, copy)
        self.assertEqual({c['id'] for c in all_criteria}, QUALITY_IDS | {'case_semantic'})
        with self.assertRaises(ValueError):
            add_quality_criteria(all_criteria, has_answer=True)


class IsolationUnitTests(unittest.TestCase):
    def test_fixture_rejects_real_python_dns(self):
        with isolated_scope('fixture') as report:
            with self.assertRaises(PermissionError):
                socket.getaddrinfo('localhost', 80)
        self.assertEqual(report['blocked'][0]['event'], 'socket.getaddrinfo')

    def test_live_rejects_external_operations_in_local_phase(self):
        with isolated_scope('live') as report:
            for event, args in [('socket.connect', (None, ('localhost', 7687))),
                                ('subprocess.Popen', ('cmd', [], None, None)),
                                ('urllib.Request', ('https://api.openai.com/v1/responses', None, {}, 'POST'))]:
                with self.assertRaises(PermissionError):
                    sys.audit(event, *args)
        self.assertEqual(len(report['blocked']), 3)
        self.assertEqual(sum(report['http_requests'].values()), 0)

    def test_live_api_phase_only_accepts_responses_endpoint(self):
        with isolated_scope('live') as report:
            for phase in ('advice_model', 'judge'):
                with api_phase(phase, enabled=True):
                    sys.audit('urllib.Request', 'https://api.openai.com/v1/responses', None, {}, 'POST')
                    for url in ('http://api.openai.com/v1/responses', 'https://example.invalid/v1/responses',
                                'https://api.openai.com/v1/responses?key=secret'):
                        with self.assertRaises(PermissionError):
                            sys.audit('urllib.Request', url, None, {}, 'POST')
            with self.assertRaises(PermissionError):
                sys.audit('socket.getaddrinfo', 'localhost', 80, 0, 0, 0)
        self.assertEqual(report['http_requests'], {'advice_model': 1, 'judge': 1})
        self.assertEqual(len(report['blocked']), 7)
        self.assertNotIn('secret', repr(report))

    def test_fixture_cannot_enable_model_phase(self):
        with isolated_scope('fixture') as report:
            with api_phase('advice_model', enabled=True):
                with self.assertRaises(PermissionError):
                    sys.audit('urllib.Request', 'https://api.openai.com/v1/responses', None, {}, 'POST')
        self.assertEqual(report['http_requests']['advice_model'], 0)

    def test_langfuse_environment_restored(self):
        with patch.dict(os.environ, {'LANGFUSE_ENABLED': 'true'}):
            with isolated_scope('live'):
                self.assertEqual(os.environ['LANGFUSE_ENABLED'], 'false')
            self.assertEqual(os.environ['LANGFUSE_ENABLED'], 'true')

    def test_swallowed_isolation_violation_still_fails_gate(self):
        @isolated_case
        def fake(case, opts):
            try:
                sys.audit('socket.connect', None, ('localhost', 5432))
            except PermissionError:
                pass
            return {'checks': [], 'actual': {'quality_evaluation': {'contract_pass': True}},
                    'case_metrics': {'answer_contract_pass': 1.0}, 'observations': {}}
        row = fake({}, SimpleNamespace(mode='live'))
        self.assertEqual(row['checks'][0]['status'], 'fail')
        self.assertEqual(row['case_metrics']['answer_contract_pass'], 0.0)
        self.assertFalse(row['actual']['quality_evaluation']['contract_pass'])
        self.assertEqual(row['case_metrics']['isolation_pass'], 0.0)

    def test_successful_isolation_is_recorded(self):
        @isolated_case
        def fake(case, opts):
            return {'checks': [], 'case_metrics': {'answer_contract_pass': 1.0}, 'observations': {}}
        row = fake({}, SimpleNamespace(mode='fixture'))
        self.assertEqual(row['checks'][0]['status'], 'pass')
        self.assertEqual(row['case_metrics']['isolation_pass'], 1.0)


class StandaloneEntryTests(unittest.TestCase):
    def test_fixture_entry_only_selects_final_advice(self):
        from .run import main
        from types import ModuleType
        from unittest.mock import Mock
        options = ModuleType('agent_test.common.options')
        options.Options = SimpleNamespace
        runner = ModuleType('agent_test.common.runner')
        runner.execute = Mock(return_value={'final_advice_agent': {
            'run_status': 'finished', 'planned_cases': 1, 'status_counts': {'passed': 1}}})
        runner.select_cases = Mock()
        with patch.dict(sys.modules, {'agent_test.common.options': options,
                                      'agent_test.common.runner': runner}), patch.dict(os.environ):
            self.assertEqual(main(['--mode', 'fixture', '--case', 'ADV-002']), 0)
        args, kwargs = runner.execute.call_args
        self.assertEqual(args[0], ('final_advice_agent',))
        self.assertFalse(args[1].judge)
        self.assertEqual(kwargs['ids'], ['ADV-002'])
        runner.select_cases.assert_not_called()

    def test_live_entry_defaults_to_judge_and_uses_local_timeout(self):
        from .run import main
        from pathlib import Path
        from types import ModuleType
        from unittest.mock import Mock
        options = ModuleType('agent_test.common.options')
        options.Options = SimpleNamespace
        runner = ModuleType('agent_test.common.runner')
        runner.execute = Mock(return_value={})
        runner.select_cases = Mock()
        schema = ModuleType('agent_test.common.schema')
        schema.BACKEND = Path('.')
        dotenv = ModuleType('dotenv')
        dotenv.load_dotenv = Mock()
        with patch.dict(sys.modules, {'agent_test.common.options': options,
                                      'agent_test.common.runner': runner,
                                      'agent_test.common.schema': schema,
                                      'dotenv': dotenv}), patch.dict(os.environ):
            main(['--mode', 'live', '--timeout', '45'])
        args, _ = runner.execute.call_args
        self.assertEqual(args[0], ('final_advice_agent',))
        self.assertTrue(args[1].judge)
        self.assertEqual(args[1].timeout, 45)
        dotenv.load_dotenv.assert_called_once()
