"""A calculation convention is not a hypothetical contract. Pure parsing; no LLM, DB or network.

Phrasings, products and figures deliberately differ from the E2E golden questions.
"""
import unittest
from types import SimpleNamespace

from agent.consultation.amounts import without_exit_assumption
from agent.consultation.scope import extract_registry
from agent.supervisor.engine.nodes.template_gate import direct_decision
from agent.supervisor.services.contract_intake import extract_report, prepare_contract_context

HOLDING = ('지금 새싹 정기적금에 매달 25만 원씩 8개월 동안 납입해서 원금 200만 원을 모았어요. '
           '원래 16개월짜리 적금이고 약정금리는 연 3.8%였어요. '
           '계속 유지하는 게 나을까요, 아니면 중도해지하고 다른 적금으로 옮기는 게 나을까요? ')
HORIZON = '앞으로 8개월 뒤 총자산 기준으로 비교해 주세요.'


class Budget:
    def can_work(self, **kwargs): return False
    def note(self, *args, **kwargs): pass


def intake(text):
    source = {'turn_id': 'turn_a', 'phase': 'planning', 'financial_profile': {'holdings': []},
              'consultation_context': {'scoped_registry': extract_registry(text, 'turn_a')}}
    supervisor = SimpleNamespace(budget=Budget(), max_tool_calls=4, ports=SimpleNamespace(get_profile_fields=None))
    result = prepare_contract_context(supervisor, {'source': source, 'observations': []}, latest_text_fn=lambda s: text)
    if result['records']:
        source['consultation_context']['reported_contracts_v2'] = result
    return source, result['records']


class ExitRateObjectParticle(unittest.TestCase):
    def test_exit_rate_with_object_particle_is_masked(self):
        for sentence in ('중도해지 이율은 연 1.9%를 가정해 주세요.', '해지 금리는 예시로 연 2%을 가정할게요.',
                         '중도해지 이율은 연 1.5%로 가정해 주세요.'):
            with self.subTest(sentence=sentence):
                self.assertNotIn('가정', without_exit_assumption(sentence))

    def test_assumed_holding_is_not_masked(self):
        text = '새싹 정기적금에 가입했다고 가정해 주세요.'
        self.assertEqual(without_exit_assumption(text), text)


class PaymentDayConvention(unittest.TestCase):
    def test_figure_free_timing_convention_is_masked(self):
        for sentence in ('새 적금도 가입일에 첫 납입을 하고 매달 같은 날짜에 납입한다고 가정해 주세요.',
                         '신규 적금은 매월 같은 날 입금하는 것으로 가정할게요.',
                         '갈아탈 적금도 월초에 적립한다고 가정합니다.'):
            with self.subTest(sentence=sentence):
                self.assertNotIn('가정', without_exit_assumption(sentence))

    def test_timing_with_a_figure_is_not_masked(self):
        text = '새 적금은 매달 같은 날 40만 원 납입한다고 가정해 주세요.'
        self.assertEqual(without_exit_assumption(text), text)


class ReportSurvivesCalculationAssumptions(unittest.TestCase):
    TAILS = ('중도해지 이율은 계산용으로 연 1.9%를 가정해 주세요. 해지 환급금은 아직 확인하지 못했어요. '
             '새 적금도 가입일에 첫 납입하고 매달 같은 날 납입한다고 가정해 주세요. ',
             '해지 이율은 연 2.1%를 가정할게요. 실제 환급액은 아직 모르겠어요. '
             '신규 적금은 매월 같은 날 입금하는 것으로 가정해 주세요. ')

    def test_report_and_contract_switch_plan(self):
        for tail in self.TAILS:
            with self.subTest(tail=tail):
                text = HOLDING + tail + HORIZON
                report = extract_report(text, 'turn_a')
                self.assertEqual(report['reported_name'], '새싹 정기적금')
                self.assertEqual(report['fields']['monthly_contribution_krw']['value'], 250000)
                self.assertEqual(report['fields']['annual_rate_pct']['value'], 3.8)
                source, records = intake(text)
                self.assertEqual(len(records), 1)
                why = []
                decision = direct_decision('contract_switch', text, source, why=why)
                self.assertEqual(why, [])
                tasks = {t['task_id'] for t in decision['execution_plan']['tasks']}
                self.assertTrue({'intake__template_keep', 'intake__template_switch'} <= tasks)

    def test_hypothetical_contract_still_has_no_report(self):
        for text in ('만약 새싹 정기적금에 매달 25만 원씩 넣었다고 가정하면 지금 원금은 얼마인가요?',
                     HOLDING + '새 적금은 매달 같은 날 40만 원 납입한다고 가정해 주세요.'):
            with self.subTest(text=text):
                self.assertIsNone(extract_report(text, 'turn_a'))


if __name__ == '__main__':
    unittest.main()
