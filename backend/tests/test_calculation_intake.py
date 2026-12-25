"""Calculation templates bind the stated amount and period; pure parsing only.

Phrasings differ from the E2E golden questions on purpose.
"""
import pytest

from agent.supervisor.context.intake import extract


def values(text, template_id):
    return {k: v['value'] for k, v in extract(text, template_id).items()}


@pytest.mark.parametrize('template_id', ['product_based_calculation', 'simple_calculation'])
def test_stated_amount_and_period_are_bound(template_id):
    got = values('한빛 자유적금에 매월 30만 원씩 18개월 넣으면 실제 금리로 만기금이 얼마야?', template_id)
    assert got['calculation_amount_krw'] == 300000 and got['term_months'] == 18
    got = values('하늘 정기예금에 예치금 1,000만 원을 1년 넣으면 이자가 얼마예요?', template_id)
    assert got['calculation_amount_krw'] == 10000000 and got['term_months'] == 12


def test_product_calculation_ignores_a_stated_rate():
    # The product's disclosed rate options are the only rate source.
    got = values('하늘 적금에 월 30만원씩 2년 저축하면 연 3%로 얼마야?', 'product_based_calculation')
    assert got == {'calculation_amount_krw': 300000, 'term_months': 24}
    assert values('월 30만원씩 2년 저축하면 연 3% 단리로 얼마야?', 'simple_calculation')['calculation_rate_pct'] == 3.0


@pytest.mark.parametrize('template_id', ['product_based_calculation', 'simple_calculation'])
def test_two_periods_or_amounts_stay_unbound(template_id):
    assert 'term_months' not in values('하늘 적금에 월 20만 원씩 6개월 넣다가 1년 더 넣으면 얼마야?', template_id)
    assert 'calculation_amount_krw' not in values(
        '하늘 적금에 월 20만 원 넣을지 월 30만 원 넣을지 고민인데 2년이면 이자가 얼마야?', template_id)
