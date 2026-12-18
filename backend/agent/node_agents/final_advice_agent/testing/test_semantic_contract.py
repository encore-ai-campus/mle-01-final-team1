"""Round 4 contract regression; fixture/replay only, no API or database."""
from __future__ import annotations

from copy import deepcopy
from unittest import TestCase

from agent.nodes.output_guard import validate_advice

from ..agent import prepare_advice, run_final_advice
from ..tools.semantic_contract import compile_contract, compact_common_lines, observed_comparison_conditions
from ..tools.semantic_recovery import bind_result_literals
from .fixtures import DATE, ReplayModel, case, envelope, state, task
from .test_input_and_meaning import make_draft, set_question


def calculation(t, tool, inputs, metrics):
    """Native Fund fixture with a single verified alias and exact evidence."""
    alias = 'contract_fixture'
    ev = 'calc:' + t['task_id'] + ':' + t['run_id'] + ':' + alias
    identity = {k: t[k] for k in ('task_id', 'run_id', 'scenario_id')}
    identity['plan_revision'] = 1
    data = {name: value for name, value, _ in metrics}
    return envelope(t, {'result_schema_version': 'fund.v3', 'as_of': DATE,
                        'calculations': [{'alias': alias, 'tool': tool, 'status': 'completed', 'data': data, 'evidence_ref': ev, 'provenance': []}],
                        'calculation_evidence': {ev: {'tool': tool, 'inputs': inputs, 'result_alias': alias, 'provenance': []}},
                        'metrics': [{**identity, 'name': name, 'value': value, 'unit': unit, 'value_kind': 'assumed',
                                     'as_of': DATE, 'calculation_alias': alias, 'metric_id': ev + ':' + name,
                                     'evidence_ref': ev} for name, value, unit in metrics],
                        'series': [], 'goal_results': [], 'asset_snapshots': []}, [ev])


def direct(s, tid):
    s['workflow_report'] = {'template_gate': {'decision': 'direct', 'template_id': tid, 'continuity_template_ids': []}}
    return s


def metric_key(resolved, name):
    return next(k for k, item in resolved.items.items() if item['kind'] == 'M' and item['payload']['name'] == name)


def prose(advice):
    return '\n'.join([advice['summary'], *(s['body'] for s in advice['sections']), *advice['warnings']])


