"""최고금리 순 정렬: 최고금리가 같으면 기본금리가 높은 상품이 앞선다."""

from agent.contracts.search_spec import normalize_spec
from agent.node_agents.search.engine import _eligibility
from agent.node_agents.search.neo4j_searcher import product_hit
from agent.node_agents.search.validation import candidate_order, filter_and_order, sort_for


AS_OF = "2026-10-31"
MAX_DESC = {"field": "max_rate", "direction": "desc"}
BASE_DESC = {"field": "base_rate", "direction": "desc"}


def _option(option_id, term, base, top):
    option = {"rate_option_id": option_id, "term_months": term,
              "max_rate": top, "max_rate_basis": "advertised_max_rate"}
    if base is not None:
        option.update(base_rate=base, base_rate_basis="advertised_base_rate")
    return option


def _deposit(product_id, *options):
    hit = product_hit({
        "id": product_id, "name": product_id, "kind": "deposit", "institution_id": "fixture-bank",
        "disclosure": {"disclosure_id": f"{product_id}:202610", "disclosure_month": "202610",
                       "disclosure_start_date": "2026-10-01", "disclosure_end_date": None,
                       "disclosure_end_date_status": "not_provided"},
        "options": list(options),
    }, AS_OF)
    hit["eligibility"] = _eligibility(hit, {})
    return hit


def _spec(sort, term=9):
    return normalize_spec("product", {
        "mode": "recommendations", "product_types": ["deposit"],
        "filters": [{"field": "term_months", "op": "eq", "value": term}], "sort": sort,
    })


def _order(hits, sort):
    ordered, unknown, excluded = filter_and_order(hits, _spec(sort), "product")
    return [h["source_id"] for h in ordered], unknown, excluded


def test_same_max_rate_puts_higher_base_rate_first():
    # 상품 ID 순이면 a-low가 먼저지만, 기본금리가 높은 z-high가 앞서야 한다.
    hits = [_deposit("a-low", _option("a-9", 9, 1.2, 3.7)),
            _deposit("z-high", _option("z-9", 9, 3.1, 3.7)),
            _deposit("m-mid", _option("m-9", 9, 2.4, 3.7))]
    assert _order(hits, [MAX_DESC])[0] == ["z-high", "m-mid", "a-low"]


def test_higher_max_rate_still_wins_over_higher_base_rate():
    hits = [_deposit("flat", _option("flat-9", 9, 3.3, 3.3)),
            _deposit("conditional", _option("cond-9", 9, 1.0, 5.2))]
    assert _order(hits, [MAX_DESC])[0] == ["conditional", "flat"]


def test_missing_base_rate_is_ranked_last_in_a_tie_not_excluded():
    hits = [_deposit("no-base", _option("nb-9", 9, None, 4.4)),
            _deposit("with-base", _option("wb-9", 9, 2.0, 4.4))]
    order, unknown, excluded = _order(hits, [MAX_DESC])
    assert order == ["with-base", "no-base"]
    assert unknown == 0 and excluded == 0


def test_option_choice_within_a_product_uses_the_same_tiebreak():
    # 옵션 ID 순이면 a-low-base가 먼저 뽑힌다. 기본금리가 높은 옵션이 선택돼야 한다.
    hit = _deposit("two-options", _option("a-low-base", 9, 1.5, 4.0), _option("z-high-base", 9, 2.5, 4.0))
    ordered, _, _ = filter_and_order([hit], _spec([MAX_DESC]), "product")
    assert ordered[0]["selected_rate_option_id"] == "z-high-base"


def test_tiebreak_only_extends_a_deposit_or_savings_max_rate_sort():
    assert sort_for({"sort": [MAX_DESC]}, "savings") == [MAX_DESC, BASE_DESC]
    assert sort_for({"sort": [BASE_DESC]}, "deposit") == [BASE_DESC]
    assert sort_for({"sort": [MAX_DESC, BASE_DESC]}, "deposit") == [MAX_DESC, BASE_DESC]
    loan = [{"field": "max_rate", "direction": "asc"}]
    assert sort_for({"sort": loan}, "loan") == loan
    assert sort_for({"sort": [MAX_DESC]}, "loan") == [MAX_DESC]


def test_explicit_base_rate_sort_is_unchanged():
    hits = [_deposit("base-high", _option("bh-9", 9, 3.4, 3.4)),
            _deposit("max-high", _option("mh-9", 9, 2.0, 6.0))]
    assert _order(hits, [BASE_DESC])[0] == ["base-high", "max-high"]


def test_merged_plan_order_uses_the_same_tiebreak():
    low, high = (_deposit(pid, _option(f"{pid}-9", 9, base, 3.9)) for pid, base in (("a-low", 1.1), ("z-high", 2.9)))
    for hit in (low, high):
        filter_and_order([hit], _spec([MAX_DESC]), "product")
        hit["product_type"] = "deposit"
    assert candidate_order(high, [MAX_DESC]) < candidate_order(low, [MAX_DESC])
