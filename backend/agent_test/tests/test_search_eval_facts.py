"""사실 조회(facts) 응답 채점: 후보 대신 대상별 사실을 돌려준 실행을 후보 기준으로만 채점하지 않는다."""
import json
import unittest
from pathlib import Path
from unittest import mock

from agent_test.common import search_eval
from agent_test.common.options import Options
from agent_test.common.report import classify

FP = 'a' * 64
AS_OF = '2026-11-30'
CONFIG = json.loads((Path(__file__).resolve().parents[1] / 'financial_product_agent' / 'metrics.json').read_text())
KAKAO, KBANK = 'fss:deposit:kakao', 'fss:deposit:kbank'


def fact(pid, field, value):
    return {'entity_ref': {'kind': 'product_id', 'id': pid}, 'field': field, 'status': 'verified', 'value': value}


def rates(pid, *option_ids):
    return fact(pid, 'rate_options', [{'rate_option_id': o} for o in option_ids])


def case(expected):
    return {'case_id': 'T-1', 'question': 'q', 'kind': 'live_reference', 'gold_status': 'approved',
            'data_version': FP, 'evaluation_as_of': AS_OF,
            'input': {'search_spec': {}, 'delegate': True, 'candidate_limit': 3, 'profile_view': {}},
            'expected': {'expected_status': 'completed', **expected},
            'evaluation': {'top_k': 3, 'relevance_set_complete': True}}


def evaluate(c, data, retrieved=()):
    """저장된 에이전트 응답을 재생해 채점한다(LLM·DB 호출 없음)."""
    class Replay:
        def __init__(self, observe_search):
            self.observe_search = observe_search

        def invoke(self, payload):
            self.observe_search({'as_of': AS_OF})
            return {'status': 'completed', 'data': data}

    with mock.patch('agent.node_agents.search.console.make_agent', lambda d, s, sel, planner=None: Replay(s)), \
         mock.patch('agent.node_agents.search.retrieval.live_search', lambda req: {'hits': [{'source_id': i} for i in retrieved]}):
        row = search_eval.run(c, Options(mode='live', catalog_fingerprint=FP), 'product')
    return classify(row, CONFIG)


def checks(row):
    return {c['name']: c['status'] for c in row['checks']}


class FactsAnswerGradingTests(unittest.TestCase):
    def test_rate_comparison_answered_with_facts_is_graded_on_targets_and_rate_options(self):
        c = case({'relevant_ids': [KAKAO, KBANK], 'optimal_ids': [KAKAO],
                  'eligibility_status': {KAKAO: 'eligible', KBANK: 'eligible'},
                  'expected_rate_option_ids': {KAKAO: ['kakao:12'], KBANK: ['kbank:12']}})
        row = evaluate(c, {'mode': 'facts', 'candidates': [],
                           'facts': [rates(KAKAO, 'kakao:12', 'kakao:6'), rates(KBANK, 'kbank:12')]})
        got = checks(row)
        self.assertEqual(got['top_k_coverage'], 'pass')
        self.assertEqual(got['relevance_of_candidates'], 'pass')
        self.assertEqual(got[f'rate_option:{KAKAO}'], 'pass')
        self.assertEqual(got['optimal_hit@1'], 'not_applicable')
        self.assertEqual(row['status'], 'passed')

    def test_facts_missing_expected_rate_option_fail(self):
        c = case({'relevant_ids': [KAKAO], 'optimal_ids': [KAKAO], 'eligibility_status': {KAKAO: 'eligible'},
                  'expected_rate_option_ids': {KAKAO: ['kakao:12']}})
        row = evaluate(c, {'mode': 'facts', 'candidates': [], 'facts': [rates(KAKAO, 'kakao:6')]})
        self.assertEqual(checks(row)[f'rate_option:{KAKAO}'], 'fail')

    def test_facts_about_other_product_do_not_cover_target(self):
        c = case({'relevant_ids': [KAKAO], 'optimal_ids': [KAKAO], 'eligibility_status': {KAKAO: 'eligible'}})
        row = evaluate(c, {'mode': 'facts', 'candidates': [], 'facts': [rates(KBANK, 'kbank:12')]})
        self.assertEqual(checks(row)['top_k_coverage'], 'fail')
        self.assertEqual(row['status'], 'failed')

    def test_eligibility_check_target_found_through_facts_counts_as_reached(self):
        c = case({'relevant_ids': [], 'optimal_ids': [], 'eligibility_status': {KAKAO: 'ineligible'}, 'excluded_ids': [KAKAO]})
        row = evaluate(c, {'mode': 'facts', 'candidates': [], 'facts': [fact(KAKAO, 'eligible_member', '만19세~만34세')]})
        self.assertEqual(checks(row)['asked_target_retrieved'], 'pass')
        self.assertEqual(row['case_metrics']['no_match_accuracy'], 1.0)

    def test_candidate_answers_are_still_graded_on_candidates(self):
        c = case({'relevant_ids': [KAKAO], 'optimal_ids': [KAKAO], 'eligibility_status': {KAKAO: 'eligible'}})
        cand = {'product_id': KBANK, 'rank': 1, 'eligibility': {'status': 'eligible'}, 'evidence_refs': ['x']}
        row = evaluate(c, {'mode': 'recommendations', 'candidates': [cand],
                           'facts': [rates(KAKAO, 'kakao:12')]}, retrieved=[KAKAO, KBANK])
        got = checks(row)
        self.assertEqual(got['top_k_coverage'], 'fail')
        self.assertEqual(got['optimal_hit@1'], 'fail')


if __name__ == '__main__':
    unittest.main()
