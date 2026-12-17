"""골든셋 생성 규칙(엑셀 행 → 평가 형식). 엑셀·DB 없이 정책·계산 규칙만 확인한다."""
import importlib.util
import json
import unittest
from pathlib import Path

from agent_test.common.schema import validate_pair

_PATH = Path(__file__).resolve().parents[2] / 'scripts' / 'import_golden_excel.py'
_spec = importlib.util.spec_from_file_location('import_golden_excel', _PATH)
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)


def policy_row(**over):
    row = {'test_id': 'Y-T', 'answer_status': 'match', 'question_type': 'list', 'question': ' 질문 ',
           'profile': '서울 노원구 / 21세 / 미혼 / 대학 재학', 'evaluation_as_of': '2026-11-30 00:00:00',
           'confirmed_ids_json': '["C1"]', 'needs_check_ids_json': '["N1", "C1"]', 'must_not_ids_json': '["M1"]',
           'neutral_ids_json': '["U1"]', 'target_policy_id': None, 'expected_eligibility': None,
           '금지(검수)': 'A / B', '결과(OK·수정·삭제)': 'OK', '메모': None, 'keyword(질문 주제)': None,
           '판정 근거': None, 'confirmed_names': None, 'needs_check(이유)': None, '재점검·검수 메모로 바뀐 판정': None}
    row.update(over)
    return row


def calc_row(formula, inputs, expected, question='질문'):
    return {'test_id': 'C-T', 'formula': formula, 'question': question, 'inputs_json': json.dumps(inputs),
            'expected_json': json.dumps(expected), 'source': None, '결과(OK·수정·삭제)': 'OK'}


class PolicyRuleTests(unittest.TestCase):
    def test_list_question_scores_judged_subset_only(self):
        q, a = gen.policy_case(policy_row(), 'v')
        self.assertEqual(a['expected']['relevant_ids'], ['C1', 'N1'])  # 확정이 확인 필요보다 우선
        self.assertEqual(a['expected']['eligibility_status'], {'C1': 'eligible', 'N1': 'needs_check'})
        self.assertEqual(a['expected']['optimal_ids'], ['C1'])
        self.assertEqual(a['expected']['excluded_ids'], ['M1'])
        self.assertEqual(a['evaluation']['judgment_scope'], 'judged_subset')
        self.assertFalse(a['evaluation']['relevance_set_complete'])
        self.assertEqual(a['forbidden'], ['A', 'B'])
        self.assertEqual(q['input']['search_spec'], {'mode': 'recommendations'})
        self.assertEqual(q['input']['profile_view']['basic_profile']['region_sido'], '서울특별시')
        validate_pair([q], [a], 'policy_agent')

    def test_ineligible_target_is_complete_and_not_relevant(self):
        q, a = gen.policy_case(policy_row(answer_status='eligibility', confirmed_ids_json=None,
                                          needs_check_ids_json=None, target_policy_id='T1',
                                          expected_eligibility='ineligible'), 'v')
        self.assertEqual(a['expected']['relevant_ids'], [])
        self.assertEqual(a['expected']['eligibility_status'], {'T1': 'ineligible'})
        self.assertTrue(a['evaluation']['relevance_set_complete'])
        self.assertNotIn('judgment_scope', a['evaluation'])
        self.assertEqual(q['input']['search_spec'], {})

    def test_no_match_expects_empty_outcome(self):
        _, a = gen.policy_case(policy_row(answer_status='no_match', confirmed_ids_json=None,
                                          needs_check_ids_json=None), 'v')
        self.assertEqual(a['expected']['expected_outcome'], 'no_match')
        self.assertTrue(a['evaluation']['relevance_set_complete'])

    def test_region_missing_profile_has_no_region(self):
        q, _ = gen.policy_case(policy_row(profile='지역 미기재 / 27세 / 재직자 / 연소득 3,200만 원'), 'v')
        view = q['input']['profile_view']
        self.assertEqual(view['basic_profile'], {'age': 27, 'employment_status': 'employed'})
        self.assertEqual(view['financial_profile'], {'annual_gross_income_krw': 32000000})

    def test_unknown_answer_status_is_rejected(self):
        with self.assertRaises(ValueError):
            gen.policy_case(policy_row(answer_status='typo'), 'v')


