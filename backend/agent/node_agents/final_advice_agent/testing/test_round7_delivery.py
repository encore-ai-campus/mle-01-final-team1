"""Target ownership and question-first delivery regressions; no live API."""
from __future__ import annotations

from copy import deepcopy
from unittest import TestCase

from ..agent import prepare_advice
from ..contracts import AdviceContractError
from ..tools.authority_prose import validate_comparison_prose
from ..tools.goal_targets import bind_goal_literals, goal_label, validate_goal_usage
from ..tools.input_conditions import candidate_request_condition, input_catalog
from ..tools.reference_forms import TOKEN
from .fixtures import case, fund, state, task
from .test_input_and_meaning import make_draft, set_question
from .test_semantic_contract import calculation, direct, prose
from . import test_semantic_contract as prior_tests


def roadmap_state(*, ambiguous=False, same_value=False):
    t = task('fund', 'fund')
    inputs = {'monthly_budget_krw': 550000, 'available_assets_krw': 0,
              'goals': [{'goal_ref': 'opaque_a', 'target_amount_krw': 2400000, 'months': 12,
                         'allocated_initial_krw': 0, 'priority': 1},
                        {'goal_ref': 'opaque_b', 'target_amount_krw': 8400000, 'months': 24,
                         'allocated_initial_krw': 0, 'priority': 2}]}
    second = 200000 if same_value else 350000
    out = calculation(t, 'allocate_goal_budget', inputs,
                      [('unallocated_monthly_budget_krw', 550000 - 200000 - second, 'KRW/month')])
    out['data']['calculations'][0]['data']['roadmap'] = [
        {'goal_ref': 'opaque_a', 'monthly_allocation_krw': 200000, 'projected_goal_amount_krw': 2400000, 'funding_gap_krw': 0},
        {'goal_ref': 'opaque_b', 'monthly_allocation_krw': second, 'projected_goal_amount_krw': 8400000, 'funding_gap_krw': 0}]
    question = ('교육비 240만원은 1년 뒤, 장비 비용 840만원은 2년 뒤 필요합니다. 월 55만원을 나눠 모으려고 합니다.'
                if not ambiguous else '월 55만원을 두 목표에 나눠 모으려고 합니다.')
    return direct(state(question, [t], [out]), 'multi_goal_planning')


def allocations(resolved):
    return {i['payload']['goal_ref']: k for k, i in resolved.items.items()
            if i['kind'] == 'M' and i['payload'].get('name') == 'monthly_allocation_krw'}


