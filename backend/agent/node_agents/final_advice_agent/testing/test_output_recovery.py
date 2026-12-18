"""Output-layer regressions with verified fixture state; no live APIs or DB."""
from __future__ import annotations

from copy import deepcopy
from decimal import Decimal
from unittest import TestCase

from agent.nodes.output_guard import validate_advice

from ..agent import prepare_advice, run_final_advice
from ..contracts import AdviceContractError
from ..llm.prompts import DRAFT_SCHEMA
from ..tools.comparison import _metric_compatibility_reason
from ..tools.metric_display import explicit_feasibility_reason, normalize_metric_labels
from ..tools.response_builder import build_advice, _resolve_token
from .fixtures import ReplayModel, case, fund


def draft(summary='확인된 계산 결과입니다.', *, refs=None, body='[[M0001]]',
          body_refs=('M0001',), extra_sections=()):
    result = {'summary': summary,
              'sections': [{'title': '계산 결과', 'body': body, 'refs': list(body_refs)}, *extra_sections],
              'warnings': []}
    if refs is not None:
        result['summary_refs'] = list(refs)
    return result


def payloads(advice, field):
    return [p for section in advice['sections'] for p in section.get(field, [])]


class OutputRecoveryTests(TestCase):
    def run_draft(self, state, value):
        before = deepcopy(state)
        model = ReplayModel(value)
        drafts = []
        result = run_final_advice(state, model=model, draft_sink=drafts.append)
        self.assertEqual(model.calls, 1)
        self.assertEqual(result['diagnostics']['model_calls'], 1)
        self.assertEqual(state, before)
        return result, drafts

    def assert_guard(self, state, result, drafts):
        self.assertEqual(len(drafts), 1)
        guarded, issues = validate_advice({**state, 'final_advice': result['final_advice']}, drafts[0])
        self.assertEqual(issues, [])
        self.assertEqual(guarded['validation'], 'passed')

    def test_schema_summary_tokens_and_summary_only_reference(self):
        self.assertIn('summary_refs', DRAFT_SCHEMA['required'])
        state = case('fund')
        resolved, _, _ = prepare_advice(state)
        value = draft('계산 결과: [[M0002]].', refs=['M0002'])
        result, drafts = self.run_draft(state, value)
        self.assertEqual(result['status'], 'draft_ready', result['diagnostics'])
        advice = result['final_advice']
        self.assertIn('예상 총자산', advice['summary'])
        self.assertIn(resolved.items['M0002']['payload'], payloads(advice, 'metrics'))
        self.assertNotIn('summary_refs', advice)
        self.assertNotIn('draft_recovery', result['diagnostics'])
        self.assert_guard(state, result, drafts)

    def test_raw_summary_number_recovers_without_replacing_body(self):
        state = case('fund')
        original = draft('검증되지 않은 987654321원입니다.', refs=[], body='계산 조건을 유지합니다. [[M0001]]')
        result, drafts = self.run_draft(state, original)
        self.assertEqual(result['status'], 'draft_ready', result['diagnostics'])
        advice = result['final_advice']
        self.assertNotIn('987654321', str(advice))
        self.assertIn('계산 조건을 유지합니다.', advice['sections'][0]['body'])
        self.assertEqual(drafts[0]['sections'], original['sections'])
        self.assertEqual(result['diagnostics']['draft_recovery'][0]['field'], 'summary')
        self.assert_guard(state, result, drafts)

    def test_legacy_verified_summary_token_kept(self):
        state = case('fund')
        original = draft('계산 결과: [[M0001]].')
        result, drafts = self.run_draft(state, original)
        self.assertEqual(result['status'], 'draft_ready', result['diagnostics'])
        self.assertEqual(drafts[0]['summary'], original['summary'])
        self.assertEqual(drafts[0]['summary_refs'], ['M0001'])
        self.assert_guard(state, result, drafts)

    def test_unknown_summary_token_discarded_not_resolved(self):
        state = case('fund')
        result, drafts = self.run_draft(state, draft('[[M9999]]입니다.', refs=['M9999']))
        self.assertEqual(result['status'], 'draft_ready', result['diagnostics'])
        self.assertNotIn('M9999', str(result['final_advice']))
        self.assertNotIn('M9999', str(drafts[0]))
        self.assert_guard(state, result, drafts)

    def test_summary_url_and_profile_write_remain_rejected(self):
        for value in ('https://invalid.example', '프로필에 저장했습니다. [[M9999]]'):
            with self.subTest(value=value):
                result, drafts = self.run_draft(case('fund'), draft(value, refs=['M9999']))
                self.assertEqual(result['status'], 'failed')
                self.assertIsNone(result['final_advice'])
                self.assertFalse(drafts)

    def test_partial_body_number_recovery_preserves_safe_sibling(self):
        state = case('fund')
        sibling = {'title': '조건', 'body': '가정한 조건의 결과입니다. [[M0002]]', 'refs': ['M0002']}
        original = draft(body='987654321원입니다.', extra_sections=[sibling])
        result, drafts = self.run_draft(state, original)
        self.assertEqual(result['status'], 'draft_ready', result['diagnostics'])
        self.assertEqual(drafts[0]['sections'][1], sibling)
        self.assertNotIn('987654321', str(result['final_advice']))
        self.assert_guard(state, result, drafts)

    def test_unknown_body_refs_and_single_raw_body_rejected(self):
        for value in (draft(body='[[M9999]]', body_refs=['M9999']),
                      draft(body='987654321원입니다.'),
                      draft(body='https://invalid.example')):
            with self.subTest(value=value):
                result, drafts = self.run_draft(case('fund'), value)
                self.assertEqual(result['status'], 'failed', result['diagnostics'])
                self.assertIsNone(result['final_advice'])
                self.assertFalse(drafts)

    def test_semantic_label_conflict_recovered_from_same_scope(self):
        state = case('fund')
        result, drafts = self.run_draft(state, draft(body='총자산은 [[M0001]]입니다.'))
        self.assertEqual(result['status'], 'draft_ready', result['diagnostics'])
        self.assertIn('예상 순자산', result['final_advice']['sections'][0]['body'])
        self.assertNotIn('총자산은', result['final_advice']['sections'][0]['body'])
        self.assertEqual(result['diagnostics']['draft_recovery'][0]['code'], 'METRIC_LABEL_CONFLICT')
        self.assert_guard(state, result, drafts)

    def test_same_metric_label_not_duplicated(self):
        state = case('fund')
        resolved, comparison, _ = prepare_advice(state)
        result = build_advice(resolved, draft(body='예상 순자산은 [[M0001]]입니다.'), comparison)
        self.assertEqual(result['sections'][0]['body'].count('예상 순자산'), 1)

    def test_wrong_tax_basis_is_not_accepted_as_a_label(self):
        item = {'kind': 'M', 'payload': {'name': 'net_interest_krw'}}
        with self.assertRaises(AdviceContractError):
            normalize_metric_labels('세전 이자는 [[M0001]]입니다.', {'M0001': item}, field='summary')

    def test_feasible_false_does_not_invent_cashflow_cause(self):
        state = case('fund')
        task = state['execution_plan']['tasks'][0]
        state['agent_results']['fund'] = fund(task, feasible=False)
        resolved, _, _ = prepare_advice(state)
        rendered = _resolve_token(resolved.items['M0001'])
        self.assertIn('실행 불가', rendered)
        self.assertNotIn('자금 부족', rendered)
        self.assertNotIn('현금흐름 부족', rendered)
        self.assertEqual(explicit_feasibility_reason({'feasible': False}, 'project_future_assets', Decimal), None)
        data = {'feasible': False, 'first_cash_deficit': {'cash_deficit_krw': 100}}
        self.assertEqual(explicit_feasibility_reason(data, 'project_future_assets', Decimal), '중간 자금 부족이 계산됨')

    def test_policy_estimate_not_promoted_to_public_payment(self):
        resolved, _, _ = prepare_advice(case('mixed'))
        item = next(item for item in resolved.items.values()
                    if item['kind'] == 'M' and item['payload']['name'] == 'support_amount_krw')
        rendered = _resolve_token(item)
        self.assertIn('자료상 지원액', rendered)
        self.assertIn('실제 지급 미확정', rendered)
        self.assertNotIn('공시', rendered)
        with self.assertRaises(AdviceContractError):
            normalize_metric_labels('공시 지원액은 [[M0001]]입니다.', {'M0001': item}, field='body')

    def test_scenario_mismatch_keeps_metrics_no_new_difference(self):
        state = case('scenario')
        state['consultation_id'] = 'output_recovery_fixture'
        task = state['execution_plan']['tasks'][1]
        state['agent_results']['switch'] = fund(task, amount=13_500_000, start=9_000_000)
        resolved, comparison, _ = prepare_advice(state)
        self.assertEqual(comparison['status'], 'not_comparable')
        self.assertEqual(comparison['rows'], [])
        self.assertTrue(any('시작 총자산' in w for w in comparison['warnings']))
        keys = [k for k, item in resolved.items.items() if item['kind'] == 'M'
                and item['payload']['name'] == 'projected_net_worth_krw']
        self.assertEqual(_metric_compatibility_reason(keys, resolved), 'COMMON_INPUT_MISMATCH:total_assets_krw')
        result, drafts = self.run_draft(state, draft(body='[[M0001]]'))
        self.assertEqual(result['status'], 'partial', result['diagnostics'])
        self.assertFalse(payloads(result['final_advice'], 'difference_refs'))
        self.assertEqual({p['scenario_id'] for p in payloads(result['final_advice'], 'metrics')}, {'keep', 'switch'})
        self.assert_guard(state, result, drafts)

    def test_signed_difference_and_direction_use_existing_refs(self):
        state = case('scenario')
        state['consultation_id'] = 'output_recovery_fixture'
        resolved, comparison, _ = prepare_advice(state)
        self.assertEqual(comparison['status'], 'comparable_metrics')
        difference = next(item for item in resolved.items.values() if item['kind'] == 'D')
        rendered = _resolve_token(difference)
        self.assertIn('신규 전환 − 기존 유지', rendered)
        self.assertIn('+500,000원', rendered)
        result, drafts = self.run_draft(state, draft())
        self.assertEqual(result['status'], 'draft_ready', result['diagnostics'])
        self.assert_guard(state, result, drafts)

    def test_single_scope_retains_all_refs_with_no_extra_generic_section(self):
        state = case('fund')
        resolved, _, _ = prepare_advice(state)
        result, drafts = self.run_draft(state, draft())
        self.assertEqual(result['status'], 'draft_ready', result['diagnostics'])
        advice = result['final_advice']
        for item in resolved.items.values():
            field = {'M': 'metrics', 'S': 'series_refs'}[item['kind']]
            self.assertIn(item['payload'], payloads(advice, field))
        self.assertFalse(any(section['title'].startswith('검증된 추가 근거') for section in advice['sections']))
        self.assert_guard(state, result, drafts)

    def test_legacy_candidate_caveat_once_per_candidate_in_body(self):
        state = case('candidate')
        value = draft('[[C0001]] 검토 결과입니다.', refs=['C0001'],
                      body='[[C0001]] / [[C0001]] / [[C0002]]', body_refs=('C0001', 'C0002'),
                      extra_sections=[{'title': '추가 안내', 'body': '[[C0001]] 조건을 확인하세요.',
                                       'refs': ['C0001']}])
        result, drafts = self.run_draft(state, value)
        self.assertEqual(result['status'], 'draft_ready', result['diagnostics'])
        advice = result['final_advice']
        caveat = '가입·신청 자격 추가 확인 필요'
        self.assertNotIn(caveat, advice['summary'])
        self.assertEqual(advice['sections'][0]['body'].count(caveat), 2)
        self.assertNotIn('판매·모집 상태 확인 필요', advice['sections'][0]['body'])
        self.assertNotIn(caveat, advice['sections'][1]['body'])
        self.assert_guard(state, result, drafts)

    def test_summary_option_reference_does_not_expand_selected_option_section(self):
        from types import SimpleNamespace
        from ..tools.response_builder import _retain_summary_refs, _section_refs

        def item(option):
            return {'kind': 'F', 'payload': {'source_task_id': 'product', 'source_run_id': 'run',
                    'rate_option_id': option, 'rate_evidence_refs': {'base_rate': 'rate:' + option},
                    'evidence_ref': 'disclosure'}, 'internal': {'rate_option': {}}}

        resolved = SimpleNamespace(items={'F0001': item('selected'), 'F0002': item('summary')})
        section_keys = [['F0001']]
        sections = [{'title': '선택한 금리', 'body': '요청한 금리입니다.',
                     **_section_refs(resolved, section_keys[0])}]
        before = deepcopy(sections[0])
        _retain_summary_refs(resolved, sections, section_keys, ['F0002'])
        self.assertEqual(sections[0], before)
        self.assertEqual(section_keys, [['F0001'], ['F0002']])
        self.assertIn('rate:summary', sections[1]['evidence_refs'])
        self.assertNotIn('rate:summary', sections[0]['evidence_refs'])
