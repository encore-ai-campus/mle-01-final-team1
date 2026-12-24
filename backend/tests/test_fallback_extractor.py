from copy import deepcopy
from unittest.mock import Mock

import pytest

from agent.profile.information_extraction import (
    extract_rule_information,
)
from agent.profile.fallback_extractor import (
    build_fallback_request,
    extract_fallback,
    supplement_extracted_information,
)


TURN_ID = "turn-001"

TEXT = "저는 26살이고 취업을 준비하고 있어요."


@pytest.fixture
def rule_result():
    return {
        "status": "completed",
        "information": [
            {
                "field": "basic_profile.age",
                "raw_value": 26,
                "quote": "26살",
                "method": "rule",
                "subject": "unknown",
                "context": "unknown",
                "assertion": "unknown",
                "turn_id": TURN_ID,
            }
        ],
        "unresolved_candidates": [],
    }


@pytest.fixture
def fallback_candidate():
    return {
        "field": "basic_profile.employment_status",
        "raw_value": "job_seeking",
        "quote": "취업을 준비하고 있어요",
    }


@pytest.fixture
def request_data(rule_result):
    return build_fallback_request(
        TEXT,
        rule_result,
        turn_id=TURN_ID,
    )


# 1. Request construction

def test_build_request(request_data):
    assert request_data["user_text"] == TEXT
    assert len(request_data["allowed_fields"]) == 17
    assert len(request_data["existing_candidates"]) == 1


def test_existing_candidate_metadata_removed(request_data):
    candidate = request_data["existing_candidates"][0]

    assert set(candidate) == {
        "field", "raw_value", "quote"
    }


def test_custom_allowed_fields(rule_result):
    request = build_fallback_request(
        TEXT,
        rule_result,
        turn_id=TURN_ID,
        allowed_fields=["age"],
    )

    assert request["allowed_fields"] == [
        "basic_profile.age"
    ]


def test_invalid_allowed_field(rule_result):
    with pytest.raises(ValueError):
        build_fallback_request(
            TEXT,
            rule_result,
            turn_id=TURN_ID,
            allowed_fields=["user_id"],
        )


def test_request_preserves_original(rule_result):
    original = deepcopy(rule_result)

    build_fallback_request(
        TEXT,
        rule_result,
        turn_id=TURN_ID,
    )

    assert rule_result == original


def test_wrong_turn_id(rule_result):
    with pytest.raises(ValueError):
        build_fallback_request(
            TEXT,
            rule_result,
            turn_id="wrong-turn",
        )


def test_unresolved_income_excluded():
    text = "월급 300만원입니다."

    result = extract_rule_information(
        text,
        turn_id=TURN_ID,
    )

    request = build_fallback_request(
        text,
        result,
        turn_id=TURN_ID,
    )

    assert request["unresolved_income_quotes"]

    assert (
        "financial_profile.monthly_net_income_krw"
        not in request["allowed_fields"]
    )

    assert (
        "financial_profile.annual_gross_income_krw"
        not in request["allowed_fields"]
    )


# 2. Model execution

def test_successful_extraction(
    request_data,
    fallback_candidate,
):
    model = Mock(return_value={
        "candidates": [fallback_candidate]
    })

    result = extract_fallback(request_data, model)

    assert result["status"] == "completed"
    assert result["candidates"] == [fallback_candidate]

    model.assert_called_once()


def test_empty_response(request_data):
    model = Mock(return_value={"candidates": []})

    result = extract_fallback(request_data, model)

    assert result == {
        "status": "completed",
        "candidates": [],
    }


def test_skip_without_allowed_fields(request_data):
    request_data["allowed_fields"] = []
    model = Mock()

    result = extract_fallback(request_data, model)

    assert result == {
        "status": "skipped",
        "candidates": [],
    }

    model.assert_not_called()


@pytest.mark.parametrize(
    "error",
    [
        RuntimeError("API error"),
        TimeoutError("timeout"),
        ValueError("invalid response"),
    ],
)
def test_model_failure(request_data, error):
    model = Mock(side_effect=error)

    result = extract_fallback(request_data, model)

    assert result == {
        "status": "failed",
        "candidates": [],
    }


@pytest.mark.parametrize(
    "response",
    [
        None,
        {},
        {"candidates": None},
        {"candidates": {}},
        {"candidates": [], "extra": True},
    ],
)
def test_invalid_model_response(request_data, response):
    model = Mock(return_value=response)

    result = extract_fallback(request_data, model)

    assert result["status"] == "failed"
    assert result["candidates"] == []


def test_model_cannot_mutate_request(request_data):
    original = deepcopy(request_data)

    def model(request):
        request["allowed_fields"].clear()
        request["existing_candidates"].clear()

        return {"candidates": []}

    extract_fallback(request_data, model)

    assert request_data == original