class Round7DeliveryTests(TestCase):
    def test_native_goals_are_primary_and_model_labels_are_bound(self):
        s = roadmap_state()
        before = deepcopy(s)
        r, _, ctx = prepare_advice(s)
        a = allocations(r)
        self.assertEqual(set(a), {'opaque_a', 'opaque_b'})
        self.assertTrue(set(a.values()) <= set(ctx['semantic_contract']['primary_refs']))
        self.assertEqual(goal_label(r.items[a['opaque_a']]), '교육비')
        self.assertEqual(goal_label(r.items[a['opaque_b']]), '장비 비용')
        self.assertEqual(s, before)
        self.assertTrue(any(i['context'].get('field') == 'monthly_budget_krw'
                            and i['context']['value'] == 550000 for i in input_catalog(r).values()))

    def test_recovery_preserves_target_and_monthly_amount(self):
        r, _, _ = prepare_advice(roadmap_state())
        a = allocations(r)
        raw = '월 예산에서 교육비 20만원, 장비 비용 35만원으로 배정합니다.'
        converted, keys = bind_goal_literals(r, raw, list(a.values()))
        self.assertEqual(set(keys), set(a.values()))
        self.assertNotIn('20만원', converted)
        self.assertNotIn('35만원', converted)
        advice, saved, _ = prior_tests.SemanticContractTests().run_guarded(
            roadmap_state(), make_draft(raw, list(a.values())))
        self.assertIn('교육비', prose(advice))
        self.assertIn('장비 비용', prose(advice))
        self.assertIn('200,000원', prose(advice))
        self.assertIn('350,000원', prose(advice))
        self.assertEqual(set(TOKEN.findall(saved['sections'][0]['body'])), set(a.values()))

    def test_wrong_target_or_role_is_not_bound(self):
        r, _, _ = prepare_advice(roadmap_state())
        a = allocations(r)
        for raw in ('교육비 월 35만원을 배정합니다.', '장비 비용 목표 금액은 35만원입니다.',
                    '교육비 초기 자금은 20만원입니다.'):
            self.assertEqual(bind_goal_literals(r, raw, list(a.values())), (raw, []))
        with self.assertRaises(AdviceContractError) as exc:
            validate_goal_usage(r, '교육비 월 배정액은 [[' + a['opaque_b'] + ']]입니다.', field='body')
        self.assertEqual(str(exc.exception), 'GOAL_SCOPE_MISMATCH')

    def test_same_amount_does_not_merge_different_goals(self):
        r, _, _ = prepare_advice(roadmap_state(same_value=True))
        a = allocations(r)
        self.assertNotEqual(a['opaque_a'], a['opaque_b'])
        raw = '교육비에 월 20만원, 장비 비용에 월 20만원을 배정합니다.'
        _, keys = bind_goal_literals(r, raw, list(a.values()))
        self.assertEqual(keys, [a['opaque_a'], a['opaque_b']])

    def test_no_question_match_uses_ordinal_not_internal_id(self):
        r, _, _ = prepare_advice(roadmap_state(ambiguous=True))
        for key in allocations(r).values():
            label = goal_label(r.items[key])
            self.assertTrue(label.startswith('목표 '))
            self.assertNotIn('opaque', label)

    def test_missing_allocation_conclusion_is_restored(self):
        s = roadmap_state()
        r, _, _ = prepare_advice(s)
        leftover = next(k for k, i in r.items.items() if i['payload'].get('name') == 'unallocated_monthly_budget_krw')
        advice, _, _ = prior_tests.SemanticContractTests().run_guarded(s, make_draft('[[' + leftover + ']]입니다.', [leftover]))
        self.assertIn('교육비', advice['summary'])
        self.assertIn('장비 비용', advice['summary'])
        expected = [r.items[k]['payload'] for k in allocations(r).values()]
        actual = [p for sec in advice['sections'] for p in sec.get('metrics', [])]
        self.assertTrue(all(p in actual for p in expected))

    def test_infeasible_comparison_assertion_rejected_but_caveat_allowed(self):
        s = case('scenario')
        s['consultation_id'] = 'round7_fixture'
        t = s['execution_plan']['tasks'][1]
        s['agent_results']['switch'] = fund(t, amount=15000000, feasible=False)
        r, comparison, _ = prepare_advice(s)
        self.assertEqual(comparison['status'], 'not_comparable')
        k = next(k for k, i in r.items.items() if i['kind'] == 'M' and i['payload'].get('feasible') is False)
        with self.assertRaises(AdviceContractError) as exc:
            validate_comparison_prose(r, '[[' + k + ']]의 금액은 비교에 사용할 수 있습니다.', field='body')
        self.assertEqual(str(exc.exception), 'COMPARISON_PROSE_MISMATCH')
        validate_comparison_prose(r, '[[' + k + ']]의 금액은 개별 가정 결과이며 정량 비교는 불가능합니다.', field='body')

    def test_budget_for_search_is_question_condition_not_approval(self):
        s = direct(set_question(case('candidate'), '기존 적금은 유지하고 월 45만원으로 새 적금을 추천해 주세요.'), 'maintain_and_add')
        r, _, _ = prepare_advice(s)
        text, keys = candidate_request_condition(r, [])
        self.assertEqual(len(keys), 1)
        self.assertEqual(input_catalog(r)[keys[0]]['context']['source'], 'user_question')
        self.assertIn('저축 예산', text)
        self.assertEqual(candidate_request_condition(r, keys), ('', []))
        advice, _, _ = prior_tests.SemanticContractTests().run_guarded(s, make_draft('[[C0001]]입니다.', ['C0001']))
        self.assertIn('45만원', advice['summary'])
        self.assertNotIn('[[I', advice['summary'])
