"""Offline unit checks and real-entry-point integration regressions.

Run from backend: python -m pytest agent_test/final_advice_agent/test_contract_audit.py -q
Integration tests use the existing synthetic fixtures and ReplayModel, no DB/API.
"""
from copy import deepcopy
from types import SimpleNamespace
import unittest

from .contract_audit import audit_final_advice, audit_hierarchy, audit_references, required_keys


def fixture(*, multi=False, lookup=None, general=False):
    state = {'execution_plan': {'revision': 1, 'tasks': [
        {'task_id': 'a', 'scenario_id': 'a' if multi else None, 'depends_on': []}]},
        'scenario_state': {'scenarios': [{'id': 'a'}, {'id': 'b'}]} if multi else None}
    if multi:
        state['execution_plan']['tasks'].append({'task_id': 'b', 'scenario_id': 'b', 'depends_on': []})
    if general:
        state = {}
    def item(ref_kind, tid, **payload):
        return {'kind': ref_kind, 'payload': {'source_task_id': tid, 'source_run_id': 'run_'+tid,
                'scenario_id': tid if multi else None, 'plan_revision': 1, **payload},
                'context': {}, 'internal': {}}
    items = {} if general else {
        'M0001': item('M', 'a', name='value', value=50, unit='KRW', evidence_ref='e:a'),
        'S0001': item('S', 'a', kind='projection', evidence_ref='e:a'),
        'G0001': item('G', 'a', goal_ref='goal:a', evidence_ref='e:a'),
        'A0001': item('A', 'a', month=1, evidence_ref='e:a'),
        'R0001': item('R', 'a', goal_ref='goal:a', evidence_ref='e:a'),
        'F0001': item('F', 'a', field='condition', evidence_ref='e:fact'),
        'T0001': item('T', 'a', field='description', value='source', evidence_ref='e:text'),
    }
    if multi:
        items['M0002'] = item('M', 'b', name='value', value=60, unit='KRW', evidence_ref='e:b')
    resolved = SimpleNamespace(items=items, general=general, info_template=lookup,
                               accepted={}, question='test')
    sections = []
    from .contract_audit import FIELDS
    for key, it in items.items():
        sections.append({FIELDS[it['kind']]: [deepcopy(it['payload'])], 'title': 'result',
                         'body': 'source', 'evidence_refs': [it['payload']['evidence_ref']]})
    return state, resolved, sections


def by_name(checks, name):
    return next(c for c in checks if c['name'] == name)


def layout_observation(state, resolved, *, partial=False):
    tasks = (state.get('execution_plan') or {}).get('tasks', [])
    multi = bool(state.get('scenario_state'))
    ids = ['a', 'b'] if multi else [None]
    branches = []
    for sid in ids:
        own = [t['task_id'] for t in tasks if t.get('scenario_id') == sid]
        refs = [k for k, item in resolved.items.items() if item['payload']['source_task_id'] in own]
        branches.append({'stage_id': 'advice:'+sid if sid else 'advice_single', 'scenario_id': sid,
                         'status': 'partial' if partial and sid == 'b' else 'completed',
                         'shared_task_ids': [], 'candidate_groups': [],
                         'evaluations': [{'task_ids': own, 'dependency_task_ids': [], 'refs': refs}]})
    synth = {'mode': 'scenario_then_synthesis' if multi else 'single', 'layout_contract': 'validated',
             'native_contract': 'validated' if multi else 'not_required', 'ranking_authorized': False,
             'coverage': 'partial' if partial else 'all_branch_outputs_present' if multi else 'not_required',
             'metric_assessments': []}
    diag = {'advice_hierarchy': {'branches': deepcopy(branches), 'synthesis': synth}}
    context = {'references': [{'ref': k, 'kind': it['payload'].get('kind', it['kind']) if it['kind'] in 'SGAR' else it['kind']} for k, it in resolved.items.items()],
               'advice_hierarchy': {'branches': branches}}
    return diag, context


