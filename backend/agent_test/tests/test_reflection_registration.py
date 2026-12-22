"""Common CLI integration, native scores, and isolated network/fixture boundaries."""
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from agent_test import run as cli
from agent_test.common import schema, runner
from agent_test.common.mode_policy import independent_agents, resolve_mode
from agent_test.common.options import Options
from agent_test.reflection_agent import run as native, suite

AGENT = 'reflection_agent'


class ReflectionRegistrationTests(unittest.TestCase):
    def test_registry_and_modes(self):
        self.assertEqual(schema.AGENTS.index(AGENT), 5)
        self.assertEqual(len(independent_agents()), 7)
        self.assertIn(AGENT, independent_agents())
        self.assertNotIn('e2e', independent_agents())
        self.assertEqual(resolve_mode(AGENT, 'auto'), 'live')
        self.assertFalse(schema.load_metrics(AGENT)['weighted'])
        self.assertEqual(len(runner.select_cases(AGENT, 'fixture')), 35)
        self.assertEqual(len(runner.select_cases(AGENT, 'live')), 33)
        self.assertEqual(len(runner.select_cases(AGENT, 'fixture', quick=True)), 3)
        with self.assertRaises(ValueError):
            runner.select_cases(AGENT, 'live', ids=['REF-23'])

    def test_cli_list_and_menu_select_reflection(self):
        stream = io.StringIO()
        with patch.object(cli, 'initialize', return_value={}), redirect_stdout(stream):
            self.assertEqual(cli.main(['--agent', AGENT, '--mode', 'fixture', '--list', '--quick']), 0)
        self.assertIn('REF-01', stream.getvalue())
        self.assertNotIn('REF-04', stream.getvalue())
        # Menu item 6 -> fixture -> quick -> exit; no provider/Judge prompt.
        with patch.object(cli, 'initialize', return_value={}), patch.object(cli, 'execute') as execute, \
                patch('builtins.input', side_effect=['6', '1', '2', '0']), redirect_stdout(io.StringIO()):
            self.assertEqual(cli.menu(), 0)
        self.assertEqual(execute.call_args.args[0], [AGENT])
        self.assertEqual(execute.call_args.args[1].mode, 'fixture')
        self.assertTrue(execute.call_args.kwargs['quick'])

    def test_all_cli_targets_and_explicit_judge_rejected(self):
        with patch.object(cli, 'initialize', return_value={}), patch.object(cli, 'execute', return_value={}) as execute, \
                redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(['--all', '--mode', 'fixture', '--quick']), 1)
        self.assertEqual(execute.call_args.args[0], independent_agents())
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exc:
            cli.main(['--agent', AGENT, '--mode', 'live', '--judge'])
        self.assertEqual(exc.exception.code, 2)

    def test_fixture_scope_restores_network_and_telemetry(self):
        with patch.dict(os.environ, {'LANGFUSE_ENABLED': 'true'}):
            with suite.evaluation_scope('fixture'):
                self.assertEqual(os.environ['LANGFUSE_ENABLED'], 'false')
                with self.assertRaises(PermissionError):
                    sys.audit('socket.getaddrinfo', 'example.invalid', 0, 0, 0, 0)
            self.assertEqual(os.environ['LANGFUSE_ENABLED'], 'true')
            # Audit event alone performs no network IO.
            sys.audit('socket.getaddrinfo', 'example.invalid', 0, 0, 0, 0)

    def test_actual_fixture_shared_report_and_standalone_history(self):
        # One actual Reflection snapshot case; no upstream graph/LLM.
        with tempfile.TemporaryDirectory() as d, patch.object(runner, 'ROOT', Path(d)), \
                redirect_stdout(io.StringIO()):
            summary = runner.execute([AGENT], Options(mode='fixture'), ids=['REF-01'])
            value = summary[AGENT]
            self.assertEqual(value['status_counts'], {'passed': 1})
            self.assertIsNone(value['mean_score_measured_only'])
            self.assertEqual(value['run_status'], 'finished')
            folder, meta = next(runner.previous(AGENT, 'fixture'))
            self.assertEqual(folder.parent.parent, Path(d)/'reports')
            self.assertEqual(meta['evaluation_contract'], native.EVALUATION_CONTRACT)
            self.assertEqual(meta['selected_case_ids'], ['REF-01'])
            self.assertTrue((folder.parent/'summary.json').is_file())
            self.assertTrue((folder.parent/'summary.md').is_file())
            self.assertTrue((folder/'summary.md').is_file())
            self.assertIn('Reflection', (folder.parent/'summary.md').read_text(encoding='utf-8'))
            self.assertEqual(schema.read(folder/'metrics.json')['semantic'], value['semantic'])
            archive = folder.parent.with_suffix('.zip')
            with ZipFile(archive) as z:
                self.assertIn(f'{folder.parent.name}/reflection_agent/results.json', z.namelist())
                self.assertIn(f'{folder.parent.name}/summary.json', z.namelist())
            self.assertEqual(runner.select_cases(AGENT, 'fixture', failed_only=True), [])
            older = '20260101T000000_000000Z_abcdef'
            legacy = Path(d)/AGENT/'results'/('reflection_fixture_'+older)
            schema.write(legacy/'metadata.json', {'agent': AGENT, 'mode': 'fixture', 'run_id': 'reflection_fixture_'+older})
            schema.write(legacy/'results.json', [{'case_id': 'REF-01', 'status': 'failed'}])
            self.assertEqual([p for p, _ in runner.previous(AGENT, 'fixture')], [folder, legacy])

    def test_failed_only_includes_uncertain_and_unrun(self):
        rows = [{'case_id': 'REF-01', 'status': 'passed'},
                {'case_id': 'REF-02', 'status': 'inconclusive'},
                {'case_id': 'REF-03', 'status': 'not_run'}]
        with tempfile.TemporaryDirectory() as d, patch.object(runner, 'ROOT', Path(d)):
            folder = Path(d)/'reports'/'old'/AGENT
            schema.write(folder/'metadata.json', {'agent': AGENT, 'mode': 'fixture', 'run_id': '20260101T000000_000000Z_abcdef'})
            schema.write(folder/'results.json', rows)
            self.assertEqual([c['case_id'] for c in runner.select_cases(AGENT, 'fixture', failed_only=True)], ['REF-02','REF-03'])

    def test_selection_error_has_report_and_does_not_become_previous(self):
        with tempfile.TemporaryDirectory() as d, patch.object(runner, 'ROOT', Path(d)), redirect_stdout(io.StringIO()):
            result = runner.execute([AGENT], Options(mode='fixture'), ids=['MISSING'])
            self.assertEqual(result[AGENT]['run_status'], 'selection_error')
            self.assertEqual(result[AGENT]['planned_cases'], 0)
            self.assertEqual(list(runner.previous(AGENT, 'fixture')), [])
            self.assertEqual(len(list((Path(d)/'reports').glob('*/reflection_agent/metadata.json'))), 1)

    def test_config_missing_and_interrupt_not_success(self):
        cases = native.select(native.load_suite()[0], 'fixture', quick=True)
        with patch.dict(os.environ, {'OPENAI_API_KEY': '', 'OPENAI_MODEL': '', 'SUPERVISOR_PLANNING_MODEL': ''}), \
                patch.object(suite, 'evaluate') as evaluator, redirect_stdout(io.StringIO()):
            _, metrics, meta = suite.run_selected(cases, 'live', run_id='test')
        evaluator.assert_not_called()
        self.assertEqual(meta['status'], 'configuration_error')
        self.assertEqual(metrics['status_counts'], {'not_run': 3})
        with patch.object(suite, 'evaluate', side_effect=KeyboardInterrupt), redirect_stdout(io.StringIO()):
            rows, metrics, meta = suite.run_selected(cases, 'fixture', run_id='test')
        self.assertEqual(meta['status'], 'interrupted')
        self.assertEqual(metrics['status_counts'], {'not_run': 3})
        self.assertFalse(any(r['model_attempts'] is not None for r in rows))

    def test_native_compare_preserves_denominators_and_hash(self):
        pairs = native.select(native.load_suite()[0], 'fixture', ['REF-01'])
        with redirect_stdout(io.StringIO()):
            _, metrics, meta = suite.run_selected(pairs, 'fixture', run_id='first')
        new = {**meta, 'run_id': 'second'}
        compared = suite.compare_native(metrics, new, metrics, meta)
        self.assertTrue(compared['comparable'])
        self.assertEqual(compared['metric_deltas']['case_pass_rate']['delta'], 0)
        self.assertIn('precision', compared['excluded_denominators'])
        self.assertFalse(suite.compare_native(metrics, {**new, 'gold_hash': 'changed'}, metrics, meta)['comparable'])
        self.assertFalse(suite.compare_native(metrics, new, metrics, {'run_id': 'legacy'})['comparable'])


if __name__ == '__main__':
    unittest.main()
