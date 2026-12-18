"""Round 5: bound input evidence, completion coverage, and concise delivery."""
from __future__ import annotations

from copy import deepcopy
from unittest import TestCase

from ..agent import prepare_advice
from ..tools.input_conditions import validate_input_usage
from ..tools.semantic_contract import compile_contract
from ..tools.semantic_delivery import DeliveryLedger, ProseUnit, compact_reference_clauses
from ..tools.semantic_recovery import repair_empty_sections
from ..tools.response_builder import _section_text, _summary_keys
from ..tools.tie_display import zero_difference_keys
from ..contracts import AdviceContractError
from .fixtures import case, envelope, state, task
from .test_semantic_contract import calculation, direct, metric_key, prose
from . import test_semantic_contract as prior_tests
from .test_input_and_meaning import make_draft


def clauses(contract, code):
    return [c for b in contract.blocks for c in b.clauses if c.code == code]


def inputs_for(s, tid):
    records = s['agent_results'][tid]['data']['calculation_evidence']
    return next(iter(records.values()))['inputs']


class BoundMeaningTests(TestCase):
    def test_horizon_alone_never_proves_cashflow(self):
        s = direct(case('fund'), 'asset_projection')
        r, _, _ = prepare_advice(s)
        self.assertFalse(clauses(r.semantic_contract, 'projection_cashflow'))
        self.assertTrue(clauses(r.semantic_contract, 'projection_scope'))

    def test_verified_cashflow_requires_all_typed_fields(self):
        s = direct(case('fund'), 'asset_projection')
        inp = inputs_for(s, 'fund')
        inp.update(monthly_net_income_krw=2_900_000, monthly_living_expenses_krw=1_400_000,
                   monthly_debt_payment_krw=350_000)
        r, _, _ = prepare_advice(s)
        claim, = clauses(r.semantic_contract, 'projection_cashflow')
        self.assertEqual(claim.evidence_mode, 'observed')
        self.assertEqual({p for _, p in claim.input_proofs}, {'monthly_net_income_krw', 'monthly_living_expenses_krw', 'monthly_debt_payment_krw'})
        inp['monthly_net_income_krw'] = None
        r, _, _ = prepare_advice(s)
        self.assertFalse(clauses(r.semantic_contract, 'projection_cashflow'))

    def test_missing_refund_does_not_activate_refund_meaning(self):
        t = task('fund', 'fund')
        s = direct(state('자산 재배치 후 가용 현금을 알려 주세요.', [t], [calculation(t, 'calculate_scoped_reallocation',
                         {'horizon_months': 12}, [('remaining_cash_krw', 2_000_000, 'KRW')])]), 'budget_reallocation')
        r, _, _ = prepare_advice(s)
        self.assertFalse(clauses(r.semantic_contract, 'reallocation_refund_scope'))
        self.assertFalse(clauses(r.semantic_contract, 'asset_transfer'))

    def test_nested_plan_not_existing_contribution(self):
        s = direct(case('scenario'), 'budget_reallocation')
        for tid, amount in [('keep', 250_000), ('switch', 100_000)]:
            inputs_for(s, tid).update(existing_monthly_contribution_krw=0, savings=[{'position_id': 'fixture', 'start_month': 1,
                'terms': {'monthly_contribution_krw': amount, 'annual_rate_pct': '3', 'term_months': 12,
                          'interest_type': 'simple', 'contribution_timing': 'end'}}])
        r, cmp, _ = prepare_advice(s)
        rows = [i['context'] for i in r.input_conditions.values()]
        plan = [c for c in rows if c['field'] == 'new_savings_monthly_contribution_krw']
        self.assertEqual({(c['scenario_id'], c['value']) for c in plan}, {('keep', 250_000), ('switch', 100_000)})
        self.assertEqual({c['source_path'] for c in plan}, {'savings[0].terms.monthly_contribution_krw'})
        self.assertTrue(all(c['source_run_id'] and c['calculation_alias'] for c in plan))
        self.assertEqual({c['value'] for c in rows if c['field'] == 'existing_monthly_contribution_krw'}, {0})
        self.assertEqual(compile_contract(r, cmp, s), r.semantic_contract)
        self.assertTrue(clauses(r.semantic_contract, 'asset_transfer'))

    def test_housing_cash_is_primary_not_incidental_zero_debt(self):
        t = task('fund', 'fund')
        s = direct(state('주거비와 보증금, 남는 현금은 얼마인가요?', [t], [calculation(t, 'calculate_scoped_housing_cost',
                         {'horizon_months': 12}, [('housing_total_cost_krw', 1_200_000, 'KRW'),
                         ('locked_own_deposit_krw', 3_000_000, 'KRW'), ('remaining_cash_krw', 2_000_000, 'KRW'),
                         ('remaining_loan_principal_krw', 0, 'KRW')])]), 'housing_cost_comparison')
        r, _, _ = prepare_advice(s)
        self.assertIn(metric_key(r, 'remaining_cash_krw'), r.semantic_contract.primary)
        self.assertNotIn(metric_key(r, 'remaining_loan_principal_krw'), r.semantic_contract.primary)

    def test_false_user_source_suffix_is_rejected(self):
        r, _, _ = prepare_advice(case('fund'))
        key = next(k for k, i in r.input_conditions.items() if i['context']['source'] == 'calculation_input' and i['context']['role'] == 'period')
        with self.assertRaises(AdviceContractError):
            validate_input_usage(r, f'[[{key}:v]]은 사용자가 직접 제시한 조건입니다.', field='body')


