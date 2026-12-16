import pytest

from agent.profile.basic_profile_candidates import (
    extract_basic_profile_candidates,
)


SIDO = "basic_profile.region_sido"
SIGUNGU = "basic_profile.region_sigungu"
HOUSEHOLD = "basic_profile.household_size"
BIRTH_DATE = "basic_profile.birth_date"
OWNS_HOME = "basic_profile.owns_home"
AGE = "age"


def values(text, field):
    return [
        item["raw_value"]
        for item in extract_basic_profile_candidates(text)
        if item["field"] == field
    ]


# 1. 시·도 및 시군구 추출
@pytest.mark.parametrize(
    "text, sido, sigungu",
    [
        ("서울 마포구에 살아요.", "서울", "마포구"),
        ("저는 서울 강남구에 살고 있어요.", "서울", "강남구"),
        ("경기도 수원시에 거주합니다.", "경기도", "수원시"),
        ("부산광역시 해운대구에 살아요.", "부산광역시", "해운대구"),
        ("제주특별자치도 제주시에 거주합니다.", "제주특별자치도", "제주시"),
    ],
)
def test_residence(text, sido, sigungu):
    assert values(text, SIDO) == [sido]
    assert values(text, SIGUNGU) == [sigungu]


# 2. 시·도만 명시한 경우
@pytest.mark.parametrize(
    "text, expected",
    [
        ("서울에 살아요.", "서울"),
        ("경기도에 거주합니다.", "경기도"),
        ("부산에 살고 있어요.", "부산"),
    ],
)
def test_sido_only(text, expected):
    assert values(text, SIDO) == [expected]
    assert values(text, SIGUNGU) == []


# 3. 시군구만 명시한 경우
@pytest.mark.parametrize(
    "text, expected",
    [
        ("마포구에 살아요.", "마포구"),
        ("영암군에 거주합니다.", "영암군"),
        ("수원시에 살고 있어요.", "수원시"),
    ],
)
def test_sigungu_only(text, expected):
    assert values(text, SIGUNGU) == [expected]
    assert values(text, SIDO) == []


# 4. 가구원 수 추출
@pytest.mark.parametrize(
    "text, expected",
    [
        ("1인 가구입니다.", 1),
        ("2인 가구예요.", 2),
        ("저희는 4인 가구입니다.", 4),
        ("26세 1인 가구입니다.", 1),
    ],
)
def test_household_size(text, expected):
    assert values(text, HOUSEHOLD) == [expected]


# 5. 나이 추출
@pytest.mark.parametrize(
    "text, expected",
    [
        ("26살입니다.", 26),
        ("만 26세입니다.", 26),
        ("저는 30살이에요.", 30),
        ("25세이고 직장인입니다.", 25),
        ("26살", 26),
        ("120세입니다.", 120),
        ("0세입니다.", 0),
    ],
)
def test_age(text, expected):
    assert values(text, AGE) == [expected]


# 6. 허용 범위를 벗어난 나이
@pytest.mark.parametrize(
    "text",
    [
        "121살입니다.",
        "999세입니다.",
        "1000살입니다.",
    ],
)
def test_invalid_age(text):
    assert values(text, AGE) == []


# 7. 생년월일 원문 추출
@pytest.mark.parametrize(
    "text, expected",
    [
        (
            "2000년 3월 15일생입니다.",
            "2000년 3월 15일",
        ),
        (
            "1998년 12월 1일 출생입니다.",
            "1998년 12월 1일",
        ),
        (
            "2001년 01월 05일생이에요.",
            "2001년 01월 05일",
        ),
    ],
)
def test_birth_date(text, expected):
    assert values(text, BIRTH_DATE) == [expected]


# 8. 나이로 생년월일을 추정하지 않는다.
def test_no_inferred_birth_date():
    assert values("26살입니다.", BIRTH_DATE) == []


# 9. 무주택 정보 추출
@pytest.mark.parametrize(
    "text",
    [
        "무주택자입니다.",
        "무주택이에요.",
        "집을 소유하고 있지 않아요.",
    ],
)
def test_no_home(text):
    assert values(text, OWNS_HOME) == [False]


# 10. 주택 소유 정보 추출
@pytest.mark.parametrize(
    "text",
    [
        "주택을 소유하고 있습니다.",
        "집을 소유하고 있어요.",
    ],
)
def test_owns_home(text):
    assert values(text, OWNS_HOME) == [True]


# 11. 복수 나이 후보를 보존한다.
def test_multiple_age_candidates():
    text = "저는 26살이고 친구는 28살이에요."

    assert values(text, AGE) == [26, 28]


