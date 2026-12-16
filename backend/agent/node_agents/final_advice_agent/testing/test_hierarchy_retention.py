"""Main-branch Final Advice integration regressions: no network or model API."""
from __future__ import annotations

from copy import deepcopy
from unittest import TestCase

from ..agent import prepare_advice, run_final_advice, run_safe_fallback
from ..scenario_synthesis import synthesizer
from ..tools.response_builder import build_advice
from .fixtures import ReplayModel, case


def draft(ref):
    return {'summary': '확인된 결과를 안내합니다.', 'warnings': [],
            'sections': [{'title': '검토 결과', 'body': '[[' + ref + ']]', 'refs': [ref]}]}


def all_payloads(advice, field):
    return [p for section in advice['sections'] for p in section.get(field, [])]


class HierarchyRetentionTests(TestCase):
    def test_single_fund_omitted_evidence_is_restored(self):
        state = case('fund')
        before = deepcopy(state)
        resolved, comparison, context = prepare_advice(state)
        hierarchy = context['advice_hierarchy']
        self.assertEqual(hierarchy['synthesis']['mode'], 'single')
        self.assertEqual(len(hierarchy['branches']), 1)
        self.assertEqual(hierarchy['branches'][0]['stage_id'], 'advice_single')
        model = ReplayModel(draft('M0001'))
        result = run_final_advice(state, model=model)
        self.assertEqual(result['status'], 'draft_ready', result['diagnostics'])
        advice = result['final_advice']
        for key, item in resolved.items.items():
            field = {'M': 'metrics', 'S': 'series_refs'}[item['kind']]
            self.assertIn(item['payload'], all_payloads(advice, field), key)
            self.assertIn(item['payload']['evidence_ref'], all_payloads(advice, 'evidence_refs'))
        self.assertEqual(model.calls, 1)
        self.assertEqual(state, before)
        self.assertFalse(any('시나리오' in s['title'] for s in advice['sections']))
        self.assertIsNone(comparison)

    def test_native_branch_synthesis_and_comparison_evidence(self):
        state = case('scenario')
        state['consultation_id'] = 'retention_fixture'
        resolved, comparison, context = prepare_advice(state)
        self.assertIsNotNone(synthesizer.native_module())
        self.assertEqual(context['advice_hierarchy']['synthesis']['native_contract'], 'validated')
        self.assertEqual([b['scenario_id'] for b in context['advice_hierarchy']['branches']], ['keep', 'switch'])
        result = run_final_advice(state, model=ReplayModel(draft('M0001')))
        self.assertEqual(result['status'], 'draft_ready', result['diagnostics'])
        advice = result['final_advice']
        for item in resolved.items.values():
            field = {'M': 'metrics', 'S': 'series_refs', 'D': 'difference_refs'}[item['kind']]
            self.assertIn(item['payload'], all_payloads(advice, field))
        for section in advice['sections']:
            if section['title'].startswith('검증된 추가 근거'):
                scopes = {p['scenario_id'] for f in ('metrics', 'series_refs') for p in section.get(f, [])}
                self.assertLessEqual(len(scopes), 1)
        self.assertEqual(comparison['status'], 'comparable_metrics')
        self.assertEqual(result['diagnostics']['model_calls'], 1)
        rebuilt = build_advice(resolved, draft('M0001'), comparison)
        self.assertEqual({k: v for k, v in rebuilt.items() if k != 'advice_id'},
                         {k: v for k, v in advice.items() if k != 'advice_id'})

    def test_partial_does_not_restore_unaccepted_branch(self):
        state = case('scenario')
        state['consultation_id'] = 'retention_fixture'
        state['review_results'].pop('switch')
        result = run_final_advice(state, model=ReplayModel(draft('M0001')))
        self.assertEqual(result['status'], 'partial', result['diagnostics'])
        advice = result['final_advice']
        self.assertFalse(all_payloads(advice, 'difference_refs'))
        self.assertEqual({p['scenario_id'] for p in all_payloads(advice, 'metrics')}, {'keep'})
        self.assertEqual({p['scenario_id'] for p in all_payloads(advice, 'series_refs')}, {'keep'})
        self.assertEqual(result['diagnostics']['comparison_status'], 'not_comparable')

    def test_fallback_preserves_fund_evidence(self):
        state = case('fund')
        resolved, _, _ = prepare_advice(state)
        result = run_safe_fallback(state)
        self.assertEqual(result['status'], 'partial', result['diagnostics'])
        advice = result['final_advice']
        self.assertEqual(result['diagnostics']['model_calls'], 0)
        for item in resolved.items.values():
            field = {'M': 'metrics', 'S': 'series_refs'}[item['kind']]
            self.assertIn(item['payload'], all_payloads(advice, field))

    def test_scenario_without_tasks_is_rejected_before_model(self):
        state = case('scenario')
        state['consultation_id'] = 'retention_fixture'
        state['execution_plan']['tasks'].pop()
        model = ReplayModel()
        result = run_final_advice(state, model=model)
        self.assertEqual(result['diagnostics']['code'], 'INVALID_ADVICE_SCENARIO_LAYOUT')
        self.assertEqual(model.calls, 0)

    def test_complementary_tasks_remain_one_stage(self):
        state = case('mixed')
        _, _, context = prepare_advice(state)
        hierarchy = context['advice_hierarchy']
        self.assertEqual(hierarchy['synthesis']['mode'], 'single')
        self.assertEqual(len(hierarchy['branches']), 1)
        self.assertEqual(hierarchy['branches'][0]['scenario_id'], None)

    def test_explicit_child_templates_across_scenarios(self):
        state = case('scenario')
        state['consultation_id'] = 'retention_fixture'
        state['workflow_report'] = {'advice_template_bindings': {
            'plan_revision': 1, 'turn_id': state['turn_id'],
            'consultation_id': state['consultation_id'], 'bindings': [
                {'scenario_id': 'keep', 'template_id': 'simple_calculation',
                 'template_instance_id': 'child_keep', 'task_ids': ['keep']},
                {'scenario_id': 'switch', 'template_id': 'financial_goal',
                 'template_instance_id': 'child_switch', 'task_ids': ['switch']},
            ]}}
        resolved, _, context = prepare_advice(state)
        branches = context['advice_hierarchy']['branches']
        self.assertEqual([b['evaluations'][0]['template_instance_id'] for b in branches],
                         ['child_keep', 'child_switch'])
        for branch in branches:
            group = branch['evaluations'][0]
            self.assertEqual(group['binding'], 'explicit')
            self.assertTrue(group['refs'])
            self.assertTrue(all(resolved.items[k]['payload']['scenario_id'] == branch['scenario_id']
                                for k in group['refs']))
        result = run_final_advice(state, model=ReplayModel(draft('M0001')))
        self.assertEqual(result['status'], 'draft_ready', result['diagnostics'])
        self.assertTrue(any(s['title'].startswith('검증된 추가 근거 · 기존 유지 · ')
                            for s in result['final_advice']['sections']))
        self.assertTrue(any(s['title'].startswith('검증된 추가 근거 · 신규 전환 · ')
                            for s in result['final_advice']['sections']))
