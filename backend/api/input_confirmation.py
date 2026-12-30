"""상담 실행 전 사용자 입력 정보를 확인하기 위한 로직.

상담 조건을 추출하고 확인용 데이터만 생성한다.
프로필 DB 저장이나 금융상품 검색은 수행하지 않는다.
"""
from __future__ import annotations

import re

from agent.consultation.context import extract_inputs
from agent.consultation.amounts import (
    MONEY,
    OTHER_OWNER,
    literal_clauses,
    parse_money,
    parse_monthly_savings_shorthand,
    unsafe_statement,
)
from agent.supervisor.tools.profile_fields import MAX_REPORTED_SAVINGS_CAPACITY, REPORTED_SAVINGS_CAPACITY


CONFIRMATION_FIELDS = (
    "region_sido",
    "region_sigungu",
    "age",
    "household_size",
    "employment_status",
    "company_type",
    "tenure_months",
    "monthly_net_income_krw",
    "annual_gross_income_krw",
    "reported_monthly_income_krw",
    "savings_purpose",
    "goal_amount_krw",
    "goal_term_months",
    "monthly_contribution_krw",
    REPORTED_SAVINGS_CAPACITY,
    "term_months",
    "initial_savings_krw",
)

LABELS = {
    "region_sido": "시·도",
    "region_sigungu": "시·군·구",
    "age": "나이",
    "household_size": "가구원 수",
    "employment_status": "직업",
    "company_type": "재직 기업",
    "tenure_months": "근속 기간",
    "monthly_net_income_krw": "세후 월급",
    "annual_gross_income_krw": "세전 연소득",
    "reported_monthly_income_krw": "월급 (세전·세후 미확인)",
    "savings_purpose": "저축 목적",
    "goal_amount_krw": "목표 금액",
    "goal_term_months": "목표 기간",
    "monthly_contribution_krw": "월 저축 예정액",
    REPORTED_SAVINGS_CAPACITY: "월 저축 가능액",
    "term_months": "저축 기간",
    "initial_savings_krw": "현재 저축액",
}

# Tenure/goal periods may combine years and months (1년 6개월), unlike task terms.
DURATION = r"\d+\s*년(?:\s*\d+\s*개월)?|\d+\s*개월"

_CAPACITY_SHORTHAND = re.compile(
    rf"(?:매달|매월|월)\s*(?P<money>{MONEY})\s*씩?\s*"
    r"저축할\s*수\s*있(?:어|어요|습니다|죠)"
)
_PROFILE_UPDATE_CUES = re.compile(
    r"올랐|내렸|바뀌|변경|수정|갱신|이제|현재|지금|새로"
)
_CONSULTATION_CUES = re.compile(
    r"추천|상품|적금|예금|상담|계산|비교|가입|금리|만기"
)

PERSONAL_FIELDS = {
    "region_sido",
    "age",
    "household_size",
    "employment_status",
    "company_type",
    "tenure_months",
    "monthly_net_income_krw",
    "reported_monthly_income_krw",
}

PLANNING_FIELDS = {
    "savings_purpose",
    "goal_amount_krw",
    "goal_term_months",
    "monthly_contribution_krw",
    "term_months",
    "initial_savings_krw",
}

# A DB column is not the same as a field supported by the chat approval API.
# Keep this allowlist explicit so intake cannot silently widen persistence.
PROFILE_DB_FIELDS = {
    "region_sido": "basic_profile.region_sido",
    "region_sigungu": "basic_profile.region_sigungu",
    "employment_status": "basic_profile.employment_status",
    "household_size": "basic_profile.household_size",
    "monthly_net_income_krw": "financial_profile.monthly_net_income_krw",
    "annual_gross_income_krw": "financial_profile.annual_gross_income_krw",
    REPORTED_SAVINGS_CAPACITY: f"financial_profile.{REPORTED_SAVINGS_CAPACITY}",
}

# These are scalar profile fields that the authenticated ProfileApprovalService
# can validate and persist from the explicit intake consent.  Planning values,
# age, and descriptive employment details remain consultation-only.
CHAT_APPROVAL_FIELDS = frozenset(PROFILE_DB_FIELDS)