def test_invalid_quote_rejected(
    request_data,
    fallback_candidate,
):
    fallback_candidate["quote"] = "없는 원문"

    model = Mock(return_value={
        "candidates": [fallback_candidate]
    })

    result = extract_fallback(request_data, model)

    assert result["status"] == "failed"


# 3. Merge results

def test_merge_success(rule_result, fallback_candidate):
    model = Mock(return_value={
        "candidates": [fallback_candidate]
    })

    merged, fallback = supplement_extracted_information(
        TEXT,
        rule_result,
        turn_id=TURN_ID,
        model=model,
    )

    assert fallback["status"] == "completed"
    assert len(merged["information"]) == 2
    assert merged["information"][0] == rule_result["information"][0]

    added = merged["information"][1]

    assert added["field"] == fallback_candidate["field"]
    assert added["raw_value"] == "job_seeking"
    assert added["quote"] == fallback_candidate["quote"]


def test_server_assigned_metadata(
    rule_result,
    fallback_candidate,
):
    model = Mock(return_value={
        "candidates": [fallback_candidate]
    })

    merged, _ = supplement_extracted_information(
        TEXT,
        rule_result,
        turn_id=TURN_ID,
        model=model,
    )

    added = merged["information"][-1]

    assert added["method"] == "llm"
    assert added["subject"] == "unknown"
    assert added["context"] == "unknown"
    assert added["assertion"] == "unknown"
    assert added["turn_id"] == TURN_ID
    assert "scope" not in added


def test_merge_does_not_mutate_original(
    rule_result,
    fallback_candidate,
):
    original = deepcopy(rule_result)

    model = Mock(return_value={
        "candidates": [fallback_candidate]
    })

    supplement_extracted_information(
        TEXT,
        rule_result,
        turn_id=TURN_ID,
        model=model,
    )

    assert rule_result == original


def test_merge_preserves_rules_on_failure(rule_result):
    model = Mock(side_effect=RuntimeError("failure"))

    merged, fallback = supplement_extracted_information(
        TEXT,
        rule_result,
        turn_id=TURN_ID,
        model=model,
    )

    assert fallback["status"] == "failed"
    assert merged == rule_result
    assert merged is not rule_result


def test_merge_preserves_rules_on_skip(rule_result):
    model = Mock()

    merged, fallback = supplement_extracted_information(
        TEXT,
        rule_result,
        turn_id=TURN_ID,
        model=model,
        allowed_fields=[],
    )

    assert fallback["status"] == "skipped"
    assert merged == rule_result

    model.assert_not_called()


def test_duplicate_candidate_rejected(rule_result):
    model = Mock(return_value={
        "candidates": [
            {
                "field": "age",
                "raw_value": 26,
                "quote": "26살",
            }
        ]
    })

    merged, fallback = supplement_extracted_information(
        TEXT,
        rule_result,
        turn_id=TURN_ID,
        model=model,
    )

    assert fallback["status"] == "failed"
    assert merged == rule_result


def test_failed_rule_extraction_partial_recovery(
    fallback_candidate,
):
    failed = {
        "status": "failed",
        "information": [],
        "unresolved_candidates": [],
        "reason": "rule_failure",
    }

    model = Mock(return_value={
        "candidates": [fallback_candidate]
    })

    merged, fallback = supplement_extracted_information(
        TEXT,
        failed,
        turn_id=TURN_ID,
        model=model,
    )

    assert fallback["status"] == "completed"
    assert merged["status"] == "partial"
    assert merged["reason"] == "rule_extraction_failed"
    assert len(merged["information"]) == 1


def test_unresolved_income_preserved():
    text = "월급 300만원이고 이력서를 내며 일자리를 알아보고 있어요."

    result = extract_rule_information(
        text,
        turn_id=TURN_ID,
    )

    model = Mock(return_value={
        "candidates": [
            {
                "field": "basic_profile.employment_status",
                "raw_value": "job_seeking",
                "quote": "이력서를 내며 일자리를 알아보고 있어요",
            }
        ]
    })

    merged, fallback = supplement_extracted_information(
        text,
        result,
        turn_id=TURN_ID,
        model=model,
    )

    assert fallback["status"] == "completed"
    assert merged["status"] == "partial"

    assert (
        merged["unresolved_candidates"]
        == result["unresolved_candidates"]
    )


def test_merge_empty_response(rule_result):
    model = Mock(return_value={"candidates": []})

    merged, fallback = supplement_extracted_information(
        TEXT,
        rule_result,
        turn_id=TURN_ID,
        model=model,
    )

    assert fallback["status"] == "completed"
    assert merged == rule_result