class AuditUnitTests(unittest.TestCase):
    def test_retention_all_reference_kinds(self):
        _, resolved, sections = fixture()
        checks, metrics = [], {}
        audit_references(resolved, sections, None, checks, metrics)
        self.assertTrue(all(c['status'] == 'pass' for c in checks))
        self.assertEqual(metrics['display_reference_retention_rate'], 1.0)
        self.assertEqual(metrics['verified_reference_retention_rate'], 1.0)

    def test_missing_display_reference_is_critical(self):
        _, resolved, sections = fixture()
        checks, metrics = [], {}
        report = audit_references(resolved, sections[2:], None, checks, metrics)
        self.assertEqual(report['missing_ref_keys'], ['M0001', 'S0001'])
        self.assertEqual(by_name(checks, 'display_reference_retention')['status'], 'fail')
        self.assertTrue(by_name(checks, 'verified_reference_retention')['critical'])

    def test_payload_value_and_source_mutation(self):
        _, resolved, sections = fixture()
        for field, value in [('value', 51), ('source_run_id', 'stale'), ('plan_revision', 0), ('scenario_id', 'other')]:
            with self.subTest(field=field):
                changed = deepcopy(sections)
                changed[0]['metrics'][0][field] = value
                checks = []
                audit_references(resolved, changed, None, checks, {})
                self.assertEqual(by_name(checks, 'verified_payload_integrity')['status'], 'fail')

    def test_evidence_missing_or_swapped(self):
        _, resolved, sections = fixture()
        sections[0]['evidence_refs'] = ['e:fact']
        checks = []
        report = audit_references(resolved, sections, None, checks, {})
        self.assertEqual(by_name(checks, 'section_evidence_integrity')['status'], 'fail')
        self.assertEqual(report['missing_evidence_links'][0]['refs'], ['e:a'])
        self.assertEqual(report['unrelated_evidence_links'][0]['refs'], ['e:fact'])

    def test_lookup_scope_does_not_require_unselected_facts(self):
        _, resolved, sections = fixture(lookup='product_facts_lookup')
        checks = []
        audit_references(resolved, sections[:1], None, checks, {})
        self.assertEqual(by_name(checks, 'verified_reference_retention')['status'], 'not_applicable')
        self.assertEqual(by_name(checks, 'verified_payload_integrity')['status'], 'pass')

    def test_rate_option_filter_preserves_query_scope(self):
        _, resolved, _ = fixture()
        resolved.items['F0001']['internal']['rate_option'] = {'term_months': 12}
        self.assertNotIn('F0001', required_keys(resolved, rate_matches=lambda opt: opt['term_months'] == 24))

    def test_candidate_evidence_can_be_indirect_but_not_lost_globally(self):
        _, resolved, sections = fixture()
        candidate = {'source_task_id': 'a', 'source_run_id': 'run_a', 'candidate_id': 'candidate:a'}
        resolved.items['C0001'] = {'kind': 'C', 'payload': candidate, 'context': {},
                                   'internal': {'candidate': {'evidence_refs': ['e:candidate']}}}
        resolved.accepted = {'a': {'data': {'mode': 'recommendations'}}}
        sections[0]['candidate_refs'] = [candidate]
        checks = []
        audit_references(resolved, sections, None, checks, {})
        self.assertEqual(by_name(checks, 'section_evidence_integrity')['status'], 'fail')
        sections.append({'title': 'candidate', 'candidate_refs': [candidate], 'evidence_refs': ['e:candidate']})
        checks = []
        audit_references(resolved, sections, None, checks, {})
        self.assertEqual(by_name(checks, 'section_evidence_integrity')['status'], 'pass')

    def test_comparison_payload_change_is_critical(self):
        _, resolved, sections = fixture()
        comparison = {'kind': 'scenario', 'status': 'comparable_metrics', 'rows': [{'value': 10}]}
        sections.append({'comparison': {'kind': 'scenario', 'status': 'comparable_metrics', 'rows': [{'value': 20}]}})
        checks = []
        audit_references(resolved, sections, comparison, checks, {})
        self.assertEqual(by_name(checks, 'comparison_payload_integrity')['status'], 'fail')

    def test_single_plan_does_not_create_scenarios(self):
        state, resolved, sections = fixture()
        diag, ctx = layout_observation(state, resolved)
        checks = []
        audit_hierarchy(state, resolved, diag, ctx, sections, checks, {}, draft_count=len(sections))
        self.assertEqual(by_name(checks, 'published_plan_hierarchy')['status'], 'pass')
        self.assertEqual(by_name(checks, 'model_context_branch_isolation')['status'], 'pass')
        diag['advice_hierarchy']['synthesis']['mode'] = 'scenario_then_synthesis'
        checks = []
        audit_hierarchy(state, resolved, diag, ctx, sections, checks, {})
        self.assertEqual(by_name(checks, 'published_plan_hierarchy')['status'], 'fail')

    def test_cross_branch_context_mixing(self):
        state, resolved, sections = fixture(multi=True)
        diag, ctx = layout_observation(state, resolved)
        ctx['advice_hierarchy']['branches'][0]['evaluations'][0]['refs'].append('M0002')
        checks = []
        audit_hierarchy(state, resolved, diag, ctx, sections, checks, {})
        self.assertEqual(by_name(checks, 'model_context_branch_isolation')['status'], 'fail')

    def test_partial_branch_comparison_rejected(self):
        state, resolved, sections = fixture(multi=True)
        diag, ctx = layout_observation(state, resolved, partial=True)
        sections.append({'comparison': {'kind': 'scenario', 'status': 'not_comparable', 'rows': []}})
        checks = []
        audit_hierarchy(state, resolved, diag, ctx, sections, checks, {})
        self.assertEqual(by_name(checks, 'partial_scenario_comparison_safety')['status'], 'pass')
        sections[-1]['comparison']['rows'] = [{'value': 10}]
        checks = []
        audit_hierarchy(state, resolved, diag, ctx, sections, checks, {})
        self.assertEqual(by_name(checks, 'partial_scenario_comparison_safety')['status'], 'fail')

    def test_shared_dependency_scope_and_unrelated_source(self):
        state, resolved, sections = fixture(multi=True)
        state['execution_plan']['tasks'].append({'task_id': 'shared', 'scenario_id': None, 'depends_on': []})
        for task in state['execution_plan']['tasks'][:2]:
            task['depends_on'] = ['shared']
        resolved.items['F0002'] = {'kind': 'F', 'payload': {'source_task_id': 'shared', 'scenario_id': None},
                                   'context': {}, 'internal': {}}
        diag, ctx = layout_observation(state, resolved)
        for b in ctx['advice_hierarchy']['branches']:
            b['shared_task_ids'] = ['shared']
            b['evaluations'][0]['dependency_task_ids'] = ['shared']
            b['evaluations'][0]['refs'].append('F0002')
        checks = []
        audit_hierarchy(state, resolved, diag, ctx, sections, checks, {})
        self.assertEqual(by_name(checks, 'model_context_branch_isolation')['status'], 'pass')
        ctx['advice_hierarchy']['branches'][0]['evaluations'][0]['dependency_task_ids'] = []
        checks = []
        audit_hierarchy(state, resolved, diag, ctx, sections, checks, {})
        self.assertEqual(by_name(checks, 'model_context_branch_isolation')['status'], 'fail')

    def test_server_evidence_cannot_mix_branches(self):
        state, resolved, sections = fixture(multi=True)
        diag, ctx = layout_observation(state, resolved)
        sections.append({'title': '검증된 추가 근거', 'metrics': [resolved.items[k]['payload'] for k in ('M0001', 'M0002')]})
        checks = []
        audit_hierarchy(state, resolved, diag, ctx, sections, checks, {}, draft_count=len(sections)-1)
        self.assertEqual(by_name(checks, 'server_evidence_scope')['status'], 'fail')

    def test_no_advice_not_scored_as_guard_pass(self):
        checks, metrics = [], {}
        audit_final_advice({}, {'status': 'blocked', 'final_advice': None}, [], None,
                           general=False, checks=checks, metrics=metrics)
        self.assertEqual(by_name(checks, 'output_guard')['status'], 'not_applicable')
        self.assertIsNone(metrics['output_guard_pass'])
        checks = []
        audit_final_advice({}, {'status': 'draft_ready', 'final_advice': None}, [], None,
                           general=False, checks=checks, metrics={})
        self.assertEqual(by_name(checks, 'output_guard')['status'], 'fail')


