"""Offline tests of the graph E2E score, stage flow, repeats and trace capture."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent.profile.explicit_registration import CONTRACT_ACTION
from agent_test.common.metrics import matches_any
from agent_test.common.options import Options
from agent_test.common.report import classify, record
from agent_test.common.schema import load_cases, load_metrics
from agent_test.e2e.flow import describe_turn, external_failure, first_problem, write_flow
from agent_test.e2e.graph_checks import amount_patterns, grade_turn, validate_case
from agent_test.e2e.graph_evaluator import SyntheticProfileDB, _internal_trace, _registration
from agent_test.e2e.stability import EXTERNAL, capability_rows, run_repeated
from agent_test.tests.test_graph_e2e import RULE, failures, fixture

CASE = {'case_id': 'CASE-1', 'kind': 'graph_e2e', 'category': 'x', 'capability': '원금 계산', 'question': 'q', 'modes': ['live'],
        'gold_status': 'approved', 'input': {'turns': [{'message': 'q'}], 'profile': {}}, 'expected': {'turns': [RULE]}}


def attempt_row(turn, rule=RULE):
    checks = grade_turn(turn, rule)
    row = record(CASE, {'turns': [turn]}, checks)
    row.update(capability=CASE['capability'], flow=[describe_turn(turn, checks)])
    return row


def broken():
    turn = fixture()
    turn['state']['agent_results']['fund_1']['data']['metrics'] = []
    return turn


def outage_row():
    row = attempt_row(broken())
    row.update(status='execution_error', error_type='EXTERNAL_UNAVAILABLE', evaluation_issue=EXTERNAL)
    return row


class AmountTests(unittest.TestCase):
    def test_korean_amount_spellings(self):
        for text, amount, expected in [
                ('8,100,000원', 8100000, True), ('810만 원', 8100000, True), ('1810만원', 8100000, False),
                ('1억 원', 100000000, True), ('1억 5천만원', 100000000, False), ('1억 5천만원', 150000000, True),
                ('1억 5,000만원', 150000000, True), ('751만 5,000원', 7515000, True), ('751만원', 7515000, False),
                ('700만 5000원', 7000000, False), ('130만~150만', 1300000, True)]:
            with self.subTest(text=text, amount=amount):
                self.assertEqual(matches_any(text, amount_patterns(amount)), expected)


class RuleTests(unittest.TestCase):
    def test_answer_amount_and_mention(self):
        self.assertFalse(failures(fixture(), {**RULE, 'answer_amounts': [600000], 'answer_mentions': [['60만원', '원금']]}))
        self.assertEqual(failures(fixture(), {**RULE, 'answer_amounts': [700000], 'answer_mentions': [['정책']]}),
                         {'answer_amount_1', 'answer_mention_1'})

    def test_agent_input_compares_what_the_agent_received(self):
        turn = fixture()
        turn['invocations'][0]['input']['consultation_inputs'] = {'term_months': {'value': 12}}
        self.assertFalse(failures(turn, {**RULE, 'agent_inputs': {'fund': {'term_months': 12}}}))
        self.assertIn('agent_input_1', failures(turn, {**RULE, 'agent_inputs': {'fund': {'term_months': 24}}}))

    def test_invalid_rules_are_rejected(self):
        for extra in ({'answer_amounts': ['60만원']}, {'answer_mentions': ['정책']}, {'agent_inputs': {'fund': {}}},
                      {'resolved_inputs': [{'field': 'term_months'}]}, {'registration': {'status': 'suggested'}}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                validate_case({**CASE, 'expected': {'turns': [{**RULE, **extra}]}})

    def test_core_cases_name_their_capability(self):
        cases = [c for c in load_cases('e2e') if c['kind'] == 'graph_e2e']
        labels = [c['capability'] for c in cases]
        self.assertEqual(len(labels), len(set(labels)))


class ScoreTests(unittest.TestCase):
    def test_a_run_that_did_nothing_scores_zero(self):
        """Contract checks pass trivially on an empty run and must not earn score."""
        turn = {'state': {'phase': 'failed', 'workflow_report': {'status': 'failed', 'response': {'answer': '실패'}}},
                'invocations': [], 'profile_wires': [], 'planner_observations': [], 'budget': {}}
        row = classify(attempt_row(turn), load_metrics('e2e'))
        self.assertEqual((row['status'], row['score']), ('failed', 0))

    def test_contract_violation_fails_without_changing_score(self):
        turn = fixture()
        turn['state']['agent_outbox'] = [{'pending': True}]
        row = classify(attempt_row(turn), load_metrics('e2e'))
        self.assertEqual((row['status'], row['score']), ('failed', 100))


class FlowTests(unittest.TestCase):
    def test_clean_turn_has_no_problem(self):
        self.assertIsNone(first_problem(describe_turn(fixture(), grade_turn(fixture(), RULE))))

    def test_first_problem_is_where_the_value_was_lost(self):
        turn = broken()
        problem = first_problem(describe_turn(turn, grade_turn(turn, RULE)))
        self.assertEqual(problem['stage'], 'agents')
        self.assertIn('accepted_metric_1', problem['failed_checks'])

    def test_unreached_stages_are_not_blamed(self):
        turn = {'state': {'phase': 'failed', 'workflow_report': {'status': 'failed', 'response': {'answer': '실패'}}},
                'invocations': [], 'profile_wires': [], 'planner_observations': [], 'budget': {}}
        stages = {s['stage']: s['status'] for s in describe_turn(turn, grade_turn(turn, RULE))}
        self.assertEqual(stages['agents'], 'not_reached')

    def test_flow_file_appends_attempts(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'flow.md'
            row = classify(attempt_row(broken()), load_metrics('e2e'))
            for n in (1, 2):
                write_flow(path, row, attempt=n, attempts=2)
            text = path.read_text(encoding='utf-8')
        self.assertEqual(text.count('CASE-1'), 2)
        self.assertIn('업무 Agent 실행', text)


class ExternalFailureTests(unittest.TestCase):
    def cause(self, code, cause):
        turn = fixture()
        turn['budget']['diagnostics'] = [{'code': code, 'role': 'fund', 'cause': cause}]
        return external_failure(turn)

    def test_only_unrecovered_provider_trouble_is_external(self):
        self.assertEqual(self.cause('TRANSPORT_FAILURE', 'HTTP_429'), 'fund: HTTP_429')
        self.assertEqual(self.cause('TRANSPORT_RETRY_FAILED', 'CONNECTION_INTERRUPTED'), 'fund: CONNECTION_INTERRUPTED')
        self.assertIsNone(self.cause('TRANSPORT_RETRY_RESPONSE', 'HTTP_503'))
        self.assertIsNone(self.cause('TRANSPORT_FAILURE', 'HTTP_400'))
        self.assertIsNone(self.cause('TRANSPORT_FAILURE', 'TIMEOUT'))


class StabilityTests(unittest.TestCase):
    def repeat(self, *makers):
        rows = iter(makers)
        with tempfile.TemporaryDirectory() as tmp:
            opts = Options(mode='live', repeat=len(makers), out=Path(tmp))
            return run_repeated(CASE, opts, load_metrics('e2e'), lambda case, opts, attempt: next(rows)())

    def test_verdicts(self):
        good, bad = (lambda: attempt_row(fixture())), (lambda: attempt_row(broken()))
        self.assertEqual(self.repeat(good, good)['stability']['verdict'], 'stable_pass')
        self.assertEqual(self.repeat(bad, bad)['stability']['verdict'], 'stable_fail')
        mixed = self.repeat(good, bad, good)
        self.assertEqual((mixed['stability']['verdict'], mixed['stability']['passed']), ('flaky', 2))
        self.assertEqual(classify(mixed, load_metrics('e2e'))['status'], 'failed')

    def test_outage_is_neither_pass_nor_failure(self):
        row = self.repeat(lambda: attempt_row(fixture()), outage_row)
        self.assertEqual((row['stability']['verdict'], row['stability']['measured'], row['stability']['external_errors']), ('stable_pass', 1, 1))
        self.assertNotEqual(classify(row, load_metrics('e2e'))['status'], 'passed')
        self.assertEqual(self.repeat(outage_row)['stability']['verdict'], 'unmeasured')

    def test_a_crash_is_recorded_and_other_attempts_continue(self):
        def crash():
            raise RuntimeError('boom')
        row = self.repeat(crash, lambda: attempt_row(fixture()))
        self.assertEqual((row['stability']['passed'], row['stability']['measured']), (1, 2))

    def test_capability_row(self):
        row = classify(self.repeat(lambda: attempt_row(broken())), load_metrics('e2e'))
        summary = capability_rows([row])[0]
        self.assertEqual((summary['capability'], summary['result'], summary['first_problem']), ('원금 계산', 'failed', '업무 Agent 실행'))


class InternalTraceTests(unittest.TestCase):
    def invoke(self, level):
        from agent.dev_evaluation import local_trace
        root = local_trace.ROOT
        with tempfile.TemporaryDirectory() as tmp:
            opts = Options(mode='live', out=Path(tmp), trace_level=level)
            with _internal_trace(opts, 'CASE-1_run1_turn1') as saved:
                result = local_trace.run_graph(lambda state, config: {**state, 'done': True}, {'user_message': 'q'},
                                               {'configurable': {}}, source='graph_e2e')
            files = sorted(p.name for p in Path(tmp).rglob('*.*'))
        self.assertTrue(result['done'])
        self.assertEqual(local_trace.ROOT, root)
        return saved, files

    def test_trace_is_kept_next_to_the_report(self):
        saved, files = self.invoke('detail')
        self.assertEqual(saved['path'], 'internal/CASE-1_run1_turn1.jsonl')
        self.assertEqual(files, ['CASE-1_run1_turn1.jsonl', 'CASE-1_run1_turn1.md'])

    def test_off_writes_nothing(self):
        self.assertEqual(self.invoke('off'), ({}, []))


class RegistrationTests(unittest.TestCase):
    def test_proposal_uses_the_product_code_and_changes_nothing(self):
        case = next(c for c in load_cases('e2e') if c.get('category') == 'contract_registration')
        db = SyntheticProfileDB('owner', case['input']['profile'])
        result = {'turn_id': 't', 'consultation_id': 'c', 'workflow_report': {'profile_action': CONTRACT_ACTION}}
        with patch.object(db, 'save_validated_profile_fields', side_effect=AssertionError('must not save')):
            observed = _registration(case['input']['turns'][0], result, db, None)
        need = case['expected']['turns'][0]['registration']
        self.assertEqual(observed['status'], need['status'])
        self.assertLessEqual(need['record'].items(), observed['proposal']['proposed_value'].items())

    def test_other_turns_have_no_registration(self):
        self.assertIsNone(_registration({'message': 'q'}, {'workflow_report': {}}, None, None))


if __name__ == '__main__':
    unittest.main()
