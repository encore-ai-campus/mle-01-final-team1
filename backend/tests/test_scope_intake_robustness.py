"""Reported-contract intake must not drop a stated holding over unrelated wording.

Pure parsing; no LLM, database or network. Phrasings deliberately differ from
the E2E golden questions so the rules, not a sentence, are under test.
"""
import unittest

from agent.consultation.amounts import EARLY_RATE_IN_SOURCE
from agent.consultation.scope import derived_comparison_inputs, extract_registry

HOLDING = ('지금 하늘 적금에 매달 20만 원씩 10개월째 납입하고 있어요. '
           '원래 2년짜리고 약정금리는 연 3.5%예요. ')


def holding_fields(text):
    registry = extract_registry(text, 'turn_a')
    holding = registry.get('reported_holding') or {}
    return {key: registry['facts'][ref]['value'] for key, ref in (holding.get('fields') or {}).items()}


class UnknownIsNotCorrection(unittest.TestCase):
    def test_admitting_an_unknown_keeps_the_holding(self):
        for tail in ('해지 환급금은 아직 확인하지 못했어요.', '정확한 우대조건은 기억하지 못해요.',
                     '해지하면 받을 금액은 아직 모르겠어요.', '환급액은 확인 안 했어요.',
                     '우대금리 충족 여부는 아직 확인 못 했어요.'):
            with self.subTest(tail=tail):
                fields = holding_fields(HOLDING + tail)
                self.assertEqual(fields['monthly_contribution_krw'], 200000)
                self.assertEqual(fields['elapsed_months'], 10)
                self.assertEqual(fields['annual_rate_pct'], 3.5)

    def test_negation_beside_a_figure_still_withholds(self):
        for tail in ('사실 20만 원이 아니라 25만 원이에요.', '5만 원은 납입하지 않았어요.',
                     '10개월째가 아니라 8개월째예요.', '앗 제가 잘못 말했어요, 매달 25만 원이에요.',
                     '정정할게요. 약정금리는 연 3.1%예요.', '방금 적은 금리가 틀렸어요. 연 3.1%예요.'):
            with self.subTest(tail=tail):
                self.assertEqual(extract_registry(HOLDING + tail, 'turn_a'), {})


class QualifiedExitRate(unittest.TestCase):
    def rates(self, text):
        return [m['rate'] for m in EARLY_RATE_IN_SOURCE.finditer(text)]

    def test_short_qualifier_before_the_rate(self):
        self.assertEqual(self.rates('중도해지 이율은 참고용으로 연 1.8%로 잡아 주세요'), ['1.8%'])
        self.assertEqual(self.rates('해지 금리 임의로 2%'), ['2%'])
        self.assertEqual(self.rates('중도해지 이율은 연 2.3%'), ['2.3%'])

    def test_qualifier_cannot_reach_another_rate(self):
        self.assertEqual(self.rates('중도해지하면 손해가 크고 금리 4%'), [])
        self.assertEqual(self.rates('중도해지 이율은 모르겠고 약정금리는 4%'), [])

    def test_contract_rate_survives_a_qualified_exit_rate(self):
        fields = holding_fields(HOLDING + '중도해지 이율은 참고용으로 연 1.8%를 가정해 주세요. '
                                          '해지 환급금은 아직 확인하지 못했어요.')
        self.assertEqual(fields['annual_rate_pct'], 3.5)
        registry = extract_registry(HOLDING + '중도해지 이율은 참고용으로 연 1.8%를 가정해 주세요.', 'turn_a')
        self.assertEqual(registry['facts']['comparison:assumed_early_termination_rate_pct']['value'], 1.8)


class IncomeDoesNotHidePaidPrincipal(unittest.TestCase):
    KEEP_AND_ADD = ('지금 하늘 적금에 매달 20만 원씩 10개월째 납입하고 있어요. 2년짜리 계약이고 그대로 유지하고 싶어요. '
                    '추가로 매달 15만 원을 더 저축할 수 있는데 상품을 추천해 주세요.')

    def derived(self, text):
        state = {'consultation_context': {'scoped_registry': extract_registry(text, 'turn_a')}}
        return derived_comparison_inputs(state, text)

    def test_labelled_income_is_not_another_principal(self):
        for prefix in ('연봉은 3,600만 원이에요. ', '월급은 대략 250만 원이고 ', '월평균 보수는 280만 원이에요. '):
            with self.subTest(prefix=prefix):
                self.assertEqual(self.derived(prefix + self.KEEP_AND_ADD)['contract_principal_krw']['value'], 2000000)

    def test_unlabelled_or_saved_amount_still_withholds(self):
        for prefix in ('지금까지 모은 돈은 180만 원이에요. ', '통장에 500만 원이 있어요. '):
            with self.subTest(prefix=prefix):
                self.assertEqual(self.derived(prefix + self.KEEP_AND_ADD), {})


if __name__ == '__main__':
    unittest.main()
