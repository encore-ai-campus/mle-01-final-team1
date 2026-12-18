from api.consultation_summary import build_consultation_summary


def summary(question):
    return {
        row["field"]: row["value"]
        for row in build_consultation_summary(
            question, "turn_test"
        )
    }


def test_full_consultation_summary():
    question = (
        "저는 서울 마포구에 거주하는 27세 직장인이고, "
        "세후 월급은 280만 원이에요. "
        "매달 50만 원씩 24개월 동안 저축할 수 있는 "
        "적금을 추천해 주세요."
    )

    assert summary(question) == {
        "age": 27,
        "region": "서울 마포구",
        "employment_status": "직장인",
        "monthly_net_income_krw": 2800000,
        "monthly_contribution_krw": 500000,
        "term_months": 24,
    }


def test_historical_question_has_no_summary():
    assert summary(
        "지난번에 추천받았던 적금 상품이 뭐였지?"
    ) == {}


def test_general_question_has_no_summary():
    assert summary("적금과 예금의 차이가 뭐야?") == {}


def test_savings_conditions():
    result = summary(
        "매달 50만 원씩 24개월 동안 저축할 적금을 추천해 줘."
    )

    assert result["monthly_contribution_krw"] == 500000
    assert result["term_months"] == 24


def test_empty_question():
    assert summary("") == {}


def test_summary_contains_display_fields_only():
    rows = build_consultation_summary(
        "세후 월급은 280만 원이에요.",
        "turn_test",
    )

    assert rows
    assert all(
        set(row) == {"field", "label", "value"}
        for row in rows
    )
