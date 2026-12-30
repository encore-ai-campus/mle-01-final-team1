import pytest

from agent.profile.extraction_pipeline import run_extraction_pipeline
from tests.test_extraction_pipeline import classify_all


FIELDS = {
    'monthly_net_income_krw',
    'annual_gross_income_krw',
    'monthly_living_expenses_krw',
    'total_assets_krw',
    'total_debt_krw',
    'monthly_debt_payment_krw',
    'available_assets_krw',
    'reported_monthly_savings_capacity_krw',
}


@pytest.mark.parametrize('text, field, expected', [
    ('월 실수령액은 280만 원입니다.', 'monthly_net_income_krw', 2_800_000),
    ('세전 연소득은 4,000만 원입니다.', 'annual_gross_income_krw', 40_000_000),
    ('월 지출은 100만 원입니다.', 'monthly_living_expenses_krw', 1_000_000),
    ('보유 자산은 1,000만 원입니다.', 'total_assets_krw', 10_000_000),
    ('전체 자산은 1,000만 원입니다.', 'total_assets_krw', 10_000_000),
    ('전체 보유 자산은 1,000만 원입니다.', 'total_assets_krw', 10_000_000),
    ('부채는 1,000만 원입니다.', 'total_debt_krw', 10_000_000),
    ('월 부채 상환액은 30만 원입니다.', 'monthly_debt_payment_krw', 300_000),
    ('사용 가능 자산은 500만 원입니다.', 'available_assets_krw', 5_000_000),
    ('월 저축 가능액은 50만 원입니다.', 'reported_monthly_savings_capacity_krw', 500_000),
])
def test_ui_label_extracts_to_expected_field_and_has_verified_evidence(
    text, field, expected,
):
    result = run_extraction_pipeline(
        text,
        turn_id='ui-label-turn',
        classification_model=classify_all,
    )

    matches = [
        item for item in result['processed_information']
        if item['information']['field'] == f'financial_profile.{field}'
    ]

    assert len(matches) == 1
    assert matches[0]['information']['value'] == expected
    assert matches[0]['evidence']['status'] == 'verified'


def test_compound_financial_labels_keep_fields_separate():
    result = run_extraction_pipeline(
        '전체 보유 자산은 1,000만 원이고 사용 가능 자산은 500만 원이다. '
        '전체 부채는 1,000만 원이고 월 부채 상환액은 30만 원이다. '
        '월 지출은 100만 원이다. 월 실수령액은 280만 원이고 세전 연소득은 4,000만 원이다. '
        '월 저축 가능액은 50만 원이지만 이번 적금에는 월 30만 원을 넣고 싶다.',
        turn_id='compound-ui-label-turn',
        classification_model=classify_all,
    )

    values = {
        item['information']['field'].rsplit('.', 1)[1]: item['information']['value']
        for item in result['processed_information']
    }

    assert set(values) == FIELDS
    assert values['total_assets_krw'] == 10_000_000
    assert values['available_assets_krw'] == 5_000_000
    assert values['total_debt_krw'] == 10_000_000
    assert values['monthly_debt_payment_krw'] == 300_000
    assert values['monthly_living_expenses_krw'] == 1_000_000
    assert values['monthly_net_income_krw'] == 2_800_000
    assert values['annual_gross_income_krw'] == 40_000_000
    assert values['reported_monthly_savings_capacity_krw'] == 500_000
    assert all(
        item['evidence']['status'] == 'verified'
        for item in result['processed_information']
    )
