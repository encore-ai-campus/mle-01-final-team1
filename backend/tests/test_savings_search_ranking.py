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