class SemanticContractTests(TestCase):
    def run_guarded(self, s, draft):
        before = deepcopy(s)
        model, drafts = ReplayModel(draft), []
        out = run_final_advice(s, model=model, draft_sink=drafts.append)
        self.assertIn(out['status'], ('draft_ready', 'partial'), out['diagnostics'])
        self.assertEqual(model.calls, 1)
        self.assertEqual(s, before)
        self.assertEqual(len(drafts), 1)
        advice, issues = validate_advice({**s, 'final_advice': out['final_advice']}, drafts[0])
        self.assertEqual(issues, [])
        self.assertEqual(advice['validation'], 'passed')
        diag = out['diagnostics']['semantic_contract']
        self.assertEqual(diag['delivery']['total'], diag['required_clauses'])
        return advice, drafts[0], out['diagnostics']

    def test_model_cannot_omit_net_worth_definition_or_core_result(self):
        t = task('fund', 'fund')
        s = direct(state('순자산을 알려 주세요.', [t], [calculation(t, 'calculate_net_worth',
                         {'total_assets_krw': 12_500_000, 'total_debt_krw': 2_500_000},
                         [('total_assets_krw', 12_500_000, 'KRW'), ('total_debt_krw', 2_500_000, 'KRW'), ('net_worth_krw', 10_000_000, 'KRW')])]), 'net_worth_calculation')
        resolved, _, ctx = prepare_advice(s)
        key = metric_key(resolved, 'net_worth_krw')
        self.assertIn(key, ctx['semantic_contract']['primary_refs'])
        other = metric_key(resolved, 'total_assets_krw')
        a, _, _ = self.run_guarded(s, make_draft('[[%s]]' % other, [other]))
        self.assertIn('순자산', a['summary'])
        self.assertIn('총자산에서 부채를 차감', prose(a))
        self.assertIn('10,000,000원', prose(a))

    def test_savings_capacity_bound_conditions_are_not_optional(self):
        t = task('fund', 'fund')
        s = direct(state('신규 저축 여력을 알려 주세요.', [t], [calculation(t, 'calculate_savings_capacity',
                         {'monthly_net_income_krw': 3_000_000, 'monthly_living_expenses_krw': 1_000_000,
                          'monthly_debt_payment_krw': 500_000, 'existing_monthly_contribution_krw': 200_000, 'monthly_reserve_krw': 300_000},
                         [('new_savings_capacity_krw', 1_000_000, 'KRW/month')])]), 'savings_capacity_planning')
        a, _, _ = self.run_guarded(s, make_draft('[[M0001]]', ['M0001']))
        self.assertIn('기존 저축 납입액', prose(a))
        self.assertIn('예비비', prose(a))
        self.assertIn('계산 입력 조건', prose(a))
        self.assertIn('300,000원', prose(a))

    def test_zero_rate_is_native_decimal_condition_not_model_guess(self):
        t = task('fund', 'fund')
        s = direct(state('감당 가능한 원금을 알려 주세요.', [t], [calculation(t, 'solve_loan_capacity',
                         {'monthly_payment_budget_krw': 250_000, 'term_months': 8, 'annual_rate_pct': '0', 'repayment_method': 'equal_principal'},
                         [('affordable_principal_krw', 2_000_000, 'KRW'), ('max_payment_krw', 250_000, 'KRW/month')])]), 'loan_capacity_calculation')
        a, _, _ = self.run_guarded(s, make_draft('[[M0001]]', ['M0001']))
        self.assertIn('무이자 가정', prose(a))
        self.assertIn('실제 승인 한도', prose(a))

    def test_exact_scalar_lookup_summary_only_recovery(self):
        spec = {'mode': 'facts', 'targets': [{'domain': 'policy', 'name': '가상 정책'}], 'fact_fields': ['application_method']}
        t = task('lookup', 'policy', spec=spec)
        ev = 'fixture:application_method'
        s = direct(state('신청 방법만 알려 주세요.', [t], [envelope(t, {'mode': 'facts', 'candidates': [],
                   'search_meta': {'outcome': 'found'}, 'facts': [{'fact_id': 'method', 'field': 'application_method',
                   'status': 'verified', 'source_kind': 'catalog', 'target_name': '가상 정책',
                   'value': '관할 기관 방문 신청', 'evidence_ref': ev}]}, [ev])]), 'policy_facts_lookup')
        resolved, _, _ = prepare_advice(s)
        self.assertIn('F0001', resolved.items)
        a, canonical, diag = self.run_guarded(s, {'summary': '[[F0001]]', 'summary_refs': ['F0001'], 'sections': [], 'warnings': []})
        self.assertEqual(canonical['summary'], '[[F0001]]')
        self.assertIn('관할 기관 방문 신청', a['summary'])
        self.assertTrue(any(ev in sec.get('evidence_refs', []) for sec in a['sections']))
        self.assertEqual(diag['draft_recovery'][0]['mode'], 'minimal_verified_section')

    def test_empty_sections_without_verified_fact_remain_rejected(self):
        s = case('fund')
        out = run_final_advice(s, model=ReplayModel({'summary': '[[M0001]]', 'summary_refs': ['M0001'], 'sections': [], 'warnings': []}))
        self.assertEqual(out['status'], 'failed')
        self.assertEqual(out['diagnostics']['code'], 'INVALID_DRAFT_SECTIONS')

    def test_exact_labelled_result_rebinding_preserves_sentence(self):
        s = case('fund')
        resolved, _, _ = prepare_advice(s)
        key = metric_key(resolved, 'projected_net_worth_krw')
        raw = '예상 순자산은 1,300만원입니다. 현금흐름은 지속적으로 점검하세요.'
        converted, keys = bind_result_literals(resolved, raw, [key])
        self.assertEqual(keys, [key])
        self.assertIn('[[%s:v]]' % key, converted)
        self.assertTrue(converted.endswith('현금흐름은 지속적으로 점검하세요.'))
        a, canonical, diag = self.run_guarded(s, make_draft(raw, [key]))
        self.assertIn('예상 순자산은', canonical['sections'][0]['body'])
        self.assertIn('현금흐름은 지속적으로 점검하세요.', prose(a))
        self.assertGreater(diag['draft_recovery'][0]['result_bindings'], 0)

    def test_same_value_different_role_or_wrong_unit_never_bound(self):
        resolved, _, _ = prepare_advice(case('fund'))
        key = metric_key(resolved, 'projected_net_worth_krw')
        for raw in ('예상 총자산은 1,300만원입니다.', '예상 순자산은 1,300만원/월입니다.', '1,300만원입니다.', '예상 순자산은 1,300만원 이상이면 가능합니다.'):
            with self.subTest(raw=raw):
                self.assertEqual(bind_result_literals(resolved, raw, [key]), (raw, []))

    def test_same_name_different_branches_is_ambiguous_even_if_value_matches(self):
        resolved, _, _ = prepare_advice(case('scenario'))
        keys = [k for k, i in resolved.items.items() if i['kind'] == 'M' and i['payload']['name'] == 'projected_net_worth_krw']
        raw = '예상 순자산은 1,300만원입니다.'
        self.assertEqual(bind_result_literals(resolved, raw, keys), (raw, []))

    def test_wrong_user_attribution_is_rebuilt_from_actual_calculation(self):
        s = set_question(case('fund'), '앞으로의 순자산을 알려 주세요.')
        resolved, _, _ = prepare_advice(s)
        period = next(k for k, i in resolved.input_conditions.items() if i['context']['source'] == 'calculation_input' and i['context']['role'] == 'period')
        a, canonical, diag = self.run_guarded(s, make_draft(f'질문에서 제시하신 기간은 [[{period}]]이며 [[M0001]]입니다.', [period, 'M0001']))
        self.assertNotIn('질문에서 제시하신 기간', canonical['sections'][0]['body'])
        self.assertIn('12개월', prose(a))
        self.assertEqual(diag['draft_recovery'][0]['code'], 'INPUT_PROVENANCE_MISMATCH')

    def test_common_rows_keep_every_payload_but_not_repeated_bare_lists(self):
        s = case('scenario')
        switch = s['agent_results']['switch']['data']
        keep = s['agent_results']['keep']['data']
        for m in switch['metrics']:
            m['value'] = keep['metrics'][0]['value']
            switch['calculations'][0]['data'][m['name']] = m['value']
        resolved, comparison, _ = prepare_advice(s)
        contract = resolved.semantic_contract
        self.assertTrue(contract.common_refs)
        keys = list(contract.common_refs)
        body = '\n'.join('- [[' + k + ']]' for k in keys)
        self.assertNotIn('[[M', compact_common_lines(body, keys, contract))
        a, _, _ = self.run_guarded(s, make_draft(body, keys))
        self.assertEqual(a['sections'][-1]['comparison'], comparison)
        common = next(sec for sec in a['sections'] if sec['title'] == '모든 전략의 공통 결과')
        self.assertIn('동률', common['body'])
        self.assertEqual(len(common['metrics']), len(keys))
        self.assertEqual((a['summary'] + '\n' + common['body']).count('13,000,000원'), len(keys) // 2)

    def test_unaccepted_branch_never_becomes_meaning_contract(self):
        s = case('scenario')
        s['review_results'].pop('switch')
        resolved, comparison, _ = prepare_advice(s)
        self.assertEqual(comparison['status'], 'not_comparable')
        self.assertFalse(resolved.semantic_contract.common_refs)
        self.assertTrue(all(b.scope[3] == 'keep' for b in resolved.semantic_contract.blocks if b.scope))
        self.assertTrue(all(resolved.items[k]['payload']['scenario_id'] == 'keep' for k in resolved.semantic_contract.primary))

    def test_actual_different_period_is_not_new_comparison_permission(self):
        a, b = task('short', 'fund', 'short'), task('long', 'fund', 'long')
        scenarios = {'baseline_ref': 'fixture', 'scenarios': [{'id': 'short', 'label': '단기', 'assumptions': {'horizon_months': 6}},
                     {'id': 'long', 'label': '장기', 'assumptions': {'horizon_months': 9}}]}
        s = direct(state('납입원금을 비교해 주세요.', [a, b], [calculation(a, 'calculate_savings_principal', {'monthly_contribution_krw': 200_000, 'term_months': 6}, [('principal_krw', 1_200_000, 'KRW')]),
                   calculation(b, 'calculate_savings_principal', {'monthly_contribution_krw': 300_000, 'term_months': 9}, [('principal_krw', 2_700_000, 'KRW')])], mode='strategy_compare', scenarios=scenarios), 'savings_plan_comparison')
        resolved, comparison, _ = prepare_advice(s)
        self.assertEqual(comparison['status'], 'not_comparable')
        self.assertFalse(comparison['rows'])
        self.assertIn('계산 기간', observed_comparison_conditions(resolved))
        self.assertIn('월 납입액', observed_comparison_conditions(resolved))
        self.assertEqual(compile_contract(resolved, comparison, s), resolved.semantic_contract)
