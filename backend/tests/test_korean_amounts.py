"""All intake paths read the same quote as the same value (shared parser)."""
import re
import unittest

import agent.consultation.context as consultation_context
import agent.consultation.scope as consultation_scope
from agent.consultation.amounts import DURATION, MONEY, parse_money, parse_months
from agent.supervisor.context import intake


class KoreanAmountTests(unittest.TestCase):
    def test_values(self):
        cases = {'1억 5천만 원':150_000_000, '1.5억원':150_000_000, '300만 원':3_000_000,
                 '2,500,000원':2_500_000, '1억5천원':100_005_000, '0.5만원':5_000,
                 '3천5백만원':None, '10,00만원':None, '1,0억원':None, '0.5원':None, '300만':None}
        for quote, value in cases.items():
            with self.subTest(quote=quote):
                self.assertEqual(parse_money(quote), value)
        self.assertEqual([parse_months(x) for x in ('12개월', '2년', '6달', '0개월', '51년')], [12, 24, 6, None, None])

    def test_compound_amount_is_never_split(self):
        text = '매달 1억 5천만 원 저축 가능'
        self.assertEqual([m.group() for m in re.finditer(MONEY, text)], ['1억 5천만 원'])
        self.assertEqual([m.group() for m in re.finditer(DURATION, '1.12개월')], [])

    def test_followup_requires_whole_exact_evidence(self):
        from agent.consultation.clarification import validate_model_quotes

        field = 'monthly_contribution_krw'
        ref = ('q1', field)

        def read(text, quote):
            row = {'question_id': 'q1', 'field': field, 'quote': quote}
            return validate_model_quotes({'answers': [row]}, text, {ref})

        for text, quote in [('3천5백만원', '5백만원'), ('1억 5천만원', '5천만원'),
                            ('- 30만원', '30만원'), ('격주로 통장에 10만원씩', '10만원'),
                            ('월 20~30만원', '30만원'), ('월 약 20만원', '20만원')]:
            self.assertEqual(read(text, quote), {})
        self.assertEqual(read('월 20만원, 기간은 3년 이상', '20만원'), {ref: (200000, '20만원')})
        self.assertEqual(read('적금에 매 달 20 만 원씩', '20만원'), {ref: (200000, '20 만 원')})
        self.assertEqual(read('20 만 원과 20만 원', '20만원'), {})
        self.assertEqual(read('월 2 0 만 원', '20만원'), {})
        self.assertEqual(read('격 주로 20 만 원', '20만원'), {})

    def test_every_intake_path_shares_the_parser(self):
        for module, money, months in ((intake, 'money', 'months'),
                                      (consultation_context, 'parse_money', 'parse_duration'),
                                      (consultation_scope, '_money', '_months')):
            with self.subTest(module=module.__name__):
                self.assertIs(getattr(module, money), parse_money)
                self.assertIs(getattr(module, months), parse_months)
                self.assertIs(module.MONEY, MONEY)


if __name__ == '__main__':
    unittest.main()
