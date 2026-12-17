"""Offline tests for the real recipe compiler and deterministic assembly.

No model, Profile implementation, provider credentials or agent output mocks.
"""
import unittest
from copy import deepcopy

from agent.supervisor.engine.semantic_contracts import Route, Selection, Turn
from agent.supervisor.planning.adaptive import adapt_draft, available, namespace_tasks
from agent.supervisor.planning.scenarios.composition import CORE, validate_registry
from agent.supervisor.planning.scenarios.registry import strategy_ids
from agent.supervisor.planning.semantic.catalog import from_native
from agent.supervisor.planning.semantic.composer import compose
from agent.supervisor.planning.tasks.commands import validate
from agent.supervisor.planning.tasks.compiler import RECIPES, compile_template
from agent.supervisor.planning.tasks.registry import REGISTRY


def facts(**values):
    return {k: {'value': v} for k, v in values.items()}


def plan(template, values=None, **kwargs):
    values = values or {}
    return adapt_draft(template, compile_template(template, '검증된 상담 요청', values), values, **kwargs)


class LockedAdaptiveTests(unittest.TestCase):
    def test_catalog_identity(self):
        validate_registry()
        self.assertEqual(set(REGISTRY), set(RECIPES))
        self.assertEqual(set(REGISTRY), set(from_native()))
        self.assertEqual(len(REGISTRY), 54)
        self.assertEqual(len(strategy_ids()), 15)

    def test_zero_false_are_values(self):
        values = facts(a=0, b=False, c=None)
        self.assertTrue(available(values, 'a'))
        self.assertTrue(available(values, 'b'))
        self.assertFalse(available(values, 'c'))
        self.assertFalse(available(values, 'd'))

    def test_saving_basic(self):
        p = plan('saving_recommendation', facts(monthly_contribution_krw=500000, term_months=24))
        self.assertEqual([t['task_id'] for t in p.tasks], ['product_search', 'principal_check', 'candidate_calculation'])
        self.assertEqual(p.waves, (('product_search', 'principal_check'), ('candidate_calculation',)))
        self.assertEqual(p.active_enhancements, ())

    def test_saving_optional_personalization(self):
        basic = facts(monthly_contribution_krw=500000, term_months=24)
        enriched = {**basic, **facts(**{'basic_profile.owns_home': False})}
        a, b = plan('saving_recommendation', basic), plan('saving_recommendation', enriched)
        self.assertEqual(a.waves, b.waves)
        self.assertNotEqual(a.tasks[0]['objective'], b.tasks[0]['objective'])
        self.assertTrue(b.active_enhancements)
        self.assertIn('500000', b.tasks[0]['objective'])
        self.assertEqual(a.tasks[0]['search_spec'], b.tasks[0]['search_spec'])

    def test_no_automatic_extra_agent_with_irrelevant_optional(self):
        values = facts(monthly_contribution_krw=500000, term_months=24, unrelated=100)
        self.assertEqual(plan('saving_recommendation', values).active_enhancements, ())

    def test_loan_basic_and_enhanced_work(self):
        basic = plan('loan_eligibility')
        enhanced = plan('loan_eligibility', facts(loan_amount_krw=8000000))
        self.assertEqual([t['agent'] for t in basic.tasks], ['product'])
        self.assertEqual([t['agent'] for t in enhanced.tasks], ['product', 'fund'])
        self.assertIn('loan_need:loan_amount_krw', enhanced.active_enhancements)
        self.assertIn('8000000', enhanced.tasks[1]['objective'])
        self.assertIn('미확인', basic.tasks[0]['objective'])

    def test_policy_optional_no_unrequested_fund(self):
        p = plan('policy_eligibility', facts(**{'basic_profile.owns_home': False}))
        self.assertEqual([t['agent'] for t in p.tasks], ['policy'])
        self.assertTrue(p.active_enhancements)

    def test_goal_optional_budget(self):
        values = facts(target_amount_krw=40000000, initial_savings_krw=5000000, horizon_months=36)
        a = plan('financial_goal', values)
        b = plan('financial_goal', {**values, **facts(monthly_budget_krw=0)})
        self.assertIn('미확인', a.tasks[0]['objective'])
        self.assertIn('0원', b.tasks[0]['objective'])
        self.assertEqual(a.waves, b.waves)

    def test_refinance_optional_terms_branch(self):
        base = facts(loan_balance_krw=12000000, horizon_months=12)
        a, b = plan('loan_refinance', base), plan('loan_refinance', {**base, **facts(contract_name='대출 A')})
        self.assertEqual(a.scenario_state, b.scenario_state)
        self.assertEqual([t['task_id'] for t in a.tasks], ['baseline_fund', 'alternative_search', 'alternative_fund'])
        tasks = {t['task_id']: t for t in b.tasks}
        self.assertEqual(tasks['alternative_terms']['scenario_id'], 'alternative')
        self.assertEqual(tasks['alternative_terms']['search_spec']['mode'], 'facts')
        self.assertIn('early_repayment_terms', tasks['alternative_terms']['search_spec']['fact_fields'])
        self.assertNotIn('alternative_terms', tasks['alternative_fund']['depends_on'])
        self.assertIn('alternative_search', tasks['alternative_fund']['depends_on'])
        self.assertIn('12000000', tasks['baseline_fund']['objective'])
        self.assertTrue(b.active_enhancements)

    def test_all_native_scenarios_and_optional_lookup(self):
        from agent.supervisor.planning.scoped_execution import STRATEGIES
        for tid in set(CORE) - STRATEGIES:
            for values in ({}, facts(contract_name='상품 A', horizon_months=12)):
                with self.subTest(template=tid, optional=bool(values)):
                    p = plan(tid, values)
                    tasks = {t['task_id']: t for t in p.tasks}
                    for branch in CORE[tid]:
                        for step in branch.steps:
                            active = not step.condition or bool(values.get('contract_name'))
                            self.assertEqual(step.task_id in tasks, active)
                            if active:
                                self.assertEqual(tasks[step.task_id]['scenario_id'], branch.branch_id)
                                self.assertEqual(tasks[step.task_id]['depends_on'], [x for x in step.depends_on if x in tasks])
                    validate(list(p.tasks), p.scenario_state['scenarios'])

    def test_unsupported_amount_binding_never_promoted(self):
        for tid in ('goal_debt_allocation', 'goal_funding_comparison'):
            with self.subTest(template=tid), self.assertRaisesRegex(ValueError, 'NOT_AUTHORIZED'):
                plan(tid)

    def test_explicit_exclusion_removes_dependency_closure(self):
        a = plan('saving_recommendation', facts(monthly_contribution_krw=500000, term_months=24), excluded={'product'})
        self.assertEqual([t['task_id'] for t in a.tasks], ['principal_check'])
        self.assertEqual(dict(a.omitted_tasks), {'product_search': 'explicit_agent_exclusion', 'candidate_calculation': 'excluded_dependency'})

    def test_mandatory_scenario_not_silently_pruned(self):
        with self.assertRaisesRegex(ValueError, 'REQUIRED_SCENARIO_WORK_EXCLUDED'):
            plan('loan_refinance', facts(horizon_months=12), excluded={'product'})

    def test_namespace_remaps_fanout(self):
        p = plan('saving_recommendation')
        a = namespace_tasks(p.tasks, 'saving__')
        b = namespace_tasks(p.tasks, 'second__')
        self.assertEqual(a[-1]['depends_on'], ['saving__product_search'])
        self.assertEqual(a[-1]['candidate_source_task_id'], 'saving__product_search')
        validate(a + b, [])
        self.assertEqual(p.tasks[-1]['candidate_source_task_id'], 'product_search')

    def test_scope_composition(self):
        catalog = from_native()
        q = '적금 추천과 청년 정책 추천'
        route = Route('template', (Selection('saving_recommendation', '적금 추천', '저축'),
                                   Selection('policy_eligibility', '청년 정책 추천', '정책')))
        req = compose(Turn('consultation', 'turn', q), route, catalog)
        self.assertEqual(req['template_ids'], ['saving_recommendation', 'policy_eligibility'])
        self.assertEqual({r['field'] for r in req['required_information']}, {'monthly_contribution_krw', 'term_months'})
        birth = next(r for r in req['optional_information'] if r['field'] == 'basic_profile.birth_date')
        self.assertEqual(set(birth['consumers']), {'template:saving_recommendation', 'template:policy_eligibility'})
        self.assertEqual(birth['scope'], 'authenticated_profile')
        self.assertFalse(req['allow_persistent_update'])

    def test_deterministic_nonmutating(self):
        values = facts(monthly_contribution_krw=500000, term_months=24)
        draft = compile_template('saving_recommendation', '저축', values)
        original = deepcopy(draft)
        a = adapt_draft('saving_recommendation', draft, values, quote='적금만', constraints=('대출 제외',))
        b = adapt_draft('saving_recommendation', draft, values, quote='적금만', constraints=('대출 제외',))
        self.assertEqual(a, b)
        self.assertEqual(draft, original)
        self.assertIn('대출 제외', a.tasks[0]['objective'])


if __name__ == '__main__':
    unittest.main()
