"""Regression coverage for candidate authority and scenario hierarchy."""
from __future__ import annotations
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from ..agent import prepare_advice, run_final_advice, run_safe_fallback
from ..individual_advice.registry import REGISTRY, strategy_for
from ..scenario_synthesis import synthesizer
from ..tools.response_builder import build_advice
from .fixtures import ReplayModel, case, task, policy, review


def candidate_ids(result):
    return [c['candidate_id'] for s in result['final_advice']['sections'] for c in s.get('candidate_refs', [])]


def draft(body, refs):
    return {'summary': '확인된 결과를 안내합니다.', 'sections': [{'title': '검토 결과', 'body': body, 'refs': refs}], 'warnings': []}


def report(s, tid, *, decision='direct', hints=None):
    s['workflow_report'] = {'template_gate': {'template_id': tid, 'decision': decision,
                                             'continuity_template_ids': hints or []}}
    return s


class HierarchyTests(TestCase):
    def test_registry_mapping(self):
        for tid, group in {
            'product_eligibility': 'product',
            'product_based_calculation': 'product',
            'policy_benefit_projection': 'policy',
            'savings_capacity_planning': 'goal',
        }.items():
            with self.subTest(template=tid):
                self.assertIn(tid, REGISTRY)
                self.assertEqual(strategy_for(tid).id, group)
        self.assertEqual(strategy_for('contract_switch').id, 'contract')
        self.assertEqual(strategy_for('unknown').id, 'neutral')
        from agent.supervisor.planning.tasks.registry import REGISTRY as supervisor_registry
        self.assertEqual(set(REGISTRY), set(supervisor_registry))

    def test_direct_template(self):
        s = report(case('candidate'), 'saving_recommendation')
        r, _, ctx = prepare_advice(s)
        branch = ctx['advice_hierarchy']['branches'][0]
        self.assertEqual(branch['evaluations'][0]['binding'], 'direct_stage')
        self.assertEqual(branch['evaluations'][0]['template_id'], 'saving_recommendation')
        self.assertEqual(branch['evaluations'][0]['reference_counts']['C'], 2)
        self.assertEqual(set(branch['evaluations'][0]['refs']), set(r.items))

    def test_guided_template_neutral(self):
        s = report(case('mixed'), 'saving_recommendation', decision='guided', hints=['policy_eligibility'])
        _, _, ctx = prepare_advice(s)
        branch = ctx['advice_hierarchy']['branches'][0]
        self.assertEqual(branch['template_hints'], ['saving_recommendation', 'policy_eligibility'])
        self.assertTrue(all(e['template_id'] is None for e in branch['evaluations']))

    def test_explicit_bindings_revision_and_turn(self):
        s = report(case('mixed'), 'product_policy_combination', decision='guided')
        s['consultation_id'] = 'consultation_dev'
        binding = {'plan_revision': 1, 'turn_id': s['turn_id'], 'consultation_id': s['consultation_id'], 'bindings': [
            {'scenario_id': None, 'template_id': 'saving_recommendation', 'template_instance_id': 'saving_1', 'task_ids': ['product']},
            {'scenario_id': None, 'template_id': 'policy_eligibility', 'template_instance_id': 'policy_1', 'task_ids': ['policy']},
            {'scenario_id': None, 'template_id': 'simple_calculation', 'template_instance_id': 'fund_1', 'task_ids': ['fund']}]}
        s['workflow_report']['advice_template_bindings'] = binding
        _, _, ctx = prepare_advice(s)
        self.assertEqual([x['binding'] for x in ctx['advice_hierarchy']['branches'][0]['evaluations']], ['explicit']*3)
        for key, value in [('plan_revision', 2), ('turn_id', 'other'), ('consultation_id', 'other')]:
            with self.subTest(key=key):
                wrong = deepcopy(s); wrong['workflow_report']['advice_template_bindings'][key] = value
                _, _, ctx = prepare_advice(wrong)
                self.assertTrue(all(e['binding'] == 'unbound_invalid_explicit' for e in ctx['advice_hierarchy']['branches'][0]['evaluations']))

    def test_bad_binding_duplicate_task(self):
        s = case('mixed')
        s['workflow_report'] = {'advice_template_bindings': {'plan_revision':1, 'turn_id':s['turn_id'], 'bindings': [
            {'scenario_id':None, 'template_id':'saving_recommendation','template_instance_id':'a','task_ids':['product','fund']},
            {'scenario_id':None, 'template_id':'policy_eligibility','template_instance_id':'b','task_ids':['policy','fund']}]}}
        _, _, ctx = prepare_advice(s)
        self.assertTrue(all(e['template_id'] is None for e in ctx['advice_hierarchy']['branches'][0]['evaluations']))

    def test_omitted_candidate_is_restored(self):
        result = run_final_advice(case('candidate'), model=ReplayModel(draft('[[C0001]]', ['C0001'])))
        self.assertEqual(result['status'], 'draft_ready', result['diagnostics'])
        roster = next(s for s in result['final_advice']['sections'] if s['title'].startswith('조회 후보 목록'))
        self.assertEqual([c['candidate_id'] for c in roster['candidate_refs']], ['product:fixture1','product:fixture2'])
        self.assertIn('실제 개인별 자격', roster['body'])
        self.assertTrue('별도 확인이 필요합니다' in roster['body']
                        or '추가로 확인해야 합니다' in roster['body'])
        self.assertEqual(result['diagnostics']['model_calls'], 1)

    def test_metadata_only_candidate_is_restored(self):
        result = run_final_advice(case('candidate'), model=ReplayModel(draft('조건을 확인합니다.', ['C0001','C0002'])))
        self.assertEqual(result['status'], 'draft_ready', result['diagnostics'])
        self.assertTrue(any(s['title'].startswith('조회 후보 목록') for s in result['final_advice']['sections']))

    def test_reordered_candidate_roster_uses_native_order(self):
        result = run_final_advice(case('candidate'), model=ReplayModel(draft('[[C0002]] / [[C0001]]', ['C0002','C0001'])))
        self.assertEqual(result['status'], 'draft_ready', result['diagnostics'])
        roster = next(s for s in result['final_advice']['sections'] if s['title'].startswith('조회 후보 목록'))
        self.assertEqual([c['candidate_id'] for c in roster['candidate_refs']], ['product:fixture1','product:fixture2'])

    def test_ordered_candidate_no_duplicate_roster(self):
        result = run_final_advice(case('candidate'), model=ReplayModel(draft('[[C0001]] / [[C0002]]', ['C0001','C0002'])))
        self.assertEqual(result['status'], 'draft_ready', result['diagnostics'])
        self.assertFalse(any(s['title'].startswith('조회 후보 목록') for s in result['final_advice']['sections']))

    def test_candidate_override_repaired(self):
        for body in ('[[C0001]]을 최우선으로 추천합니다.', '[[C0002]]를 후보에서 제외합니다.'):
            with self.subTest(body=body):
                from agent.nodes.output_guard import validate_advice
                from ..contracts import AdviceContractError

                state = case('candidate')
                before = deepcopy(state)
                value = draft(body, ['C0001', 'C0002'])
                resolved, comparison, _ = prepare_advice(state)

                with self.assertRaises(AdviceContractError) as rejected:
                    build_advice(resolved, value, comparison)

                self.assertEqual(
                    rejected.exception.details['reason'],
                    'unauthorized_candidate_or_strategy_decision',
                )

                model = ReplayModel(value)
                drafts = []
                result = run_final_advice(
                    state, model=model, draft_sink=drafts.append
                )

                self.assertEqual(
                    result['status'], 'draft_ready',
                    result['diagnostics'],
                )
                self.assertEqual(model.calls, 1)
                self.assertEqual(state, before)
                self.assertEqual(len(drafts), 1)

                self.assertTrue(any(
                    row.get('reason') ==
                    'unauthorized_candidate_or_strategy_decision'
                    for row in result['diagnostics']['draft_recovery']
                ))

                self.assertEqual(
                    set(candidate_ids(result)),
                    {'product:fixture1', 'product:fixture2'},
                )

                advice = result['final_advice']
                prose = '\n'.join([
                    advice['summary'],
                    *(s['title'] + '\n' + s['body']
                      for s in advice['sections']),
                    *advice['warnings'],
                ])

                self.assertNotIn(body.split(']]', 1)[1], prose)

                for candidate in state['agent_results']['product']['data']['candidates']:
                    self.assertIn(candidate['name'], prose)

                approved, issues = validate_advice(
                    {**state, 'final_advice': advice}, drafts[0]
                )
                self.assertEqual(issues, [])
                self.assertIsNotNone(approved)
                self.assertEqual(approved['validation'], 'passed')

    def test_conditional_advice_allowed(self):
        result = run_final_advice(case('candidate'), model=ReplayModel(draft('[[C0001]]은 가입 조건을 확인한 뒤 검토할 수 있습니다.', ['C0001'])))
        self.assertEqual(result['status'], 'draft_ready', result['diagnostics'])

    def test_unsafe_candidate_not_restored(self):
        s = case('candidate'); s['agent_results']['product']['data']['candidates'][1]['name'] = '<script>bad</script>'
        result = run_final_advice(s, model=ReplayModel())
        self.assertEqual(result['status'], 'partial', result['diagnostics'])
        self.assertNotIn('product:fixture2', candidate_ids(result))

    def test_lookup_is_not_promoted_to_recommendation(self):
        s = report(case('candidate'), 'product_facts_lookup')
        result = run_final_advice(s, model=ReplayModel(draft('[[C0001]]', ['C0001'])))
        self.assertIn(result['status'], ('draft_ready','partial'), result['diagnostics'])
        self.assertFalse(any(sec['title'].startswith('조회 후보 목록') for sec in result['final_advice']['sections']))

    def test_validated_scenario_and_metric_leader(self):
        s = report(case('scenario'), 'contract_switch'); s['consultation_id'] = 'consultation_dev'
        r, cmp, ctx = prepare_advice(s)
        h = ctx['advice_hierarchy']; self.assertEqual(h['synthesis']['mode'],'scenario_then_synthesis')
        native = synthesizer.native_module()
        self.assertIsNotNone(native)
        self.assertEqual(h['synthesis']['native_contract'], 'validated')
        self.assertEqual(h['synthesis']['coverage'], 'all_branch_outputs_present')
        self.assertFalse(h['synthesis']['ranking_authorized'])
        self.assertEqual(cmp['status'], 'comparable_metrics')
        self.assertTrue(all(a['leading_scenario_ids'] == ['switch'] for a in h['synthesis']['metric_assessments']))
        by_sid = {b['scenario_id']:b for b in h['branches']}
        for sid,b in by_sid.items():
            self.assertTrue(all(r.items[k]['payload']['scenario_id'] == sid for e in b['evaluations'] for k in e['refs']))
        result = run_final_advice(s, model=ReplayModel())
        self.assertTrue(any(sec['title']=='시나리오별 지표 비교 요약' for sec in result['final_advice']['sections']))
        self.assertEqual(result['diagnostics']['model_calls'],1)

    def test_incomplete_scenario_no_leader(self):
        s = case('scenario'); s['consultation_id'] = 'consultation_dev'; s['review_results'].pop('switch')
        result = run_final_advice(s, model=ReplayModel())
        self.assertEqual(result['status'], 'partial', result['diagnostics'])
        h = result['diagnostics']['advice_hierarchy']['synthesis']
        self.assertEqual(h['coverage'], 'partial')
        self.assertEqual(h['metric_assessments'], [])

    def test_partial_branch_does_not_publish_metric_leader(self):
        s = case('scenario'); s['consultation_id'] = 'consultation_dev'
        t = task('support', 'policy', 'keep')
        s['execution_plan']['tasks'].append(t)
        s['agent_results']['support'] = policy(t)
        s['review_results']['support'] = review(t['run_id'])
        result = run_final_advice(s, model=ReplayModel())
        self.assertEqual(result['status'], 'partial', result['diagnostics'])
        synthesis = result['diagnostics']['advice_hierarchy']['synthesis']
        self.assertEqual(synthesis['coverage'], 'partial')
        self.assertEqual(synthesis['metric_assessments'], [])
        self.assertFalse(any(x['title']=='시나리오별 지표 비교 요약' for x in result['final_advice']['sections']))

    def test_guidance_only_explicit_binding_blocks(self):
        s = case('scenario'); s['consultation_id'] = 'consultation_dev'
        s['workflow_report'] = {'advice_template_bindings': {
            'plan_revision': 1, 'turn_id': s['turn_id'], 'consultation_id': s['consultation_id'],
            'bindings': [
                {'scenario_id': 'keep', 'template_id': 'goal_debt_allocation', 'template_instance_id': 'a', 'task_ids': ['keep']},
                {'scenario_id': 'switch', 'template_id': 'goal_debt_allocation', 'template_instance_id': 'b', 'task_ids': ['switch']}]}}
        from dataclasses import replace
        from agent.supervisor.planning.scenarios import registry
        draft = replace(registry.REGISTRY['goal_debt_allocation'], execution_policy='guidance_only')
        model = ReplayModel()
        with patch.dict(registry.REGISTRY, {'goal_debt_allocation': draft}):
            result = run_final_advice(s, model=model)
        self.assertEqual(result['diagnostics']['code'], 'SCENARIO_EXECUTION_NOT_VERIFIED')
        self.assertEqual(model.calls, 0)

    def test_tie_not_arbitrary_winner(self):
        s = case('scenario'); switch = s['agent_results']['switch']['data']; keep = s['agent_results']['keep']['data']
        for metric in switch['metrics']:
            metric['value'] = keep['metrics'][0]['value']
            switch['calculations'][0]['data'][metric['name']] = metric['value']
        _, _, ctx = prepare_advice(s)
        self.assertTrue(all(a['tied'] and a['leading_scenario_ids'] == ['keep','switch'] for a in ctx['advice_hierarchy']['synthesis']['metric_assessments']))

    def test_guidance_only_never_executed(self):
        s = report(case('scenario'), 'goal_debt_allocation')
        from dataclasses import replace
        from agent.supervisor.planning.scenarios import registry
        draft = replace(registry.REGISTRY['goal_debt_allocation'], execution_policy='guidance_only')
        model = ReplayModel()
        with patch.dict(registry.REGISTRY, {'goal_debt_allocation': draft}):
            result = run_final_advice(s, model=model)
        self.assertEqual(result['diagnostics']['code'], 'SCENARIO_EXECUTION_NOT_VERIFIED')
        self.assertEqual(result['status'], 'blocked'); self.assertEqual(model.calls,0)

    def test_missing_native_layout_blocks_model(self):
        model = ReplayModel()
        with patch.object(synthesizer,'native_module',return_value=None):
            result = run_final_advice(case('scenario'), model=model)
        self.assertEqual(result['status'], 'blocked', result['diagnostics'])
        self.assertEqual(result['diagnostics']['code'], 'ADVICE_SCENARIO_CONTRACT_UNAVAILABLE')
        self.assertEqual(model.calls, 0)

    def test_native_layout_rejection_blocks_model(self):
        class InvalidLayout:
            @staticmethod
            def describe_advice_flow(*args): raise ValueError('INVALID')
        with patch.object(synthesizer,'native_module',return_value=InvalidLayout):
            model = ReplayModel(); result = run_final_advice(case('scenario'),model=model)
        self.assertEqual(result['diagnostics']['code'],'INVALID_ADVICE_SCENARIO_LAYOUT')
        self.assertEqual(model.calls,0)

    def test_rebuild_identical_for_guard(self):
        s = case('scenario'); saved=[]; result=run_final_advice(s,model=ReplayModel(),draft_sink=saved.append)
        r,cmp,_=prepare_advice(s)
        rebuilt=build_advice(r,saved[0],cmp); original=deepcopy(result['final_advice'])
        self.assertEqual({k:v for k,v in rebuilt.items() if k!='advice_id'}, {k:v for k,v in original.items() if k!='advice_id'})

    def test_safe_fallback_keeps_candidates(self):
        result = run_safe_fallback(case('candidate'))
        self.assertEqual(result['status'],'partial', result['diagnostics'])
        self.assertEqual(set(candidate_ids(result)), {'product:fixture1','product:fixture2'})
        self.assertEqual(result['diagnostics']['model_calls'],0)
