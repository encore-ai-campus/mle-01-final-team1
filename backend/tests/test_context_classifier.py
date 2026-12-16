from copy import deepcopy
from unittest.mock import Mock

import pytest

from agent.profile.information_extraction import (
    extract_rule_information,
)
from agent.profile.context_classifier import (
    build_classification_request,
    classify_context,
    classify_extracted_information,
)


TURN_ID = "turn-001"


@pytest.fixture
def user_text():
    return "저는 26살이고 친구는 28살입니다."


@pytest.fixture
def extraction(user_text):
    return extract_rule_information(
        user_text,
        turn_id=TURN_ID,
    )


@pytest.fixture
def valid_response():
    return {
        "classifications": [
            {
                "candidate_id": "c1",
                "subject": "self",
                "context": "actual",
                "assertion": "statement",
            },
            {
                "candidate_id": "c2",
                "subject": "other",
                "context": "actual",
                "assertion": "statement",
            },
        ],
    }


# 1. LLM 요청 생성


def test_build_request(user_text, extraction):
    request = build_classification_request(
        user_text, extraction
    )

    assert request["user_text"] == user_text
    assert len(request["candidates"]) == 2


def test_candidate_ids(user_text, extraction):
    request = build_classification_request(
        user_text, extraction
    )

    assert [
        c["candidate_id"]
        for c in request["candidates"]
    ] == ["c1", "c2"]


def test_candidate_values_preserved(user_text, extraction):
    request = build_classification_request(
        user_text, extraction
    )

    for candidate, original in zip(
        request["candidates"],
        extraction["information"],
    ):
        assert candidate["field"] == original["field"]
        assert candidate["raw_value"] == original["raw_value"]
        assert candidate["quote"] == original["quote"]


def test_internal_metadata_not_sent(user_text, extraction):
    request = build_classification_request(
        user_text, extraction
    )

    for candidate in request["candidates"]:
        assert set(candidate) == {
            "candidate_id",
            "field",
            "raw_value",
            "quote",
        }


# 2. LLM 호출 및 응답 검증


def test_successful_classification(
    user_text, extraction, valid_response
):
    request = build_classification_request(
        user_text, extraction
    )

    model = Mock(return_value=valid_response)
    result = classify_context(request, model)

    assert result["status"] == "completed"
    assert len(result["classifications"]) == 2


def test_model_called_once(
    user_text, extraction, valid_response
):
    request = build_classification_request(
        user_text, extraction
    )

    model = Mock(return_value=valid_response)
    classify_context(request, model)

    model.assert_called_once_with(request)


def test_no_candidates_skips_model():
    request = {
        "user_text": "안녕하세요.",
        "candidates": [],
    }

    model = Mock()
    result = classify_context(request, model)

    assert result["status"] == "skipped"
    assert result["classifications"] == []
    model.assert_not_called()


@pytest.mark.parametrize(
    "error",
    [
        TimeoutError,
        ConnectionError,
        RuntimeError,
    ],
)
def test_model_failure(user_text, extraction, error):
    request = build_classification_request(
        user_text, extraction
    )

    model = Mock(side_effect=error("API failure"))
    result = classify_context(request, model)

    assert result["status"] == "failed"
    assert result["classifications"] == []


@pytest.mark.parametrize(
    "response",
    [
        None,
        {},
        "invalid response",
        {"classifications": []},
        {"classifications": None},
    ],
)
def test_invalid_model_response(
    user_text, extraction, response
):
    request = build_classification_request(
        user_text, extraction
    )

    model = Mock(return_value=response)
    result = classify_context(request, model)

    assert result["status"] == "failed"
    assert result["classifications"] == []


# 3. 추출 결과와 문맥 판단 병합


def test_merge_classification(
    user_text, extraction, valid_response
):
    model = Mock(return_value=valid_response)

    result, classification = classify_extracted_information(
        user_text,
        extraction,
        turn_id=TURN_ID,
        model=model,
    )

    assert classification["status"] == "completed"

    first, second = result["information"]

    assert first["raw_value"] == 26
    assert first["subject"] == "self"
    assert first["context"] == "actual"
    assert first["assertion"] == "statement"

    assert second["raw_value"] == 28
    assert second["subject"] == "other"