# 12. 서로 다른 주택 소유 후보를 보존한다.
def test_multiple_home_candidates():
    text = (
        "저는 무주택자입니다. "
        "친구는 주택을 소유하고 있습니다."
    )

    assert values(text, OWNS_HOME) == [False, True]


# 13. 여러 프로필 정보를 동시에 추출한다.
def test_multiple_profile_fields():
    text = (
        "저는 서울 마포구에 살고 있어요. "
        "26살이고 1인 가구입니다. "
        "무주택자입니다."
    )

    assert values(text, SIDO) == ["서울"]
    assert values(text, SIGUNGU) == ["마포구"]
    assert values(text, AGE) == [26]
    assert values(text, HOUSEHOLD) == [1]
    assert values(text, OWNS_HOME) == [False]


# 14. 추출 근거는 실제 사용자 원문이어야 한다.
def test_original_quotes():
    text = (
        "저는 서울 마포구에 살아요. "
        "26살입니다. 무주택자입니다."
    )

    result = extract_basic_profile_candidates(text)

    assert result

    for item in result:
        assert item["quote"]
        assert item["quote"] in text


# 15. 후보 데이터 구조 검증
def test_candidate_structure():
    result = extract_basic_profile_candidates(
        "26살입니다."
    )

    assert len(result) == 1

    assert set(result[0]) == {
        "field",
        "raw_value",
        "quote",
    }


# 16. 프로필 정보가 없는 입력
@pytest.mark.parametrize(
    "text",
    [
        "",
        "안녕하세요.",
        "적금 추천해 주세요.",
        "매달 50만 원씩 저축하려고 해요.",
        "24개월 동안 저축할 계획입니다.",
        "세후 월급은 250만 원입니다.",
    ],
)
def test_no_profile_information(text):
    assert extract_basic_profile_candidates(text) == []

EMPLOYMENT = "basic_profile.employment_status"
REGULAR_INCOME = "basic_profile.has_regular_income"


# 17. 고용 상태 추출
@pytest.mark.parametrize(
    "text, expected",
    [
        ("직장인입니다.", "employed"),
        ("회사에 다니고 있어요.", "employed"),
        ("재직 중입니다.", "employed"),
        ("자영업자입니다.", "self_employed"),
        ("자영업을 하고 있어요.", "self_employed"),
        ("개인 사업을 하고 있습니다.", "self_employed"),
        ("대학생입니다.", "student"),
        ("대학원생이에요.", "student"),
        ("학생입니다.", "student"),
        ("취업 준비생입니다.", "job_seeking"),
        ("취업 준비 중이에요.", "job_seeking"),
        ("취업을 준비하고 있어요.", "job_seeking"),
        ("무직입니다.", "unemployed"),
        ("현재 직장이 없어요.", "unemployed"),
    ],
)
def test_employment_status(text, expected):
    assert values(text, EMPLOYMENT) == [expected]


# 18. 정기 소득 있음
@pytest.mark.parametrize(
    "text",
    [
        "정기적인 소득이 있어요.",
        "정기적 소득이 있습니다.",
        "고정적인 소득이 있어요.",
        "일정한 소득이 있습니다.",
    ],
)
def test_regular_income(text):
    assert values(text, REGULAR_INCOME) == [True]


# 19. 정기 소득 없음
@pytest.mark.parametrize(
    "text",
    [
        "정기적인 소득이 없어요.",
        "고정적인 소득이 없습니다.",
        "일정한 소득이 없어요.",
        "소득이 불규칙해요.",
        "소득이 불규칙합니다.",
    ],
)
def test_no_regular_income(text):
    assert values(text, REGULAR_INCOME) == [False]


# 20. 고용 상태로 정기 소득 여부를 추론하지 않는다.
@pytest.mark.parametrize(
    "text",
    [
        "직장인입니다.",
        "자영업자입니다.",
        "학생입니다.",
        "무직입니다.",
        "취업 준비 중이에요.",
    ],
)
def test_no_inferred_regular_income(text):
    assert values(text, REGULAR_INCOME) == []


# 21. 정기 소득 여부로 고용 상태를 추론하지 않는다.
@pytest.mark.parametrize(
    "text",
    [
        "정기적인 소득이 있어요.",
        "정기적인 소득이 없어요.",
        "소득이 불규칙해요.",
    ],
)
def test_no_inferred_employment(text):
    assert values(text, EMPLOYMENT) == []


