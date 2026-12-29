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


# Consultation only. Preserve offsets and the stricter persistence policy.
_CONSULT_QUANTITY = rf"{NUMBER}(?:\s*(?:개\s*월|년|달|%|{UNIT}))?"
_CHANGE = re.compile(rf"{_CONSULT_QUANTITY}\s*에서\s*{_CONSULT_QUANTITY}\s*(?:으로|로)\s*(?:바꿨|바꾸|바꿈|변경|수정|정정|줄였|늘렸)(?!지|하지|하지는)")
_CONSULT_PATTERNS = {
    "choice": re.compile(rf"{_CONSULT_QUANTITY}\s*(?:또는|혹은|아니면|이나|나|~|～|에서|부터|[-–—])\s*{_CONSULT_QUANTITY}"),
    "limit": re.compile(rf"(?:최소|최대|적어도)\s*{_CONSULT_QUANTITY}"),
    "qualifier": re.compile(rf"{_CONSULT_QUANTITY}\s*(?:이상|이하|초과|미만|이내|정도|가량|쯤|내외|전후|안팎|대략)"),
    "approximate": re.compile(rf"(?:약|대략|대충|얼추|마이너스|음수|[-−－])\s*{_CONSULT_QUANTITY}"),
}


def uncertain_spans(text, *, review_changes=False):
    """Yield source intervals, allowing explicit changes only for role review."""
    checked = mask_iso_dates(text)
    changes = [m.span() for m in _CHANGE.finditer(checked)] if review_changes else []
    patterns = [*_CONSULT_PATTERNS.items(), *(("uncertain", p) for p in UNCERTAINTY_PATTERNS)]
    for kind, pattern in patterns:
        for match in pattern.finditer(checked):
            if not any(a <= match.start() and match.end() <= b for a, b in changes):
                yield match.start(), match.end(), kind


def has_uncertain_numeric_expression(text: str) -> bool:
    """Detect numeric expressions unsuitable for exact facts."""

    if not isinstance(text, str):
        raise TypeError("text must be a string")

    checked_text = mask_iso_dates(text)

    return any(
        pattern.search(checked_text) is not None
        for pattern in UNCERTAINTY_PATTERNS
    )
