from copy import deepcopy

import pytest

from agent.profile.scoped_consultation_adapter import (
    extract_scoped_consultation_information,
)


SAVING = "saving_recommendation"
DEPOSIT = "deposit_allocation"

SAVING_TEXT = "매달 50만원씩 24개월 적금 추천"
DEPOSIT_TEXT = "모아둔 돈 500만원은 12개월 예금"


def field(name, template):
    return {
        "field": name,
        "requirement": "required",
        "scope": {
            "scope_type": "task",
            "scope_id": template,
        },
    }


def objective(template, quote):
    return {
        "scope": f"template:{template}",
        "objective": template,
        "quote": quote,
        "constraints": [],
    }


def converted():
    return {
        "user_text": SAVING_TEXT + ". " + DEPOSIT_TEXT,
        "turn_id": "turn_01",
        "objectives": [
            objective(SAVING, SAVING_TEXT),
            objective(DEPOSIT, DEPOSIT_TEXT),
        ],
        "internal_request": {
            "information_requests": [
                field("monthly_contribution_krw", SAVING),
                field("term_months", SAVING),
                field("deposit_total_krw", DEPOSIT),
                field("term_months", DEPOSIT),
            ],
        },
    }


def extract(req=None):
    return extract_scoped_consultation_information(
        converted() if req is None else req
    )


def values(rows):
    return {
        (row["scope"]["scope_id"], row["field"]):
            row["value"]
        for row in rows
    }


def test_distinct_task_terms():
    result = values(extract())

    assert result[SAVING, "term_months"] == 24
    assert result[DEPOSIT, "term_months"] == 12


def test_distinct_task_amounts():
    result = values(extract())

    assert result[
        SAVING, "monthly_contribution_krw"
    ] == 500000

    assert result[
        DEPOSIT, "deposit_total_krw"
    ] == 5000000


def test_source_reference():
    result = extract()

    assert result
    assert all(
        row["source_ref"] == "turn_01"
        for row in result
    )


def test_original_quotes():
    req = converted()

    result = extract(req)

    assert result
    assert all(
        row["quote"] in req["user_text"]
        for row in result
    )


def test_fabricated_objective_quote():
    req = converted()
    req["objectives"][0]["quote"] = "36개월 적금"

    result = values(extract(req))

    assert (SAVING, "term_months") not in result


def test_overlapping_objectives():
    req = converted()

    req["objectives"][0]["quote"] = req["user_text"]
    req["objectives"][1]["quote"] = req["user_text"]

    assert extract(req) == []


def test_no_objectives():
    req = converted()
    req["objectives"] = []

    assert extract(req) == []


def test_previous_turn_quote_not_reused():
    req = converted()
    req["user_text"] = "네 맞아요"

    assert extract(req) == []


@pytest.mark.parametrize("suffix", [
    "가정해 주세요",
    "친구의 조건입니다",
    "24개월이 아니라 12개월",
    "약 50만원",
    "12~24개월",
    "12개월 이상",
])
def test_unsafe_context(suffix):
    req = converted()
    req["user_text"] += ". " + suffix

    assert extract(req) == []


def test_unrequested_field_excluded():
    req = converted()

    req["internal_request"]["information_requests"] = [
        field("term_months", SAVING)
    ]

    result = values(extract(req))

    assert result == {
        (SAVING, "term_months"): 24,
    }


def test_profile_field_not_extracted():
    req = converted()

    req["internal_request"]["information_requests"] = [
        {
            "field": "financial_profile.monthly_net_income_krw",
            "requirement": "required",
            "scope": {"scope_type": "global"},
        }
    ]

    assert extract(req) == []


def test_input_not_mutated():
    req = converted()
    original = deepcopy(req)

    extract(req)

    assert req == original


def test_open_term_keeps_stated_amount():
    req = converted()
    text = "매달 30만원씩 넣을 적금 추천. 가입 기간은 아직 정하지 못했어."
    req["user_text"] = text
    req["objectives"] = [objective(SAVING, text)]

    assert values(extract(req)) == {
        (SAVING, "monthly_contribution_krw"): 300000,
    }


@pytest.mark.parametrize("text", [
    # The sentence negates the stated value itself.
    "매달 30만원씩 24개월 적금 추천. 30만원으로 정하지 않았어.",
    "매달 30만원씩 24개월 적금 추천. 저축하지 못할 수도 있어.",
])
def test_negated_values_stay_blocked(text):
    req = converted()
    req["user_text"] = text
    req["objectives"] = [objective(SAVING, text)]

    assert extract(req) == []


def test_undecided_kind_is_never_filled():
    req = converted()
    text = "매달 30만원씩 24개월 적금 추천. 금액은 아직 정하지 못했어."
    req["user_text"] = text
    req["objectives"] = [objective(SAVING, text)]

    assert values(extract(req)) == {(SAVING, "term_months"): 24}
