from agent.profile.contract_validation import (
    require_object,
    require_string,
    validate_keys,
)
from agent.profile.information_fields import (
    resolve_information_field,
)


class FallbackExtractionError(ValueError):
    """Invalid fallback extraction contract."""


ALLOWED_FALLBACK_FIELDS = frozenset({
    "basic_profile.age",
    "basic_profile.birth_date",
    "basic_profile.region_sido",
    "basic_profile.region_sigungu",
    "basic_profile.household_size",
    "basic_profile.employment_status",
    "basic_profile.has_regular_income",
    "basic_profile.owns_home",
    "basic_profile.marital_status",
    "financial_profile.monthly_net_income_krw",
    "financial_profile.annual_gross_income_krw",
    "financial_profile.monthly_living_expenses_krw",
    "financial_profile.reported_monthly_savings_capacity_krw",
    "financial_profile.total_assets_krw",
    "financial_profile.available_assets_krw",
    "financial_profile.total_debt_krw",
    "financial_profile.monthly_debt_payment_krw",
})

INCOME_FIELDS = frozenset({
    "financial_profile.monthly_net_income_krw",
    "financial_profile.annual_gross_income_krw",
})


def validate_fallback_field(field):
    require_string(field, "field")

    canonical = resolve_information_field(field)["field"]

    if canonical not in ALLOWED_FALLBACK_FIELDS:
        raise FallbackExtractionError(
            "Unsupported fallback field"
        )

    return canonical


def validate_fallback_candidate(candidate, *, user_text):
    require_object(candidate, "candidate")

    validate_keys(
        candidate,
        {"field", "raw_value", "quote"},
        set(),
        label="candidate",
    )

    field = validate_fallback_field(candidate["field"])

    value = candidate["raw_value"]

    if type(value) not in (str, int, bool):
        raise FallbackExtractionError(
            "Invalid raw value type"
        )

    if isinstance(value, str) and not value.strip():
        raise FallbackExtractionError(
            "Empty raw value"
        )

    quote = candidate["quote"]

    require_string(quote, "quote")

    if quote not in user_text:
        raise FallbackExtractionError(
            "Quote not found in user message"
        )

    return field


def candidate_key(candidate):
    return (
        validate_fallback_field(candidate["field"]),
        type(candidate["raw_value"]),
        candidate["raw_value"],
        candidate["quote"],
    )


def validate_fallback_request(request):
    require_object(request, "request")

    validate_keys(
        request,
        {
            "user_text",
            "allowed_fields",
            "existing_candidates",
            "unresolved_income_quotes",
        },
        set(),
        label="request",
    )

    user_text = request["user_text"]

    require_string(user_text, "user_text")

    allowed = request["allowed_fields"]
    existing = request["existing_candidates"]
    unresolved = request["unresolved_income_quotes"]

    if not isinstance(allowed, list):
        raise FallbackExtractionError(
            "Allowed fields must be a list"
        )

    canonical_fields = [
        validate_fallback_field(field)
        for field in allowed
    ]

    if len(canonical_fields) != len(set(canonical_fields)):
        raise FallbackExtractionError(
            "Duplicate allowed fields"
        )

    if not isinstance(existing, list):
        raise FallbackExtractionError(
            "Existing candidates must be a list"
        )

    for candidate in existing:
        validate_fallback_candidate(
            candidate,
            user_text=user_text,
        )

    if not isinstance(unresolved, list):
        raise FallbackExtractionError(
            "Unresolved income quotes must be a list"
        )

    for quote in unresolved:
        require_string(quote, "unresolved income quote")

        if quote not in user_text:
            raise FallbackExtractionError(
                "Unresolved quote not found"
            )


def validate_fallback_response(response, *, request):
    validate_fallback_request(request)

    require_object(response, "response")

    validate_keys(
        response,
        {"candidates"},
        set(),
        label="response",
    )

    candidates = response["candidates"]

    if not isinstance(candidates, list):
        raise FallbackExtractionError(
            "Candidates must be a list"
        )

    allowed = {
        validate_fallback_field(field)
        for field in request["allowed_fields"]
    }

    existing_keys = {
        candidate_key(candidate)
        for candidate in request["existing_candidates"]
    }

    seen = set()

    for candidate in candidates:
        field = validate_fallback_candidate(
            candidate,
            user_text=request["user_text"],
        )

        if field not in allowed:
            raise FallbackExtractionError(
                "Field not allowed in request"
            )

        key = candidate_key(candidate)

        if key in existing_keys:
            raise FallbackExtractionError(
                "Candidate already extracted"
            )

        if key in seen:
            raise FallbackExtractionError(
                "Duplicate fallback candidate"
            )

        seen.add(key)

        if (
            field in INCOME_FIELDS
            and request["unresolved_income_quotes"]
        ):
            raise FallbackExtractionError(
                "Unresolved income requires clarification"
            )
