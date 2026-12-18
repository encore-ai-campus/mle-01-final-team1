"""Contract regression tests for structured savings recommendations."""

from agent.node_agents.search.engine import _eligibility
from agent.node_agents.search.neo4j_searcher import product_hit
from agent.node_agents.search.validation import filter_and_order
from agent.contracts.search_spec import normalize_spec


AS_OF = "2026-10-31"


def _rate(option_id, term, base_rate):
    return {
        "rate_option_id": option_id,
        "term_months": term,
        "base_rate": base_rate,
        "base_rate_basis": "advertised_base_rate",
    }


def _savings(product_id, rates, *, end_date=None):
    hit = product_hit({
        "id": product_id,
        "name": product_id,
        "kind": "savings",
        "institution_id": "fixture-bank",
        "disclosure": {
            "disclosure_id": f"{product_id}:202610",
            "disclosure_month": "202610",
            "disclosure_start_date": "2026-10-01",
            "disclosure_end_date": end_date,
            "disclosure_end_date_status": "present" if end_date else "not_provided",
        },
        "options": rates,
    }, AS_OF)
    hit["eligibility"] = _eligibility(hit, {})
    return hit


def _spec(*filters):
    return normalize_spec("product", {
        "mode": "recommendations",
        "product_types": ["savings"],
        "filters": [{"field": "term_months", "op": "eq", "value": 12}, *filters],
        "sort": [{"field": "base_rate", "direction": "desc"}],
    })


def test_savings_term_and_rate_must_match_the_same_option():
    split = _savings("split", [_rate("split-12", 12, 3.0), _rate("split-24", 24, 5.0)])
    match = _savings("match", [_rate("match-24", 24, 6.0), _rate("match-12", 12, 4.0)])
    spec = _spec({"field": "base_rate", "op": "gte", "value": 4.0})

    ordered, unknown, excluded = filter_and_order([split, match], spec, "product")

    (hit,) = ordered
    (option,) = hit["key_attributes"]["rate_options"]
    assert unknown == 0 and excluded == 1
    assert hit["source_id"] == "match"
    assert hit["selected_rate_option_id"] == option["rate_option_id"] == "match-12"
    assert option["term_months"]["value"] == 12
    assert option["base_rate"]["value"] == 4.0


def test_savings_ties_are_deterministic_by_product_and_option_id():
    z = _savings("product-z", [_rate("z-12", 12, 4.0)])
    a = _savings("product-a", [_rate("a-12-s", 12, 4.0), _rate("a-12-f", 12, 4.0)])

    ordered, unknown, excluded = filter_and_order([z, a], _spec(), "product")

    assert [hit["source_id"] for hit in ordered] == ["product-a", "product-z"]
    assert ordered[0]["selected_rate_option_id"] == "a-12-f"
    assert unknown == 0 and excluded == 0


def test_savings_missing_end_date_is_unknown_and_expired_products_are_excluded():
    unknown = _savings("unknown", [_rate("unknown-12", 12, 4.0)])
    expired = _savings("expired", [_rate("expired-12", 12, 5.0)], end_date="2026-10-30")

    ordered, unknown_count, excluded = filter_and_order([expired, unknown], _spec(), "product")

    (hit,) = ordered
    assert hit["source_id"] == "unknown"
    assert hit["availability"] == hit["key_attributes"]["disclosure_status"] == "unknown"
    assert hit["eligibility"]["status"] == "needs_check"
    assert unknown_count == 0 and excluded == 1


def test_savings_missing_base_rate_is_unknown_when_required():
    unverified = _savings("unverified", [_rate("unverified-12", 12, None)])
    too_low = _savings("too-low", [_rate("too-low-12", 12, 3.0)])
    spec = _spec({"field": "base_rate", "op": "gte", "value": 4.0})

    ordered, unknown, excluded = filter_and_order([unverified, too_low], spec, "product")

    assert ordered == []
    assert (unknown, excluded) == (1, 1)


def test_unlisted_minimum_amount_is_a_condition_to_confirm_not_an_exclusion():
    # 라이브: "500만 원으로" 질문에 계획이 `min_subscription_amount_krw lte 5000000`을 넣었다.
    # 최소 가입금액을 싣지 않은 상품(대부분)이 검증 불가로 빠져 최고 금리 상품이 사라졌다.
    # 공시된 더 큰 최소 금액만 제외하고, 미공시는 확인할 조건으로 남긴다.
    unlisted = _savings("unlisted", [_rate("unlisted-12", 12, 5.0)])
    small = _savings("small", [_rate("small-12", 12, 4.0)])
    small["key_attributes"]["min_subscription_amount_krw"] = {"value": 1_000_000, "unit": "KRW"}
    large = _savings("large", [_rate("large-12", 12, 6.0)])
    large["key_attributes"]["min_subscription_amount_krw"] = {"value": 10_000_000, "unit": "KRW"}
    spec = _spec({"field": "min_subscription_amount_krw", "op": "lte", "value": 5_000_000})

    ordered, unknown, excluded = filter_and_order([unlisted, small, large], spec, "product")

    assert [hit["source_id"] for hit in ordered] == ["unlisted", "small"]
    assert ordered[0]["_unverified_limits"] == ["min_subscription_amount_krw"]
    assert "_unverified_limits" not in ordered[1]
    assert unknown == 0 and excluded == 1


def test_minimum_amount_in_the_other_direction_still_fails_closed():
    # `gte`는 "최소 금액이 X 이상"이라는 다른 조건이라 미공시를 확인 조건으로 바꾸지 않는다.
    unlisted = _savings("unlisted", [_rate("unlisted-12", 12, 5.0)])
    spec = _spec({"field": "min_subscription_amount_krw", "op": "gte", "value": 5_000_000})

    ordered, unknown, _ = filter_and_order([unlisted], spec, "product")

    assert ordered == [] and unknown == 1
