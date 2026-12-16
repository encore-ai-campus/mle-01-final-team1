from copy import deepcopy

import pytest

from agent.profile.extraction_validation import (
    validate_extracted_information,
    validate_extraction_result,
)


USER_TEXT = "저는 세후 월급이 250만 원이에요."
TURN_ID = "turn_001"


def make_information(**overrides):
    information = {
        "field": "financial_profile.monthly_net_income_krw",
        "raw_value": "250만 원",
        "quote": "세후 월급이 250만 원",
        "method": "rule",
        "subject": "self",
        "context": "actual",
        "assertion": "statement",
        "turn_id": TURN_ID,
    }

    information.update(overrides)
    return information


def validate(information):
    validate_extracted_information(
        information,
        user_text=USER_TEXT,
        turn_id=TURN_ID,
    )


def validate_result(result):
    validate_extraction_result(
        result,
        user_text=USER_TEXT,
        turn_id=TURN_ID,
    )


# 1. 정상적인 추출 정보
def test_valid_information():
    validate(make_information())


# 2. 허용된 정보 추출 방식
@pytest.mark.parametrize("method", ["rule", "llm"])
def test_valid_method(method):
    validate(make_information(method=method))


# 3. 허용된 정보 주체
@pytest.mark.parametrize(
    "subject",
    ["self", "other", "unknown"],
)
def test_valid_subject(subject):
    validate(make_information(subject=subject))


# 4. 허용된 정보 성격
@pytest.mark.parametrize(
    "context",
    ["actual", "consultation", "hypothetical", "unknown"],
)
def test_valid_context(context):
    validate(make_information(context=context))


# 5. 허용된 진술 유형
@pytest.mark.parametrize(
    "assertion",
    [
        "statement",
        "correction",
        "negation",
        "question",
        "unknown",
    ],
)
def test_valid_assertion(assertion):
    validate(make_information(assertion=assertion))


# 6. 잘못된 분류 값 거부
@pytest.mark.parametrize(
    "field, value",
    [
        ("method", "manual"),
        ("subject", "friend"),
        ("context", "permanent"),
        ("assertion", "confirmed"),
        ("method", None),
        ("subject", []),
    ],
)
def test_invalid_classification(field, value):
    with pytest.raises(ValueError):
        validate(make_information(**{field: value}))


# 7. 지원하지 않는 정보 필드 거부
def test_unknown_information_field():
    with pytest.raises(ValueError):
        validate(make_information(field="unknown_field"))


# 8. 추출 값 누락 또는 공백 거부
@pytest.mark.parametrize("value", [None, "", "   "])
def test_invalid_raw_value(value):
    with pytest.raises(ValueError):
        validate(make_information(raw_value=value))


# 9. 0과 False는 유효한 추출 값
@pytest.mark.parametrize("value", [0, False])
def test_zero_and_false_allowed(value):
    validate(make_information(raw_value=value))


# 10. 실제 원문에 없는 근거 거부
def test_fabricated_quote():
    with pytest.raises(ValueError):
        validate(
            make_information(
                quote="세후 월급이 500만 원"
            )
        )


# 11. 빈 추출 근거 거부
@pytest.mark.parametrize("quote", ["", "   ", None])
def test_invalid_quote(quote):
    with pytest.raises(ValueError):
        validate(make_information(quote=quote))


# 12. 이전 발화의 추출 결과 거부
def test_turn_id_mismatch():
    with pytest.raises(ValueError):
        validate(make_information(turn_id="turn_000"))


# 13. 필수 필드 누락 거부
@pytest.mark.parametrize(
    "field",
    [
        "field",
        "raw_value",
        "quote",
        "method",
        "subject",
        "context",
        "assertion",
        "turn_id",
    ],
)
def test_missing_required_field(field):
    information = make_information()
    information.pop(field)

    with pytest.raises(ValueError):
        validate(information)


# 14. 정의되지 않은 필드 거부
def test_unexpected_field():
    with pytest.raises(ValueError):
        validate(make_information(confidence=0.99))


# 15. 정상적인 Scope 허용
@pytest.mark.parametrize(
    "scope",
    [
        {"scope_type": "global"},
        {
            "scope_type": "consultation",
            "scope_id": "consultation_001",
        },
        {
            "scope_type": "scenario",
            "scope_id": "scenario_001",
        },
        {
            "scope_type": "task",
            "scope_id": "task_001",
        },
    ],
)
def test_valid_scope(scope):
    validate(make_information(scope=scope))


# 16. 잘못된 Scope 거부
@pytest.mark.parametrize(
    "scope",
    [
        {"scope_type": "unknown"},
        {"scope_type": "scenario"},
        {
            "scope_type": "global",
            "scope_id": "unexpected",
        },
        {
            "scope_type": "task",
            "scope_id": "",
        },
        None,
    ],
)
def test_invalid_scope(scope):
    with pytest.raises(ValueError):
        validate(make_information(scope=scope))


# 17. 정상적인 전체 추출 결과
def test_completed_extraction():
    validate_result({
        "status": "completed",
        "information": [make_information()],
    })


# 18. 추출할 정보가 없는 경우
def test_empty_completed_extraction():
    validate_result({
        "status": "completed",
        "information": [],
    })


# 19. 일부 정보만 추출한 경우
def test_partial_extraction():
    validate_result({
        "status": "partial",
        "information": [make_information()],
        "reason": "some_information_unresolved",
    })


# 20. 정상적인 추출 실패 결과
def test_failed_extraction():
    validate_result({
        "status": "failed",
        "information": [],
        "reason": "extraction_failed",
    })


# 21. 실패 상태에 정보가 포함된 경우 거부
def test_failed_extraction_with_information():
    with pytest.raises(ValueError):
        validate_result({
            "status": "failed",
            "information": [make_information()],
        })


# 22. 잘못된 전체 결과 상태 거부
def test_invalid_result_status():
    with pytest.raises(ValueError):
        validate_result({
            "status": "success",
            "information": [],
        })


# 23. 잘못된 정보 목록 형식 거부
@pytest.mark.parametrize(
    "information",
    [None, {}, "invalid", 100],
)
def test_invalid_information_list(information):
    with pytest.raises(ValueError):
        validate_result({
            "status": "completed",
            "information": information,
        })


# 24. 목록 내부의 잘못된 정보 거부
def test_invalid_item_in_result():
    with pytest.raises(ValueError):
        validate_result({
            "status": "completed",
            "information": [
                make_information(),
                make_information(quote="존재하지 않는 근거"),
            ],
        })


# 25. 원본 데이터 변경 방지
def test_original_data_not_modified():
    information = make_information(
        scope={"scope_type": "global"}
    )

    original = deepcopy(information)

    validate(information)

    assert information == original


# 26. 잘못된 사용자 원문 거부
@pytest.mark.parametrize("user_text", [None, "", "   "])
def test_invalid_user_text(user_text):
    with pytest.raises(ValueError):
        validate_extracted_information(
            make_information(),
            user_text=user_text,
            turn_id=TURN_ID,
        )


# 27. 잘못된 발화 ID 거부
@pytest.mark.parametrize("turn_id", [None, "", "   "])
def test_invalid_turn_id(turn_id):
    with pytest.raises(ValueError):
        validate_extracted_information(
            make_information(),
            user_text=USER_TEXT,
            turn_id=turn_id,
        )