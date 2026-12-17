"""Offline regression tests of scenario composition and native option guards."""
from copy import deepcopy
from types import SimpleNamespace
import unittest

from agent.supervisor.engine.semantic_contracts import ContractError, Route, Selection
from agent.supervisor.engine.execution.scenario_options import attach_options, resolve_options
from agent.supervisor.planning.scenarios.composition import CORE, OPTIONS, composition_view, validate_registry
from agent.supervisor.planning.scenarios.registry import strategy_ids
from agent.supervisor.planning.tasks.compiler import compile_template
from agent.supervisor.planning.tasks.registry import REGISTRY


BASE = {'contract_name': {'value': '가상 정기예금'},
        'horizon_months': {'value': 12}, 'contract_monthly_krw': {'value': 300000}}


def product_option(branch='switch', name='가상 신규 예금'):
    return Selection('product_lookup', name+'의 가입조건을 알려줘', '공개 조건 조회',
                     info={'targets': [{'domain': 'product', 'name': name, 'institution_name': ''}],
                           'product_types': [], 'institution_name': '', 'aspects': ['가입조건'], 'requested_limit': 0},
                     scenario_branch=branch)


def fact_option(branch='switch'):
    return Selection('product_facts_lookup', '상품 "가상 신규 예금"의 금리와 가입조건 알려줘',
                     '공개 금리 조회', scenario_branch=branch)


def route_for(*options):
    return Route('template', (Selection('deposit_switch', '기존 예금 유지와 해지 비교', '계약 비교'), *options))


def selection_for(*options):
    route = route_for(*options)
    return SimpleNamespace(route=route, scenario_template='deposit_switch',
                           scenario_options=resolve_options(route.selections))


def decision_for(tid='deposit_switch'):
    draft = compile_template(tid, '기존 계약 유지와 해지 비교', BASE)
    return {'kind': 'submit_plan', 'reason': '검증된 비교',
            'intent': {'purpose': '기존 계약 유지와 해지 비교', 'operation': 'compare', 'analysis_mode': 'strategy_compare',
                       'supplied_values': {}},
            'scenario_state': draft['scenario_state'], 'execution_plan': draft['execution_plan']}