class CompletionTests(TestCase):
    def net_state(self):
        t = task('fund', 'fund')
        return direct(state('순자산을 알려 주세요.', [t], [calculation(t, 'calculate_net_worth',
                      {'total_assets_krw': 5_000_000, 'total_debt_krw': 1_000_000}, [('total_assets_krw', 5_000_000, 'KRW'),
                      ('total_debt_krw', 1_000_000, 'KRW'), ('net_worth_krw', 4_000_000, 'KRW')])]), 'net_worth_calculation')

    def test_paraphrase_is_scoped_and_does_not_require_duplicate(self):
        s = self.net_state()
        r, _, _ = prepare_advice(s)
        key = metric_key(r, 'net_worth_krw')
        b = r.semantic_contract.blocks[0]
        c, = clauses(r.semantic_contract, 'net_worth_definition')
        draft = make_draft('순자산은 총자산에서 빚을 뺀 금액입니다. [[' + key + ']]', [key])
        ledger = DeliveryLedger(r, [ProseUnit(draft['sections'][0]['body'], (key,))])
        self.assertTrue(ledger.covered(b, c))
        self.assertFalse(DeliveryLedger(r, [ProseUnit('순자산은 총자산에서 빚을 빼지 않은 금액입니다.', (key,))]).covered(b, c))
        # Use the pre-existing real Output Guard integration helper.
        a, _, diag = prior_tests.SemanticContractTests().run_guarded(s, draft)
        self.assertNotIn('총자산에서 부채를 차감한 금액입니다.', prose(a))
        self.assertGreaterEqual(diag['semantic_contract']['delivery']['by_role']['interpretation']['already_present'], 1)

    def test_declaration_without_display_not_delivery(self):
        r, _, _ = prepare_advice(self.net_state())
        b = r.semantic_contract.blocks[0]
        c = next(c for c in b.clauses if c.role == 'conclusion')
        self.assertFalse(DeliveryLedger(r, [ProseUnit('계산을 확인했습니다.', tuple(c.refs))]).covered(b, c))

    def test_missing_explanation_still_rendered(self):
        s = self.net_state()
        r, _, _ = prepare_advice(s)
        k = metric_key(r, 'net_worth_krw')
        a, _, diag = prior_tests.SemanticContractTests().run_guarded(s, make_draft('[[' + k + ']]', [k]))
        self.assertIn('총자산에서 부채를 차감', prose(a))
        self.assertGreaterEqual(diag['semantic_contract']['delivery']['by_role']['interpretation']['server_rendered'], 1)

    def test_zero_difference_copula_only_removed(self):
        keys = ['D0001', 'D0002']
        raw = '[[D0001:v]]입니다. [[D0002]]이며\n검증된 기간을 비교합니다.'
        self.assertEqual(compact_reference_clauses(raw, keys, keys, fallback='동률'), '검증된 기간을 비교합니다.')
        for invalid in ('[[D9999]]입니다.', '[[D0001]]이며 미확인 수수료입니다.', '[[D0001]]과 500원입니다.'):
            self.assertEqual(compact_reference_clauses(invalid, keys, keys, fallback='동률'), invalid)

    def test_tied_comparison_structured_values_unchanged(self):
        s = case('scenario')
        switch, keep = s['agent_results']['switch']['data'], s['agent_results']['keep']['data']
        for m in switch['metrics']:
            m['value'] = keep['metrics'][0]['value']
            switch['calculations'][0]['data'][m['name']] = m['value']
        r, cmp, _ = prepare_advice(s)
        keys = sorted(zero_difference_keys(cmp))
        self.assertTrue(keys)
        body = '\n'.join('[[' + k + ']]입니다.' for k in keys)
        a, _, _ = prior_tests.SemanticContractTests().run_guarded(s, make_draft(body, keys))
        self.assertEqual(a['sections'][-1]['comparison'], deepcopy(cmp))
        self.assertNotIn('차이(신규 전환 - 기존 유지) 0원', prose(a))

    def test_verified_lookup_minimal_repair_does_not_copy_summary(self):
        spec = {'mode': 'facts', 'targets': [{'domain': 'policy', 'name': '가상 정책'}], 'fact_fields': ['application_method']}
        t = task('lookup', 'policy', spec=spec)
        ev = 'fixture:application_method'
        s = direct(state('신청 방법만 알려 주세요.', [t], [envelope(t, {'mode': 'facts', 'candidates': [],
                   'search_meta': {'outcome': 'found'}, 'facts': [{'fact_id': 'method', 'field': 'application_method',
                   'status': 'verified', 'source_kind': 'catalog', 'target_name': '가상 정책',
                   'value': '관할 기관 방문 신청', 'evidence_ref': ev}]}, [ev])]), 'policy_facts_lookup')
        r, _, _ = prepare_advice(s)
        draft = {'summary': '[[F0001]]', 'summary_refs': ['F0001'], 'sections': [], 'warnings': []}
        fixed = repair_empty_sections(r, draft, _summary_keys, _section_text)
        self.assertEqual(fixed['sections'][0]['refs'], ['F0001'])
        self.assertNotIn('[[F0001]]', fixed['sections'][0]['body'])
        a, _, _ = prior_tests.SemanticContractTests().run_guarded(s, draft)
        self.assertEqual(prose(a).count('관할 기관 방문 신청'), 1)
        self.assertTrue(any(ev in sec.get('evidence_refs', []) for sec in a['sections']))