# 22. 불명확한 고용 상태를 임의로 분류하지 않는다.
@pytest.mark.parametrize(
    "text",
    [
        "프리랜서입니다.",
        "아르바이트를 하고 있어요.",
        "계약직으로 일하고 있어요.",
    ],
)
def test_ambiguous_employment(text):
    assert values(text, EMPLOYMENT) == []


# 23. 복수 고용 상태 후보 보존
def test_multiple_employment_candidates():
    text = "저는 직장인입니다. 친구는 대학생입니다."

    assert values(text, EMPLOYMENT) == [
        "employed",
        "student",
    ]


# 24. 상충하는 정기 소득 후보 보존
def test_multiple_regular_income_candidates():
    text = (
        "저는 정기적인 소득이 있어요. "
        "친구는 정기적인 소득이 없어요."
    )

    assert values(text, REGULAR_INCOME) == [True, False]


# 25. 복합 프로필 정보 추출
def test_employment_with_other_profile_fields():
    text = (
        "저는 서울 마포구에 살아요. "
        "26살이고 1인 가구입니다. "
        "직장인이고 정기적인 소득이 있어요. "
        "무주택자입니다."
    )

    assert values(text, SIDO) == ["서울"]
    assert values(text, SIGUNGU) == ["마포구"]
    assert values(text, AGE) == [26]
    assert values(text, HOUSEHOLD) == [1]
    assert values(text, EMPLOYMENT) == ["employed"]
    assert values(text, REGULAR_INCOME) == [True]
    assert values(text, OWNS_HOME) == [False]


# 26. 원문 근거 보존
def test_employment_original_quotes():
    text = (
        "회사에 다니고 있어요. "
        "정기적인 소득이 있습니다."
    )

    result = extract_basic_profile_candidates(text)

    assert len(result) == 2

    for item in result:
        assert item["quote"]
        assert item["quote"] in text


# 27. 기존 프로필 스키마와 호환되는 값인지 검증
def test_employment_schema_compatibility():
    from agent.supervisor.tools.profile_fields import (
        validate_profile,
    )

    for status in (
        "employed",
        "self_employed",
        "student",
        "job_seeking",
        "unemployed",
    ):
        validate_profile(
            "basic_profile",
            {"employment_status": status},
        )

MARITAL = "basic_profile.marital_status"


# 28. 혼인 상태 추출
@pytest.mark.parametrize(
    "text, expected",
    [
        ("저는 미혼입니다.", "single"),
        ("미혼이에요.", "single"),
        ("미혼이고 직장인입니다.", "single"),
        ("미혼이며 무주택자입니다.", "single"),
        ("저는 기혼입니다.", "married"),
        ("기혼이에요.", "married"),
        ("결혼했어요.", "married"),
        ("결혼했습니다.", "married"),
        ("결혼한 상태입니다.", "married"),
        ("결혼한 상태예요.", "married"),
    ],
)
def test_marital_status_candidates(text, expected):
    assert values(text, MARITAL) == [expected]


# 29. 혼인 상태를 임의로 추론하지 않는다.
@pytest.mark.parametrize(
    "text",
    [
        "혼자 살고 있어요.",
        "1인 가구입니다.",
        "결혼할 예정입니다.",
        "결혼을 고민하고 있어요.",
        "이혼했습니다.",
        "배우자와 사별했습니다.",
        "신혼부부 지원 정책을 알려주세요.",
    ],
)
def test_marital_status_no_inference(text):
    assert values(text, MARITAL) == []


# 30. 복수 혼인 상태 후보 보존
def test_multiple_marital_status_candidates():
    text = "저는 미혼입니다. 친구는 기혼입니다."

    assert values(text, MARITAL) == [
        "single",
        "married",
    ]


# 31. 복합 프로필 정보 추출
def test_marital_status_with_other_profile_fields():
    text = "26살이고 1인 가구입니다. 미혼이고 직장인입니다."

    assert values(text, AGE) == [26]
    assert values(text, HOUSEHOLD) == [1]
    assert values(text, MARITAL) == ["single"]
    assert values(text, EMPLOYMENT) == ["employed"]


# 32. 원문 근거 보존
def test_marital_status_original_quote():
    text = "저는 미혼입니다."

    candidates = extract_basic_profile_candidates(text)

    marital_candidates = [
        candidate
        for candidate in candidates
        if candidate["field"] == MARITAL
    ]

    assert len(marital_candidates) == 1
    assert marital_candidates[0]["raw_value"] == "single"
    assert marital_candidates[0]["quote"] == "미혼입니다"
    assert marital_candidates[0]["quote"] in text