def test_merge_by_id_not_order(
    user_text, extraction, valid_response
):
    valid_response["classifications"].reverse()

    result, _ = classify_extracted_information(
        user_text,
        extraction,
        turn_id=TURN_ID,
        model=Mock(return_value=valid_response),
    )

    assert result["information"][0]["subject"] == "self"
    assert result["information"][1]["subject"] == "other"


def test_original_extraction_not_modified(
    user_text, extraction, valid_response
):
    original = deepcopy(extraction)

    classify_extracted_information(
        user_text,
        extraction,
        turn_id=TURN_ID,
        model=Mock(return_value=valid_response),
    )

    assert extraction == original


def test_extraction_metadata_preserved(
    user_text, extraction, valid_response
):
    result, _ = classify_extracted_information(
        user_text,
        extraction,
        turn_id=TURN_ID,
        model=Mock(return_value=valid_response),
    )

    for item, original in zip(
        result["information"],
        extraction["information"],
    ):
        for key in (
            "field",
            "raw_value",
            "quote",
            "method",
            "turn_id",
        ):
            assert item[key] == original[key]


def test_failed_classification_keeps_unknown(
    user_text, extraction
):
    result, classification = classify_extracted_information(
        user_text,
        extraction,
        turn_id=TURN_ID,
        model=Mock(side_effect=TimeoutError),
    )

    assert classification["status"] == "failed"

    for item in result["information"]:
        assert item["subject"] == "unknown"
        assert item["context"] == "unknown"
        assert item["assertion"] == "unknown"


def test_previous_classification_reset_on_failure(
    user_text, extraction
):
    extraction["information"][0].update({
        "subject": "self",
        "context": "actual",
        "assertion": "statement",
    })

    result, classification = classify_extracted_information(
        user_text,
        extraction,
        turn_id=TURN_ID,
        model=Mock(side_effect=TimeoutError),
    )

    assert classification["status"] == "failed"
    assert result["information"][0]["subject"] == "unknown"
    assert result["information"][0]["context"] == "unknown"
    assert result["information"][0]["assertion"] == "unknown"


def test_unresolved_income_preserved():
    text = "저는 26살이고 월급은 250만원입니다."

    extraction = extract_rule_information(
        text, turn_id=TURN_ID
    )

    assert extraction["unresolved_candidates"]

    model = Mock(return_value={
        "classifications": [
            {
                "candidate_id": "c1",
                "subject": "self",
                "context": "actual",
                "assertion": "statement",
            },
        ],
    })

    result, classification = classify_extracted_information(
        text,
        extraction,
        turn_id=TURN_ID,
        model=model,
    )

    assert classification["status"] == "completed"
    assert result["status"] == "partial"

    assert (
        result["unresolved_candidates"]
        == extraction["unresolved_candidates"]
    )


def test_model_cannot_modify_request(
    user_text, extraction, valid_response
):
    request = build_classification_request(
        user_text, extraction
    )

    original = deepcopy(request)

    def malicious_model(data):
        data["candidates"][0]["raw_value"] = 99
        return valid_response

    result = classify_context(request, malicious_model)

    assert result["status"] == "completed"
    assert request == original


def test_partial_response_rejected(
    user_text, extraction, valid_response
):
    valid_response["classifications"].pop()

    result, classification = classify_extracted_information(
        user_text,
        extraction,
        turn_id=TURN_ID,
        model=Mock(return_value=valid_response),
    )

    assert classification["status"] == "failed"

    for item in result["information"]:
        assert item["subject"] == "unknown"


def test_empty_extraction_skips_model():
    text = "안녕하세요."

    extraction = extract_rule_information(
        text, turn_id=TURN_ID
    )

    model = Mock()

    result, classification = classify_extracted_information(
        text,
        extraction,
        turn_id=TURN_ID,
        model=model,
    )

    assert classification["status"] == "skipped"
    assert result == extraction
    model.assert_not_called()