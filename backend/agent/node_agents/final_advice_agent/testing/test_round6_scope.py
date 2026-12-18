"""Round 6: native two-layer scope, compact context and guarded recovery."""
from __future__ import annotations

from copy import deepcopy
from unittest import TestCase

from ..agent import prepare_advice, run_final_advice
from ..contracts import AdviceContractError
from ..tools.input_conditions import (calculation_families, input_catalog, shared_input_groups,
                                      input_refs_in_literal, validate_input_usage)
from ..tools.semantic_delivery import DeliveryLedger, ProseUnit
from ..tools.semantic_contract import context_view
from ..tools.reference_forms import TOKEN
from ..orchestration.preparation import compact_hierarchy_context
from .fixtures import ReplayModel, case, state, task
from .test_semantic_contract import calculation
from . import test_semantic_contract as prior_tests
from .test_input_and_meaning import make_draft, set_question


def nested_state(*, duplicate=False):
    """Two strategies, two explicitly bound calculation children each."""
    scenarios = {'baseline_ref': 'fixture', 'scenarios': [
        {'id': 'a', 'label': '기존안', 'assumptions': {'horizon_months': 12}},
        {'id': 'b', 'label': '변경안', 'assumptions': {'horizon_months': 12}}]}
    tasks, outputs, bindings = [], [], []
    for sid in ('a', 'b'):
        recipes = [('savings', 'savings_principal', 'calculate_savings_principal',
                    {'term_months': 12, 'monthly_contribution_krw': 100_000 if sid == 'a' else 200_000},
                    [('principal_krw', 1_200_000 if sid == 'a' else 2_400_000, 'KRW')]),
                   ('goal', 'financial_goal', 'calculate_goal_amount',
                    {'months': 12, 'initial_goal_assets_krw': 1_000_000, 'target_amount_krw': 5_000_000,
                     'monthly_contribution_krw': 200_000},
                    [('projected_goal_amount_krw', 3_400_000, 'KRW'), ('funding_gap_krw', 1_600_000, 'KRW')])]
        if duplicate and sid == 'b':
            name, template, tool, inputs, metrics = recipes[0]
            recipes.append((name + '_extra', template, tool, inputs, metrics))
        for name, template, tool, inputs, metrics in recipes:
            t = task(sid + '_' + name, 'fund', sid)
            tasks.append(t)
            outputs.append(calculation(t, tool, inputs, metrics))
            bindings.append({'scenario_id': sid, 'template_id': template,
                             'template_instance_id': 'child_' + t['task_id'], 'task_ids': [t['task_id']]})
    s = state('저축 계획과 목표 달성을 비교해 주세요.', tasks, outputs, mode='strategy_compare', scenarios=scenarios)
    s['consultation_id'] = 'round6_fixture'
    s['workflow_report'] = {'advice_template_bindings': {'plan_revision': 1, 'turn_id': s['turn_id'],
                             'consultation_id': s['consultation_id'], 'bindings': bindings}}
    return s


def result_keys(r, tool=None):
    return [k for k, i in r.items.items() if i['kind'] == 'M'
            and (tool is None or i['internal'].get('tool') == tool)]


