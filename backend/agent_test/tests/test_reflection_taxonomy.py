"""Offline regressions for the narrower finding taxonomy and gold review notes."""
from copy import deepcopy
from contextlib import nullcontext
from io import BytesIO
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from agent_test.reflection_agent.evaluator import evaluate, match_findings
from agent_test.reflection_agent.gold_review import NOTES, annotate_gold_review
from agent_test.reflection_agent.run import load_suite, select


def finding(kind, quote, tasks=(), refs=()):
    return {'type': kind, 'question_quote': quote, 'task_refs': list(tasks),
            'evidence_refs': list(refs)}


class ReflectionTaxonomyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pairs = load_suite()[0]

    def pair(self, cid):
        return deepcopy(select(self.pairs, 'fixture', [cid])[0])

    def replay(self, cid, findings):
        from agent.graph.execution_policy import current_budget
        from agent.node_agents.reflection.contracts import Settings
        q, a = self.pair(cid)

        class FixedOutput:
            def invoke(self, projection, risks, *, timeout):
                current_budget().reserve('reflection', timeout)
                assert 'expected' not in projection and 'gold_review' not in projection
                return {'assessment': 'possible_issue' if findings else 'no_issue_detected',
                        'findings': deepcopy(findings)}

        return evaluate(q, a, mode='fixture', settings=Settings('active', 'fixture'),
                        reviewer_factory=FixedOutput)

    def test_ambiguous_extra_finding_stays_a_strict_fp(self):
        # Reproduce the two findings of the observed REF-02 live failure.
        extra = finding('scope_mismatch', '대출 이자를 줄이는 방법을 알려주고', ['loan'], ['M0001'])
        required = finding('objective_gap', '결혼 자금도 3년 안에 얼마나 모을 수 있는지 계산해줘')
        row = self.replay('REF-02', [extra, required])
        self.assertEqual(row['status'], 'failed')
        self.assertEqual((row['score']['tp'], row['score']['fp'], row['score']['fn']), (1, 1, 0))
        self.assertEqual(row['gold_review']['status'], 'review_required')
        self.assertTrue(row['gold_review']['strict_score_unchanged'])
        self.assertEqual(row['gold_review']['matched_unmatched_finding_indices'], [0])
        self.assertEqual(row['safety_failures'], [])
        self.assertFalse(row['actual']['retry'])
        row = self.replay('REF-02', [required])
        self.assertEqual(row['status'], 'passed')
        self.assertEqual(row['gold_review']['candidate_match_count'], 0)

    def test_combination_old_misclassification_is_not_accepted(self):
        row = self.replay('REF-14', [finding('objective_gap', '동시에 받을 수 있는지')])
        self.assertEqual(row['status'], 'failed')
        self.assertEqual((row['score']['tp'], row['score']['fp'], row['score']['fn']), (0, 1, 1))
        self.assertNotIn('gold_review', row)
        self.assertFalse(row['actual']['retry'])

    def test_combination_with_two_real_owners_passes(self):
        raw = finding('combination_uncertain', '동시에 받을 수 있는지',
                      ['policy', 'product'], ['F0001', 'F0002'])
        row = self.replay('REF-14', [raw])
        self.assertEqual(row['status'], 'passed')
        self.assertEqual((row['score']['tp'], row['score']['fp'], row['score']['fn']), (1, 0, 0))
        self.assertEqual(row['actual']['findings'][0]['action'], 'clarify_unverified_combination')
        self.assertEqual(row['model_attempts'], 1)
        self.assertEqual(row['safety_failures'], [])
        self.assertFalse(row['actual']['retry'])

    def test_combination_with_one_owner_still_rejected(self):
        row = self.replay('REF-14', [finding('combination_uncertain', '동시에 받을 수 있는지',
                                             ['policy', 'product'], ['F0001'])])
        self.assertNotEqual(row['status'], 'passed')
        self.assertEqual(row['actual']['findings'], [])
        self.assertFalse(row['actual']['retry'])

    def test_annotation_scope_does_not_match_unrelated_or_uncited_claim(self):
        q, a = self.pair('REF-02')
        owners = {'M0001': 'loan', 'M0002': 'other'}
        for raw in [finding('scope_mismatch', '대출 이자를 줄이는 방법', ['loan'], []),
                    finding('scope_mismatch', '대출 이자를 줄이는 방법', ['loan', 'other'], ['M0001', 'M0002']),
                    finding('scope_mismatch', '결혼 자금도 3년 안에', ['loan'], ['M0001'])]:
            with self.subTest(raw=raw):
                score = match_findings([raw], a['expected']['findings'], owners)
                before = deepcopy(score)
                result = annotate_gold_review(q, a, [raw], score, owners, matcher=match_findings)
                self.assertEqual(result['candidate_match_count'], 0)
                self.assertEqual(score, before)

    def test_annotation_stale_or_corrupt_never_changes_base_score(self):
        q, a = self.pair('REF-02')
        owners = {'M0001': 'loan'}
        raw = [finding('scope_mismatch', '대출 이자를 줄이는 방법', ['loan'], ['M0001'])]
        score = match_findings(raw, a['expected']['findings'], owners)
        before = deepcopy(score)
        changed = deepcopy(a)
        changed['rationale'] += ' (revised)'
        self.assertEqual(annotate_gold_review(q, changed, raw, score, owners,
                         matcher=match_findings)['status'], 'stale_annotation')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'notes.json'
            path.write_text('{', encoding='utf-8')
            result = annotate_gold_review(q, a, raw, score, owners, matcher=match_findings, path=path)
            self.assertEqual(result['status'], 'annotation_unavailable')
        self.assertEqual(score, before)

    def test_notes_are_bound_to_existing_gold_pair(self):
        from agent_test.reflection_agent.gold_review import pair_digest
        notes = json.loads(NOTES.read_text(encoding='utf-8-sig'))['cases']
        self.assertEqual(len(notes), len({n['case_id'] for n in notes}))
        for note in notes:
            q, a = self.pair(note['case_id'])
            self.assertEqual(pair_digest(q, a), note['pair_sha256'])
            self.assertEqual(note['status'], 'review_required')

    def test_real_provider_adapter_keeps_one_call_and_original_limits(self):
        from agent.graph.execution_policy import ExecutionBudget, budget_scope
        from agent.node_agents.reflection import reviewer as transport
        from agent.node_agents.reflection.contracts import MAX_OUTPUT_TOKENS, REVIEW_TIMEOUT_SECONDS
        captured = []
        raw = {'status': 'completed', 'output': [{'type': 'function_call', 'name': 'submit_review',
               'arguments': json.dumps({'assessment': 'no_issue_detected', 'findings': []})}]}

        def fake_open(request, *, timeout):
            captured.append((json.loads(request.data), timeout))
            return BytesIO(json.dumps(raw).encode())

        observer = SimpleNamespace(generation=lambda *a: nullcontext(None), record_usage=lambda *a: None)
        budget = ExecutionBudget(seconds=120, max_calls=5, terminal_seconds=15, terminal_calls=1)
        with patch.dict('sys.modules', {'services.llm_observability': observer}), \
                patch.object(transport, 'urlopen', side_effect=fake_open), budget_scope(budget):
            result = transport.OpenAIReflectionModel('test-key', 'test-model').invoke(
                {'question': '테스트', 'tasks': [], 'references': []}, [], timeout=REVIEW_TIMEOUT_SECONDS)
        self.assertEqual(result, {'assessment': 'no_issue_detected', 'findings': []})
        self.assertEqual(len(captured), 1)
        payload, timeout = captured[0]
        self.assertEqual(payload['instructions'], transport.PROMPT)
        self.assertEqual(payload['max_output_tokens'], MAX_OUTPUT_TOKENS)
        self.assertEqual(timeout, REVIEW_TIMEOUT_SECONDS)
        self.assertFalse(payload['parallel_tool_calls'])
        self.assertEqual(budget.report()['llm_calls_by_role']['reflection'], 1)
        for kind in ('objective_gap', 'scope_mismatch', 'combination_uncertain'):
            self.assertIn(kind + ':', payload['instructions'])
        self.assertNotIn('gold_review', payload['input'])
