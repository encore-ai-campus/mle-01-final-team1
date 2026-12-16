import re
from datetime import date


NUMBER = r"\d[\d,]*(?:\.\d+)?"

UNIT = r"(?:[억천백십만원]+|살|세|명|인)"

QUANTITY = rf"{NUMBER}(?:\s*{UNIT})?"


ISO_DATE_PATTERN = re.compile(
    r"(?<![\d-])\d{4}-\d{2}-\d{2}(?![\d-])"
)


UNCERTAINTY_PATTERNS = (
    # Symbol-based ranges.
    re.compile(
        rf"{QUANTITY}\s*[~～\-–—]\s*{NUMBER}"
    ),

    # Natural-language ranges.
    re.compile(
        rf"{QUANTITY}\s*(?:에서|부터)\s*{NUMBER}"
    ),

    # Lower and upper bounds.
    re.compile(
        rf"{QUANTITY}\s*(?:이상|이하|초과|미만)"
    ),

    # Approximate quantities.
    re.compile(
        rf"{QUANTITY}\s*(?:정도|내외|가량|쯤|전후|안팎|대략)"
    ),

    # Approximate prefixes.
    re.compile(
        rf"(?:약|대략|대충|얼추)\s*{NUMBER}"
    ),

    # Broad numeric bands.
    re.compile(
        rf"{QUANTITY}\s*대(?![가-힣])"
    ),

    re.compile(
        rf"{QUANTITY}\s*대(?:예요|입니다|에요|이고|입니다만)"
    ),

    # Negative quantities.
    re.compile(
        rf"(?:마이너스|음수)\s*{NUMBER}"
    ),

    # Signed negative quantities.
    re.compile(
        rf"[-−－]\s*{NUMBER}"
    ),
)


def mask_iso_dates(text: str) -> str:
    """Mask valid ISO dates before numeric uncertainty checks."""

    def replace(match: re.Match) -> str:
        value = match.group()

        try:
            date.fromisoformat(value)
        except ValueError:
            return value

        return " " * len(value)

    return ISO_DATE_PATTERN.sub(replace, text)


def has_uncertain_numeric_expression(text: str) -> bool:
    """Detect numeric expressions unsuitable for exact facts."""

    if not isinstance(text, str):
        raise TypeError("text must be a string")

    checked_text = mask_iso_dates(text)

    return any(
        pattern.search(checked_text) is not None
        for pattern in UNCERTAINTY_PATTERNS
    )