class Round6ScopeTests(TestCase):
    def test_two_level_scope_and_common_families(self):
        r, _, ctx = prepare_advice(nested_state())
        families = calculation_families(r)
        self.assertEqual(len(families), 2)
        for family in families:
            self.assertEqual({scope[3] for scope in family}, {'a', 'b'})
        branches = ctx['advice_hierarchy']['branches']
        self.assertEqual([len(b['evaluations']) for b in branches], [2, 2])
        for branch in branches:
            for child in branch['evaluations']:
                self.assertTrue(all(r.items[k]['payload']['source_task_id'] in child['task_ids'] for k in child['refs']))
        common = [b for b in r.semantic_contract.blocks if b.tool == 'shared_conditions']
        self.assertEqual({b.template_id for b in common}, {'savings_principal', 'financial_goal'})
        self.assertTrue(all(len({scope[3] for scope, _ in c.input_proofs}) == 2
                            for b in common for c in b.clauses if c.input_proofs))

    def test_ambiguous_repeated_child_not_merged(self):
        r, _, _ = prepare_advice(nested_state(duplicate=True))
        self.assertTrue(all(all('savings' not in scope[0] for scope in family)
                            for family in calculation_families(r)))

    def test_partial_branch_no_common_input_claim(self):
        s = nested_state()
        s['review_results'].pop('b_goal')
        r, cmp, _ = prepare_advice(s)
        self.assertFalse(calculation_families(r))
        self.assertFalse(shared_input_groups(r))
        self.assertEqual(cmp['status'], 'not_comparable')

    def test_compact_input_projection_retains_all_original_ids(self):
        r, _, ctx = prepare_advice(nested_state())
        seen = set()
        for row in ctx['input_conditions']:
            seen.add(row['ref'])
            seen.update(member[0] for member in row.get('members', []))
        self.assertEqual(seen, set(input_catalog(r)))
        self.assertLess(len(ctx['input_conditions']), len(input_catalog(r)))
        self.assertEqual({x['ref'] for x in ctx['references']}, set(r.items))
        for group in shared_input_groups(r):
            conditions = [input_catalog(r)[k]['context'] for k in group]
            self.assertEqual(len({(c['field'], c['source_path'], c['literal']) for c in conditions}), 1)

    def test_guidance_catalog_does_not_mutate_hierarchy(self):
        r, _, ctx = prepare_advice(nested_state())
        before = deepcopy(r.advice_hierarchy)
        projected = compact_hierarchy_context(r.advice_hierarchy)
        self.assertEqual(before, r.advice_hierarchy)
        self.assertEqual(projected, ctx['advice_hierarchy'])
        for branch in projected['branches']:
            for child in branch['evaluations']:
                self.assertIn(child['guidance_id'], projected['guidance_catalog'])
        c = context_view(r.semantic_contract)
        self.assertTrue(c['meaning_catalog'])
        for block in c['blocks']:
            for meaning in block['required_meaning']:
                self.assertIn(meaning['meaning_id'], c['meaning_catalog'])

    def test_shared_condition_binds_only_same_family(self):
        r, _, _ = prepare_advice(nested_state())
        keys = result_keys(r, 'calculate_goal_amount')
        raw = '공통 계산 기간은 1년입니다.'
        converted, refs = input_refs_in_literal(r, raw, keys)
        self.assertTrue(refs)
        self.assertFalse('1년' in converted)
        self.assertTrue(input_catalog(r)[refs[0]]['context']['common_refs'])
        validate_input_usage(r, converted, field='sections[0].body')
        # Mixing two unrelated calculation families stays ambiguous.
        mixed, _ = input_refs_in_literal(r, raw, result_keys(r))
        self.assertEqual(mixed, raw)
        wrong, _ = input_refs_in_literal(r, '공통 계산 기간은 2년입니다.', keys)
        self.assertIn('2년', wrong)

    def test_shared_money_requires_input_role_and_equal_scope(self):
        r, _, _ = prepare_advice(nested_state())
        keys = result_keys(r, 'calculate_goal_amount')
        converted, refs = input_refs_in_literal(r, '공통 월 납입액은 20만원입니다.', keys)
        self.assertTrue(refs)
        self.assertIn('[[I', converted)
        wrong, refs = input_refs_in_literal(r, '공통 월 납입액은 20만원입니다.', result_keys(r, 'calculate_savings_principal'))
        self.assertFalse(refs)
        self.assertIn('20만원', wrong)
        raw = '예상 월 납입액은 20만원입니다.'
        self.assertEqual(input_refs_in_literal(r, raw, keys)[0], raw)

    def test_title_period_recovery_keeps_verified_body(self):
        s = set_question(case('fund'), '앞으로의 자산 변화가 궁금해.')
        draft = make_draft('[[M0001]]입니다.', ['M0001'])
        draft['sections'][0]['title'] = '1년 뒤 예상 결과'
        advice, canonical, _ = prior_tests.SemanticContractTests().run_guarded(s, draft)
        self.assertIn('[[I', canonical['sections'][0]['title'])
        self.assertIn('예상 순자산', advice['sections'][0]['body'])
        self.assertIn('개월', advice['sections'][0]['title'])

    def test_title_without_bound_period_neutralizes_only_title(self):
        s = case('candidate')
        draft = make_draft('[[C0001]]의 조건입니다.', ['C0001'])
        draft['sections'][0]['title'] = '1년 뒤 상품'
        # The original candidate remains delivered; no invented horizon.
        model, saved = ReplayModel(draft), []
        out = run_final_advice(s, model=model, draft_sink=saved.append)
        self.assertIn(out['status'], ('draft_ready', 'partial'), out['diagnostics'])
        self.assertEqual(saved[0]['sections'][0]['title'], '확인된 결과')
        self.assertEqual(saved[0]['sections'][0]['body'], draft['sections'][0]['body'])
        self.assertEqual(model.calls, 1)

    def test_shared_meaning_uses_one_scoped_representative(self):
        r, _, _ = prepare_advice(nested_state())
        block = next(b for b in r.semantic_contract.blocks if b.tool == 'shared_conditions' and b.template_id == 'savings_principal')
        clause = next(c for c in block.clauses if c.code == 'principal_only')
        key = next(k for k in clause.refs if k in r.items)
        unit = ProseUnit('모든 전략에서 공통으로 ' + clause.text + ' [[' + key + ']]', (key,))
        self.assertTrue(DeliveryLedger(r, [unit]).covered(block, clause))
        unrelated = result_keys(r, 'calculate_goal_amount')[0]
        wrong = ProseUnit('모든 전략에서 공통으로 ' + clause.text + ' [[' + unrelated + ']]', (unrelated,))
        self.assertFalse(DeliveryLedger(r, [wrong]).covered(block, clause))

    def test_false_user_source_repaired_without_changing_value(self):
        s = case('fund')
        r, _, _ = prepare_advice(s)
        k = next(k for k, i in input_catalog(r).items() if i['context']['source'] == 'calculation_input' and i['context']['role'] == 'period')
        draft = make_draft(f'말씀하신 전망 기간은 [[{k}:v]]입니다. [[M0001]]입니다.', [k, 'M0001'])
        advice, canonical, diag = prior_tests.SemanticContractTests().run_guarded(s, draft)
        self.assertNotIn('말씀하신 전망 기간', canonical['sections'][0]['body'])
        self.assertIn(k, TOKEN.findall(canonical['sections'][0]['body']))
        self.assertEqual(diag['draft_recovery'][0]['code'], 'INPUT_PROVENANCE_MISMATCH')
        self.assertIn('12개월', advice['sections'][0]['body'])

    def test_wrong_branch_condition_not_made_common(self):
        r, _, _ = prepare_advice(nested_state())
        k = next(k for k, i in input_catalog(r).items() if i['context']['field'] == 'monthly_contribution_krw'
                 and i['context']['source_task_id'] == 'a_savings')
        with self.assertRaises(AdviceContractError):
            validate_input_usage(r, f'공통 월 납입액은 [[{k}:v]]입니다.', field='summary')