class ScenarioCompositionTests(unittest.TestCase):
    def test_registry_preserves_54_intents_and_15_strategies(self):
        validate_registry()
        self.assertEqual(len(REGISTRY), 54)
        self.assertEqual(len(strategy_ids()), 15)
        from agent.supervisor.planning.scoped_execution import STRATEGIES
        self.assertEqual(len(CORE), 14)
        self.assertEqual(set(CORE), set(strategy_ids()) - {'fixed_rate_comparison'})
        self.assertEqual(len(STRATEGIES), 5)
        self.assertLessEqual(STRATEGIES, set(CORE))
        self.assertEqual(set(OPTIONS), set(CORE))

    def test_core_compiles_all_native_strategy_scopes(self):
        from agent.supervisor.planning.scoped_execution import STRATEGIES
        for tid in set(CORE) - STRATEGIES:
            for facts in ({}, BASE):
                with self.subTest(tid=tid, named=bool(facts)):
                    draft = compile_template(tid, '기존 계약 비교', facts)
                    tasks = {t['task_id']: t for t in draft['execution_plan']['tasks']}
                    self.assertEqual(draft['scenario_composition'], composition_view(tid))
                    for branch in CORE[tid]:
                        for step in branch.steps:
                            active = not step.condition or bool(facts.get('contract_name'))
                            self.assertEqual(step.task_id in tasks, active)
                            if active:
                                task = tasks[step.task_id]
                                self.assertEqual(task['scenario_id'], branch.branch_id)
                                self.assertEqual(task['depends_on'], [d for d in step.depends_on if d in tasks])
                    self.assertTrue(draft['advice_flow']['synthesis_stage'])

    def test_no_scenario_pass_and_special_routes_preserved(self):
        self.assertIsNone(compile_template('saving_recommendation', '적금 추천', {})['scenario_state'])
        self.assertIsNone(compile_template('policy_eligibility', '정책 추천', {})['scenario_state'])
        for tid in ('goal_debt_allocation', 'goal_funding_comparison'):
            draft = compile_template(tid, '목표 자금 비교', {})
            self.assertEqual(draft['scenario_execution_policy'], 'scoped_validated')
            self.assertEqual(draft['execution_blocker'], 'SCENARIO_AMOUNT_BINDING_NOT_VERIFIED')
        fixed = compile_template('fixed_rate_comparison', '금리 비교', {})
        self.assertEqual([t['agent'] for t in fixed['execution_plan']['tasks']], ['fund', 'fund'])

    def test_optional_scope_and_allowlist(self):
        selected = selection_for(fact_option())
        self.assertEqual(selected.scenario_options[0].branch_id, 'switch')
        for bad in (fact_option(''), fact_option('unknown'),
                    Selection('saving_recommendation', '적금 추천', '적금 추천', scenario_branch='switch'),
                    Selection('loan_refinance', '대환', '대환', scenario_branch='switch')):
            with self.subTest(tid=bad.template_id, branch=bad.scenario_branch), self.assertRaises(ContractError):
                selection_for(bad)
        with self.assertRaises(ContractError):
            resolve_options([fact_option()])
        with self.assertRaises(ContractError):
            resolve_options(route_for(fact_option()).selections, excluded_agents=[{'agent': 'product'}])
        with self.assertRaises(ContractError):
            resolve_options([Selection('fixed_rate_comparison', '금리 비교', '금리 비교'), fact_option('rate_b')])

    def test_decision_selector_single_call_with_option(self):
        from agent.supervisor.engine.execution.native_runtime import choose
        from agent.supervisor.planning.semantic.catalog import from_native
        from agent.supervisor.engine.decision.selector import schema, validate

        option = fact_option()
        question = '기존 예금 유지와 해지 비교. ' + option.quote
        catalog = from_native()
        info = {'targets': [], 'product_types': [], 'institution_name': '', 'aspects': [], 'requested_limit': 0}
        raw = {'route': 'template', 'selections': [
            {'template_id': 'deposit_switch', 'quote': '기존 예금 유지와 해지 비교', 'purpose': '비교',
             'constraints': [], 'reference': '', 'info': info, 'memory_policy': 'none', 'scenario_branch': ''},
            {'template_id': option.template_id, 'quote': option.quote, 'purpose': '추가 공개 조회',
             'constraints': [], 'reference': '', 'info': info, 'memory_policy': 'none', 'scenario_branch': 'switch'}],
            'excluded_agents': [], 'reference': '', 'memory_opt_out': '', 'ambiguity': ''}
        self.assertIn('scenario_branch', schema(catalog)['properties']['selections']['items']['properties'])
        route = validate(raw, question, catalog)

        class Selector:
            budget = None
            calls = 0

            def semantic_selector(self, turn, available):
                self.calls += 1
                return route

            def _note(self, *args, **kwargs):
                pass

            def _emit(self, *args, **kwargs):
                pass

        supervisor = Selector()
        source = {'consultation_id': 'c', 'turn_id': 't', 'phase': 'planning',
                  'consultation_context': {}, 'messages': [{'type': 'human', 'content': question}]}
        selected = choose(supervisor, source, question, 'deposit_switch', busy=False,
                          continuing=False, fast=None, scenario_aware=True)
        self.assertEqual(supervisor.calls, 1)
        self.assertIsNotNone(selected)
        self.assertEqual(selected.scenario_template, 'deposit_switch')
        self.assertEqual(selected.guidance()['scenario_options'][0]['scenario_id'], 'switch')
        self.assertIn('deposit_switch', selected.request['template_ids'])
        self.assertIn(option.template_id, selected.request['template_ids'])

    def test_optional_leaf_native_plan_and_idempotency(self):
        sel = selection_for(fact_option())
        decision = decision_for()
        core = deepcopy(decision['execution_plan']['tasks'])
        attach_options(sel, decision)
        tasks = decision['execution_plan']['tasks']
        self.assertEqual(tasks[:len(core)], core)
        self.assertEqual(len(tasks), len(core)+1)
        extra = tasks[-1]
        self.assertEqual(extra['scenario_id'], 'switch')
        self.assertEqual(extra['search_spec']['mode'], 'facts')
        self.assertFalse(extra['depends_on'])
        self.assertFalse(any(extra['task_id'] in t['depends_on'] for t in core))
        snapshot = deepcopy(decision)
        attach_options(sel, decision)
        self.assertEqual(decision, snapshot)

    def test_reject_missing_core_or_wrong_branch_without_mutation(self):
        sel = selection_for(fact_option())
        for mode in ('missing_fund', 'wrong_branch', 'forged_reserved_id', 'core_depends_on_extra'):
            with self.subTest(mode=mode):
                decision = decision_for()
                tasks = decision['execution_plan']['tasks']
                if mode == 'missing_fund':
                    tasks[:] = [t for t in tasks if not (t['scenario_id'] == 'keep' and t['agent'] == 'fund')]
                elif mode == 'wrong_branch':
                    decision['scenario_state']['scenarios'][0]['id'] = 'unregistered'
                elif mode == 'forged_reserved_id':
                    tasks[0]['task_id'] = 'scenario_extra_forged'
                else:
                    tasks[0]['depends_on'].append('scenario_extra_fake')
                snapshot = deepcopy(decision)
                with self.assertRaises(ContractError):
                    attach_options(sel, decision)
                self.assertEqual(snapshot, decision)


if __name__ == '__main__':
    unittest.main()