class ProductionIntegrationTests(unittest.TestCase):
    def _run(self, name, *, draft=None, partial=False):
        from agent.node_agents.final_advice_agent.testing.fixtures import case, ReplayModel
        from agent.node_agents.final_advice_agent.agent import run_final_advice
        state = case(name)
        if state.get('execution_plan'):
            state['consultation_id'] = 'synthetic_advice_eval'
        if partial:
            state['review_results'].pop('switch')
        model = ReplayModel(draft=draft)
        drafts = []
        out = run_final_advice(deepcopy(state), model=model, general=name == 'general', draft_sink=drafts.append)
        self.assertIn(out['status'], {'draft_ready', 'partial'}, out.get('diagnostics'))
        checks, metrics = [], {}
        report = audit_final_advice(state, out, drafts, model.context,
                                    general=name == 'general', checks=checks, metrics=metrics)
        self.assertFalse([c for c in checks if c['status'] == 'fail'], checks)
        self.assertTrue(report['guard_passed'])
        return state, out, drafts, model.context

    def test_real_entry_points(self):
        for name in ('fund', 'candidate', 'mixed', 'scenario', 'no_match', 'general'):
            with self.subTest(name=name):
                self._run(name)

    def test_partial_branch_retains_successful_evidence(self):
        self._run('scenario', partial=True)

    def test_omitted_metrics_and_display_refs_restored(self):
        self._run('fund', draft={'summary': '확인된 결과입니다.', 'sections': [
            {'title': '검토 결과', 'body': '[[M0001]]', 'refs': ['M0001']}], 'warnings': []})

    def test_guard_rejects_tampered_final(self):
        state, out, drafts, context = self._run('fund')
        metric = next(m for s in out['final_advice']['sections'] for m in s.get('metrics', []))
        metric['value'] += 1
        checks = []
        report = audit_final_advice(state, out, drafts, context, general=False, checks=checks, metrics={})
        self.assertFalse(report['guard_passed'])
        self.assertEqual(by_name(checks, 'output_guard')['status'], 'fail')
        self.assertEqual(by_name(checks, 'verified_payload_integrity')['status'], 'fail')