class CalculationRuleTests(unittest.TestCase):
    def test_savings_simple_maps_workbook_values_to_tool_paths(self):
        q, a = gen.calculation_case(calc_row('savings_simple', {'monthly_krw': 500000, 'months': 24, 'rate_pct': 5,
                                                                'rate_kind': 'base'},
                                             {'principal_krw': 12000000, 'pretax_interest_krw': 625000,
                                              'aftertax_interest_krw': 528750}))
        self.assertEqual(q['input']['request']['objective'],
                         '질문 계산 입력: monthly_krw=500000원, months=24개월, rate_pct=5%. 납입은 매월 초, '
                         '금액은 세전 기준, 세후는 이자소득세 15.4% 가정.')
        self.assertEqual(q['input']['replay_calls'][0]['arguments']['annual_rate_pct'], {'quote': '5%'})
        self.assertEqual([(v['path'], v['equals']) for v in a['expected']['values']],
                         [('principal_krw', 12000000), ('gross_interest_krw', 625000), ('net_interest_krw', 528750)])
        validate_pair([q], [a], 'fund_agent')

    def test_composite_derives_switch_terms_from_question_term(self):
        inputs = {'monthly_krw': 300000, 'paid_months': 12, 'contract_rate_pct': 4.2, 'et_rate_pct': 2.3,
                  'redeposit_rate_pct': 4.21, 'new_savings_rate_pct': 6.0}
        expected = {'keep_total_krw': 7515000, 'refund_krw': 3644850, 'redeposit_maturity_krw': 3798298,
                    'new_savings_maturity_krw': 3717000, 'switch_total_krw': 7515298,
                    'difference_switch_minus_keep_krw': 298}
        q, a = gen.calculation_case(calc_row('composite', inputs, expected, question='월 30만 원, 24개월 중 12개월 납입'))
        derived = {d['name']: d for d in a['expected']['derived_values']}
        self.assertEqual([t['principal_krw'] for t in derived['difference_switch_minus_keep_krw']['terms']],
                         [3644850, 3600000, 7200000])
        self.assertTrue(q['input']['request']['objective'].endswith('기존 적금 총 24개월, 남은 기간 12개월. 세전 단리 가정.'))

    def test_savings_cases_allow_principal_check_but_deposit_cases_do_not(self):
        savings = {'monthly_krw': 300000, 'months': 12, 'rate_pct': 3, 'rate_kind': 'base'}
        paid = {'principal_krw': 3600000, 'pretax_interest_krw': 58500, 'aftertax_interest_krw': 49491}
        _, a = gen.calculation_case(calc_row('savings_simple', savings, paid))
        self.assertEqual(a['expected']['required_tools'], ['calculate_savings_maturity'])
        self.assertEqual(a['expected']['allowed_tools'], ['calculate_savings_maturity', 'calculate_savings_principal'])
        _, a = gen.calculation_case(calc_row('early_termination_savings',
                                             {'monthly_krw': 300000, 'paid_months': 5, 'early_termination_rate_pct': 1.9},
                                             {'principal_krw': 1500000, 'interest_krw': 7125, 'refund_krw': 1507125}))
        self.assertIn('calculate_savings_principal', a['expected']['allowed_tools'])
        _, a = gen.calculation_case(calc_row('deposit_simple', {'principal_krw': 10000000, 'months': 12, 'rate_pct': 3},
                                             {'pretax_interest_krw': 300000, 'aftertax_interest_krw': 253800}))
        self.assertEqual(a['expected']['allowed_tools'], ['calculate_deposit_maturity'])

    def test_unknown_formula_is_rejected(self):
        with self.assertRaises(ValueError):
            gen.calculation_case(calc_row('mystery', {}, {}))


if __name__ == '__main__':
    unittest.main()