def classify_confirmation_fields(fields: dict) -> dict:
    """Separate DB-shaped values from consultation-only values.

    ``approval_supported`` is intentionally narrower than ``db_field``.  A
    value may correspond to a real Profile column while still requiring the
    Profile screen because the chat approval endpoint does not support it.
    """
    profile_candidates = []
    consultation_only = []
    for key in CONFIRMATION_FIELDS:
        if key not in fields:
            continue
        db_path = PROFILE_DB_FIELDS.get(key)
        approval_supported = key in CHAT_APPROVAL_FIELDS
        if db_path:
            reason = (
                "기존 채팅 승인 API가 지원하는 소득 필드입니다."
                if approval_supported
                else "DB 필드는 있지만 현재 채팅 승인 API는 지원하지 않습니다."
            )
            profile_candidates.append({
                "field": key,
                "value": fields[key],
                "label": LABELS[key],
                "db_field": True,
                "db_path": db_path,
                "approval_supported": approval_supported,
                "reason": reason,
            })
        else:
            consultation_only.append({
                "field": key,
                "value": fields[key],
                "label": LABELS[key],
                "db_field": False,
                "db_path": None,
                "approval_supported": False,
                "reason": "이번 상담의 조건으로만 사용하며 프로필 자산으로 저장하지 않습니다.",
            })
    return {
        "profile_candidates": profile_candidates,
        "consultation_only": consultation_only,
        "save_consent_required": bool(profile_candidates),
    }


def _months(value: str) -> int | None:
    """3년, 1년 6개월 등을 개월로 변환."""
    years = re.search(r"(\d+)\s*년", value)
    months = re.search(r"(\d+)\s*개월", value)

    total = (
        (int(years.group(1)) * 12 if years else 0)
        + (int(months.group(1)) if months else 0)
    )

    return total if 0 < total <= 1200 else None


def _put(
    fields: dict,
    key: str,
    value,
) -> None:
    """이미 추출된 값은 유지한다."""
    if value is not None and key not in fields:
        fields[key] = value


def _capacity_shorthand(question: str) -> int | None:
    """Extract a self-reported recurring capacity, excluding unsafe clauses."""
    safe = literal_clauses(
        question,
        reject=lambda clause: re.search(
            OTHER_OWNER + r"|만약|이라면|라면|한다면|아니라|아닌데|말고",
            clause,
        ),
    )
    matches = [
        parse_money(match["money"])
        for match in _CAPACITY_SHORTHAND.finditer(safe)
    ]
    values = {value for value in matches if value is not None}
    return next(iter(values)) if len(values) == 1 else None


