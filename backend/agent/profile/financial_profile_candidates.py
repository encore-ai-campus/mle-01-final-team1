import re
from typing import Any

from agent.consultation.amounts import MONEY, parse_money
from agent.profile.natural_language_facts import clause


# 1. 월 생활비
LIVING_EXPENSES_PATTERN = re.compile(
    rf"(?:월\s*생활비|한\s*달\s*생활비|월\s*지출|한\s*달\s*지출)"
    rf"\s*(?:은|는|이|가|:)?\s*"
    rf"(?P<amount>{MONEY})"
)


# 2. 월 저축 가능액
EXPLICIT_SAVINGS_CAPACITY = re.compile(
        rf"(?:매월|매달|월마다)\s*(?:실제로\s*)?"
        rf"저축(?:을)?\s*(?:할\s*수\s*있는|가능한)\s*(?:돈|금액)"
        rf"\s*(?:은|는|이|가|:)?\s*(?P<amount>{MONEY})"
        rf"(?=\s*(?:$|입니다|이에요|예요|이다|이고|이며|이야|[.!?]))"
    )

SAVINGS_CAPACITY_PATTERNS = (
    EXPLICIT_SAVINGS_CAPACITY,
    re.compile(
        rf"월\s*저축\s*가능\s*(?:금액|액)"
        rf"\s*(?:은|는|이|가|:)?\s*"
        rf"(?P<amount>{MONEY})"
    ),
    re.compile(
        rf"(?:매달|매월|월)\s*"
        rf"(?P<amount>{MONEY})"
        rf"\s*(?:씩|을|를|정도)?\s*"
        rf"저축할\s*수\s*있(?:어요|습니다|어)(?![가-힣])"
    ),
)


# 3. 총자산
TOTAL_ASSETS_PATTERN = re.compile(
    rf"(?:총\s*자산|전체\s*보유\s*자산|전체\s*자산|보유\s*자산)"
    rf"\s*(?:은|는|이|가|:)?\s*"
    rf"(?P<amount>{MONEY})"
)


# 4. 가용 자산
AVAILABLE_ASSETS_PATTERN = re.compile(
    rf"(?:가용\s*자산|사용\s*가능(?:한)?\s*자산|당장\s*사용할\s*수\s*있는\s*돈)"
    rf"\s*(?:은|는|이|가|:)?\s*"
    rf"(?P<amount>{MONEY})"
)


# 5. 총부채
TOTAL_DEBT_PATTERN = re.compile(
    rf"(?:총\s*부채|전체\s*부채|전체\s*빚|부채(?!\s*(?:상환|납부|갚)))"
    rf"\s*(?:은|는|이|가|:)?\s*"
    rf"(?P<amount>{MONEY})"
)


# 6. 월 부채 상환액
DEBT_PAYMENT_PATTERNS = (
    re.compile(
        rf"월\s*(?:부채|대출)\s*상환액"
        rf"\s*(?:은|는|이|가|:)?\s*"
        rf"(?P<amount>{MONEY})"
    ),
    re.compile(
        rf"(?:매달|매월|월)\s*"
        rf"(?:대출|부채)\s*상환에\s*"
        rf"(?P<amount>{MONEY})"
        rf"\s*(?:씩|을|를)?\s*"
        rf"내고\s*있(?:어요|습니다)"
    ),
)


FIELD_PATTERNS = {
    "financial_profile.monthly_living_expenses_krw": (
        LIVING_EXPENSES_PATTERN,
    ),
    "financial_profile.reported_monthly_savings_capacity_krw": (
        SAVINGS_CAPACITY_PATTERNS
    ),
    "financial_profile.total_assets_krw": (
        TOTAL_ASSETS_PATTERN,
    ),
    "financial_profile.available_assets_krw": (
        AVAILABLE_ASSETS_PATTERN,
    ),
    "financial_profile.total_debt_krw": (
        TOTAL_DEBT_PATTERN,
    ),
    "financial_profile.monthly_debt_payment_krw": (
        DEBT_PAYMENT_PATTERNS
    ),
}


def extract_financial_profile_candidates(
    text: str,
) -> list[dict[str, Any]]:
    """금융 프로필 후보를 추출한다.

    실제 사용자 정보인지 여부는 여기서 확정하지 않는다.
    """
    candidates = []

    for field, patterns in FIELD_PATTERNS.items():
        for pattern in patterns:
            for match in pattern.finditer(text):
                if pattern is EXPLICIT_SAVINGS_CAPACITY:
                    window = clause(text, match.start(), match.end())
                    if re.search(r"예전|과거|이전|지난|작년", window) and not re.search(r"현재|지금|요즘", window):
                        continue
                amount = parse_money(match["amount"])

                if amount is None:
                    continue

                candidates.append(
                    {
                        "field": field,
                        "raw_value": amount,
                        "quote": match.group(0),
                    }
                )

    return candidates
