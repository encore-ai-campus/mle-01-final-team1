import re
from typing import Any

from agent.profile.explicit_profile_facts import extract_explicit_households, NEGATED_EMPLOYMENT

from agent.profile.natural_language_facts import (
    JOB_SEEKING, extract_current_residences, extract_korean_ages,
)

from agent.consultation.context import (
    _RESIDENCE,
    _DISTRICT_ONLY,
)

HOUSEHOLD_PATTERN = re.compile(
    r"(?<![\d.,])(?P<v>[1-9]\d?)\s*인\s*가구"
    r"\s*(?:입니다|이에요|예요|이고|이며|에\s*해당)"
)

EMPLOYMENT_PATTERNS = {
    "employed": re.compile(
        r"직장인(?:입니다|이에요|이고|이며|이야)(?![가-힣])"
        r"|회사에\s*다니고\s*있(?:어요|습니다)"
        r"|재직\s*중(?:입니다|이에요)"
    ),
    "self_employed": re.compile(
        r"자영업자(?:입니다|예요|이고|이며)"
        r"|자영업을\s*하고\s*있(?:어요|습니다)"
        r"|개인\s*사업을\s*하고\s*있(?:어요|습니다)"
    ),
    "student": re.compile(
        r"(?<![가-힣])(?:대학생|대학원생|학생)"
        r"(?:입니다|이에요|이고|이며)"
    ),
    "job_seeking": re.compile(
        r"취업\s*준비생(?:입니다|이에요)"
        r"|취업\s*준비\s*중(?:입니다|이에요)"
        r"|취업을\s*준비하고\s*있(?:어요|습니다)"
    ),
    "unemployed": re.compile(
        r"무직(?:입니다|이에요|이고|이며)"
        r"|현재\s*직장이\s*없(?:어요|습니다)"
    ),
}


REGULAR_INCOME_PATTERN = re.compile(
    r"(?:정기적(?:인)?|고정적인|일정한)\s*소득"
    r"\s*(?:은|는|이|가)?\s*있(?:어요|습니다)"
)


NO_REGULAR_INCOME_PATTERN = re.compile(
    r"(?:정기적(?:인)?|고정적인|일정한)\s*소득"
    r"\s*(?:은|는|이|가)?\s*없(?:어요|습니다)"
    r"|소득이\s*불규칙(?:합니다|해요)"
)

AGE_PATTERN = re.compile(
    r"(?<!\d)(?:만\s*)?(?P<v>\d{1,3})"
    r"\s*(?:살|세)(?![\d가-힣])"
    r"|(?<!\d)(?:만\s*)?(?P<age>\d{1,3})"
    r"\s*(?:살|세)(?=입니다|이에요|예요|이고|이며|인)"
)

BIRTH_DATE_PATTERN = re.compile(
    r"(?<!\d)"
    r"(?P<v>\d{4}\s*년\s*\d{1,2}\s*월\s*\d{1,2}\s*일)"
    r"\s*(?:생|출생)"
)

HOMELESS_PATTERN = re.compile(
    r"무주택(?:자)?\s*(?:입니다|이에요|예요|이고|이며)"
    r"|집(?:은|을)?\s*소유하고\s*있지\s*않"
)

HOMEOWNER_PATTERN = re.compile(
    r"(?:주택|집)(?:을|를)?\s*소유하고\s*있"
    r"(?:어요|습니다)"
)

MARITAL_STATUS_PATTERNS = {
    "single": re.compile(
        r"미혼(?:입니다|이에요|이고|이며)"
    ),
    "married": re.compile(
        r"기혼(?:입니다|이에요|이고|이며)"
        r"|결혼했(?:어요|습니다)"
        r"|결혼한\s*상태(?:입니다|예요)"
    ),
}


def extract_basic_profile_candidates(
    text: str,
) -> list[dict[str, Any]]:
    """기본 프로필 후보를 추출한다.

    실제 사용자 정보인지 여부는 여기서 확정하지 않는다.
    """

    candidates = []

    def add(field, value, quote):
        candidates.append({
            "field": field,
            "raw_value": value,
            "quote": quote,
        })

    # 1. 거주 지역
    residence_matches = list(_RESIDENCE.finditer(text))

    for match in residence_matches:
        add(
            "basic_profile.region_sido",
            match["sido"],
            match.group(0).strip(),
        )

        if match["sigungu"]:
            add(
                "basic_profile.region_sigungu",
                match["sigungu"],
                match.group(0).strip(),
            )

    # 시·도가 명시되지 않은 경우 시군구만 추출
    for match in extract_current_residences(text):
        if any(old.start() <= match.start() < old.end() for old in residence_matches):
            continue
        add("basic_profile.region_sido", match["sido"], match.group(0))
        if match["sigungu"]:
            add("basic_profile.region_sigungu", match["sigungu"], match.group(0))

    if not residence_matches:
        for match in _DISTRICT_ONLY.finditer(text):
            add(
                "basic_profile.region_sigungu",
                match["sigungu"],
                match.group(0).strip(),
            )

    # 2. 가구원 수
    for match in HOUSEHOLD_PATTERN.finditer(text):
        add(
            "basic_profile.household_size",
            int(match["v"]),
            match.group(0).strip(),
        )

    # 3. 나이
    for candidate in extract_explicit_households(text):
        add(candidate["field"], candidate["raw_value"], candidate["quote"])

    for match in AGE_PATTERN.finditer(text):
        age = int(match["v"] or match["age"])

        if 0 <= age <= 120:
            add(
                "age",
                age,
                match.group(0),
            )

    # 4. 생년월일
    for candidate in extract_korean_ages(text):
        add(candidate["field"], candidate["raw_value"], candidate["quote"])

    for match in BIRTH_DATE_PATTERN.finditer(text):
        add(
            "basic_profile.birth_date",
            match["v"],
            match.group(0),
        )

    # 5. 무주택 여부
    for match in HOMELESS_PATTERN.finditer(text):
        add(
            "basic_profile.owns_home",
            False,
            match.group(0),
        )

    # 6. 주택 소유 여부
    for match in HOMEOWNER_PATTERN.finditer(text):
        add(
            "basic_profile.owns_home",
            True,
            match.group(0),
        )

    # 7. 고용 상태
    for status, pattern in EMPLOYMENT_PATTERNS.items():
        for match in pattern.finditer(text):
            add(
                "basic_profile.employment_status",
                status,
                match.group(0),
            )

    # 8. 정기 소득 있음
    for match in NEGATED_EMPLOYMENT.finditer(text):
        add("basic_profile.employment_status", "employed", match.group(0))

    for match in JOB_SEEKING.finditer(text):
        if not any(item["field"] == "basic_profile.employment_status"
                   and item["raw_value"] == "job_seeking"
                   and item["quote"] in match.group(0) for item in candidates):
            add("basic_profile.employment_status", "job_seeking", match.group(0))

    for match in REGULAR_INCOME_PATTERN.finditer(text):
        add(
            "basic_profile.has_regular_income",
            True,
            match.group(0),
        )

    # 9. 정기 소득 없음
    for match in NO_REGULAR_INCOME_PATTERN.finditer(text):
        add(
            "basic_profile.has_regular_income",
            False,
            match.group(0),
        )
        
    # 10. 혼인 상태
    for status, pattern in MARITAL_STATUS_PATTERNS.items():
        for match in pattern.finditer(text):
            add(
                "basic_profile.marital_status",
                status,
                match.group(0),
            )

    return candidates