def _extract_additional(
    question: str,
    fields: dict,
) -> None:
    """기존 extract_inputs에서 부족한 상담 조건을 보완."""

    # 1. 직업
    job = re.search(
        r"직장인|회사원|대학생|대학원생|취업준비생|프리랜서|자영업자",
        question,
    )
    if job:
        _put(fields, "employment_status", job.group())

    # 2. 재직 기업 유형
    company = re.search(
        r"(중소기업|중견기업|대기업|공기업|공공기관)"
        r"(?:에|에서)?\s*(?:재직|근무|다니)",
        question,
    )
    if company:
        _put(fields, "company_type", company.group(1))

    # 3. 근속 기간
    tenure = re.search(
        rf"(?:취업한\s*지|입사한\s*지|근속기간(?:은|이)?)"
        rf"\s*(?P<duration>{DURATION})",
        question,
    )
    if tenure:
        _put(
            fields,
            "tenure_months",
            _months(tenure.group("duration")),
        )

    # 4. 세후 월급
    income = re.search(
        rf"(?:세후\s*(?:월급|월\s*소득)|월\s*실수령액)"
        rf"\s*(?:은|는|이|가)?\s*(?P<money>{MONEY})",
        question,
    )
    if income:
        _put(
            fields,
            "monthly_net_income_krw",
            parse_money(income.group("money")),
        )
    else:
        reported_income = re.search(
            rf"(?<!세후\s)(?:월급|월\s*소득)\s*(?:은|는|이|가)?\s*(?P<money>{MONEY})",
            question,
        )
        if reported_income:
            _put(fields, "reported_monthly_income_krw", parse_money(reported_income.group("money")))

    annual_income = re.search(
        rf"(?:세전\s*(?:연봉|연\s*소득)|연\s*세전\s*소득)"
        rf"\s*(?:은|는|이|가)?\s*(?P<money>{MONEY})",
        question,
    )
    if annual_income:
        _put(fields, "annual_gross_income_krw", parse_money(annual_income.group("money")))

    # Explicitly reported capacity; a product deposit plan stays consultation-only.
    capacity = re.search(
        rf"(?:월|매달|매월)\s*저축\s*가능\s*(?:액|금액)(?:은|는|이|가)?\s*(?P<money>{MONEY})"
        r"(?![\d,])(?!(?:\s*(?:이|이었|이었을)?라면|\s*이면|\s*일\s*경우))",
        question,
    )
    if capacity:
        _put(fields, REPORTED_SAVINGS_CAPACITY, parse_money(capacity.group("money")))

    shorthand_capacity = _capacity_shorthand(question)
    if shorthand_capacity is not None and REPORTED_SAVINGS_CAPACITY not in fields:
        _put(fields, REPORTED_SAVINGS_CAPACITY, shorthand_capacity)
        fields.pop("monthly_contribution_krw", None)

    # 5. 목표 시점: 3년 뒤, 24개월 후 등
    goal_term = re.search(
        rf"(?P<duration>{DURATION})\s*"
        rf"(?:뒤|후|안에|내에)",
        question,
    )
    if goal_term:
        _put(
            fields,
            "goal_term_months",
            _months(goal_term.group("duration")),
        )

    # 6. 목표 금액
    goal_amount = re.search(
        rf"(?P<money>{MONEY})"
        rf"\s*(?:을|를)?\s*"
        rf"(?:모으|모을|마련|저축|목표)",
        question,
    )
    if goal_amount:
        _put(
            fields,
            "goal_amount_krw",
            parse_money(goal_amount.group("money")),
        )

    # 7. 저축 목적
    purposes = {
        "자동차": "자동차 구매",
        "결혼": "결혼 자금 마련",
        "주택": "주택 마련",
        "독립": "독립 자금 마련",
        "여행": "여행 자금 마련",
        "유학": "유학 자금 마련",
        "비상금": "비상금 마련",
    }

    for keyword, label in purposes.items():
        if re.search(
            rf"{keyword}.*?"
            rf"(?:구매|마련|준비|위해|목표)",
            question,
        ):
            _put(fields, "savings_purpose", label)
            break

    # 8. 현재 모아둔 돈
    savings = re.search(
        rf"(?:현재|지금)?\s*"
        rf"(?:모아\s*둔|모아둔|모은)\s*"
        rf"(?:돈|금액|자금)?\s*"
        rf"(?:은|는|이|가)?\s*"
        rf"(?P<money>{MONEY})",
        question,
    )
    if savings:
        _put(
            fields,
            "initial_savings_krw",
            parse_money(savings.group("money")),
        )


def build_input_confirmation(
    question: str,
    turn_id: str,
    *,
    allow_savings_shorthand: bool = True,
) -> dict | None:
    """맞춤형 상담을 시작하기 전 입력 정보 확인 데이터 생성."""

    if not isinstance(question, str) or not question.strip():
        return None

    # 기존 추출 기능 재사용
    extracted = extract_inputs(question, turn_id)

    fields = {
        key: extracted[key]["value"]
        for key in CONFIRMATION_FIELDS
        if key in extracted
    }

    # 기존 추출기에서 다루지 않는 항목 보완
    _extract_additional(question, fields)
    if allow_savings_shorthand and parse_monthly_savings_shorthand(question):
        amount = fields["monthly_contribution_krw"]
        if amount <= MAX_REPORTED_SAVINGS_CAPACITY:
            fields[REPORTED_SAVINGS_CAPACITY] = amount
            fields.pop("monthly_contribution_krw")

    # 첫 상담에서는 추출된 항목이 없어도 확인 단계를 보여준다.
    # 표시 순서를 일정하게 유지
    ordered_fields = {
        key: fields[key]
        for key in CONFIRMATION_FIELDS
        if key in fields
    }

    classification = classify_confirmation_fields(ordered_fields)
    return {
        "type": "consultation_inputs",
        "original_question": question,
        "fields": ordered_fields,
        "labels": {
            key: LABELS[key]
            for key in ordered_fields
        },
        **classification,
        "confirmed": False,
    }


def is_profile_update_only(question: str) -> bool:
    """Recognize an actual profile change that has no consultation objective."""
    if not isinstance(question, str) or not question.strip():
        return False
    if unsafe_statement(
        question,
        OTHER_OWNER + r"|만약|이라면|라면|한다면|아니라|아닌데|말고",
        always=r"정정|취소",
    ):
        return False
    if _CONSULTATION_CUES.search(question) or not _PROFILE_UPDATE_CUES.search(question):
        return False
    confirmation = build_input_confirmation(question, "profile-update-detection")
    return bool(confirmation and confirmation.get("profile_candidates"))
