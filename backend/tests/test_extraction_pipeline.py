from unittest.mock import Mock

import pytest

from agent.profile.extraction_pipeline import (
    run_extraction_pipeline,
)


TURN_ID = "pipeline-test-001"


def classify_all(request):
    return {
        "classifications": [
            {
                "candidate_id": item["candidate_id"],
                "subject": "self",
                "context": "actual",
                "assertion": "statement",
            }
            for item in request["candidates"]
        ]
    }


def age_candidate():
    return {
        "field": "basic_profile.age",
        "raw_value": 26,
        "quote": "twenty-six",
    }


def run_pipeline(
    text,
    *,
    fallback=None,
    classifier=classify_all,
    allowed_fields=None,
):
    return run_extraction_pipeline(
        text,
        turn_id=TURN_ID,
        classification_model=classifier,
        fallback_model=fallback,
        allowed_fields=allowed_fields,
    )


# 1. Rule extraction

def test_rule_only():
    result = run_pipeline("저는 26살입니다.")

    assert result["fallback"]["status"] == "skipped"
    assert result["classification"]["status"] == "completed"

    item = result["extraction"]["information"][0]

    assert item["raw_value"] == 26
    assert item["method"] == "rule"
    assert item["subject"] == "self"


# 2. Supplemental extraction

def test_fallback_only():
    fallback = Mock(return_value={
        "candidates": [age_candidate()]
    })

    result = run_pipeline(
        "제 나이는 twenty-six예요.",
        fallback=fallback,
    )

    assert result["fallback"]["status"] == "completed"
    assert result["classification"]["status"] == "completed"

    item = result["extraction"]["information"][0]

    assert item["raw_value"] == 26
    assert item["method"] == "llm"
    assert item["subject"] == "self"


def test_mixed_extraction():
    fallback = Mock(return_value={
        "candidates": [
            {
                "field": "basic_profile.employment_status",
                "raw_value": "job_seeking",
                "quote": "이력서를 내며 일자리를 알아보고 있어요",
            }
        ]
    })

    result = run_pipeline(
        "저는 26살이고 이력서를 내며 일자리를 알아보고 있어요.",
        fallback=fallback,
    )

    items = result["extraction"]["information"]

    assert len(items) == 2
    assert {item["method"] for item in items} == {
        "rule", "llm"
    }

    assert all(
        item["subject"] == "self"
        for item in items
    )


def test_classifier_receives_merged_candidates():
    fallback = Mock(return_value={
        "candidates": [
            {
                "field": "basic_profile.employment_status",
                "raw_value": "job_seeking",
                "quote": "이력서를 내며 일자리를 알아보고 있어요",
            }
        ]
    })

    classifier = Mock(side_effect=classify_all)

    run_pipeline(
        "저는 26살이고 이력서를 내며 일자리를 알아보고 있어요.",
        fallback=fallback,
        classifier=classifier,
    )

    classifier.assert_called_once()

    request = classifier.call_args.args[0]

    assert len(request["candidates"]) == 2

    assert {
        item["field"]
        for item in request["candidates"]
    } == {
        "basic_profile.age",
        "basic_profile.employment_status",
    }


# 3. Failure handling

@pytest.mark.parametrize(
    "error",
    [
        RuntimeError("API failure"),
        TimeoutError("timeout"),
        ValueError("invalid response"),
    ],
)
def test_fallback_failure_preserves_rules(error):
    fallback = Mock(side_effect=error)

    result = run_pipeline(
        "저는 26살입니다. 상담을 진행해 주세요.",
        fallback=fallback,
    )

    assert result["fallback"]["status"] == "failed"
    assert result["classification"]["status"] == "completed"

    item = result["extraction"]["information"][0]

    assert item["raw_value"] == 26
    assert item["method"] == "rule"


@pytest.mark.parametrize(
    "error",
    [
        RuntimeError("API failure"),
        TimeoutError("timeout"),
        ValueError("invalid response"),
    ],
)
def test_classification_failure(error):
    classifier = Mock(side_effect=error)

    result = run_pipeline(
        "저는 26살입니다. 상담을 진행해 주세요.",
        classifier=classifier,
    )

    assert result["classification"]["status"] == "failed"

    item = result["extraction"]["information"][0]

    assert item["subject"] == "unknown"
    assert item["context"] == "unknown"
    assert item["assertion"] == "unknown"


def test_fallback_preserved_on_classification_failure():
    fallback = Mock(return_value={
        "candidates": [age_candidate()]
    })

    classifier = Mock(
        side_effect=RuntimeError("failure")
    )

    result = run_pipeline(
        "제 나이는 twenty-six예요.",
        fallback=fallback,
        classifier=classifier,
    )

    assert result["fallback"]["status"] == "completed"
    assert result["classification"]["status"] == "failed"

    item = result["extraction"]["information"][0]

    assert item["raw_value"] == 26
    assert item["method"] == "llm"
    assert item["subject"] == "unknown"


# 4. Skip behavior

def test_no_information():
    classifier = Mock()

    result = run_pipeline(
        "안녕하세요.",
        classifier=classifier,
    )

    assert result["extraction"]["information"] == []
    assert result["fallback"]["status"] == "skipped"
    assert result["classification"]["status"] == "skipped"

    classifier.assert_not_called()


def test_empty_fallback_response():
    fallback = Mock(return_value={"candidates": []})
    classifier = Mock()

    result = run_pipeline(
        "요즘 제 형편을 어떻게 설명해야 할지 모르겠어요.",
        fallback=fallback,
        classifier=classifier,
    )

    assert result["fallback"]["status"] == "completed"
    assert result["classification"]["status"] == "skipped"

    classifier.assert_not_called()


def test_empty_allowed_fields():
    fallback = Mock()

    result = run_pipeline(
        "저는 26살입니다.",
        fallback=fallback,
        allowed_fields=[],
    )

    assert result["fallback"]["status"] == "skipped"
    assert result["classification"]["status"] == "completed"

    fallback.assert_not_called()


# 5. Unresolved income

def test_unresolved_income_preserved():
    result = run_pipeline("월급 300만원입니다.")

    extraction = result["extraction"]

    assert extraction["status"] == "partial"
    assert extraction["unresolved_candidates"]
    assert extraction["information"] == []


def test_unresolved_income_with_other_information():
    result = run_pipeline(
        "저는 26살이고 월급 300만원입니다."
    )

    extraction = result["extraction"]

    assert extraction["status"] == "partial"
    assert extraction["unresolved_candidates"]
    assert result["classification"]["status"] == "completed"

    assert any(
        item["field"] == "basic_profile.age"
        for item in extraction["information"]
    )


def test_unresolved_income_blocks_fallback_income():
    fallback = Mock(return_value={
        "candidates": []
    })

    run_pipeline(
        "월급 300만원입니다.",
        fallback=fallback,
    )

    request = fallback.call_args.args[0]

    assert (
        "financial_profile.monthly_net_income_krw"
        not in request["allowed_fields"]
    )

    assert (
        "financial_profile.annual_gross_income_krw"
        not in request["allowed_fields"]
    )


# 6. Allowed fields

def test_allowed_fields_forwarded():
    fallback = Mock(return_value={
        "candidates": [age_candidate()]
    })

    result = run_pipeline(
        "제 나이는 twenty-six예요.",
        fallback=fallback,
        allowed_fields=["age"],
    )

    request = fallback.call_args.args[0]

    assert request["allowed_fields"] == [
        "basic_profile.age"
    ]

    assert result["fallback"]["status"] == "completed"


def test_disallowed_fallback_candidate():
    fallback = Mock(return_value={
        "candidates": [age_candidate()]
    })

    result = run_pipeline(
        "제 나이는 twenty-six예요.",
        fallback=fallback,
        allowed_fields=["household_size"],
    )

    assert result["fallback"]["status"] == "failed"
    assert result["extraction"]["information"] == []


# 7. Context classification

def test_self_and_other_classification():
    def classifier(request):
        return {
            "classifications": [
                {
                    "candidate_id": item["candidate_id"],
                    "subject": (
                        "self"
                        if item["raw_value"] == 26
                        else "other"
                    ),
                    "context": "actual",
                    "assertion": "statement",
                }
                for item in request["candidates"]
            ]
        }

    result = run_pipeline(
        "저는 26살이고 친구는 28살입니다.",
        classifier=classifier,
    )

    items = result["extraction"]["information"]

    assert {
        item["raw_value"]: item["subject"]
        for item in items
    } == {
        26: "self",
        28: "other",
    }


def test_turn_id_preserved():
    fallback = Mock(return_value={
        "candidates": [age_candidate()]
    })

    result = run_pipeline(
        "제 나이는 twenty-six예요.",
        fallback=fallback,
    )

    assert all(
        item["turn_id"] == TURN_ID
        for item in result["extraction"]["information"]
    )


def test_pipeline_result_structure():
    result = run_pipeline("저는 26살입니다.")

    assert set(result) == {
        "extraction",
        "fallback",
        "classification",
        "processed_information",
    }



# 8. Normalization and evidence integration

def test_processed_rule_information():
    result = run_pipeline("저는 26살입니다.")

    processed = result["processed_information"]

    assert len(processed) == 1
    assert processed[0]["information"]["field"] == "basic_profile.age"
    assert processed[0]["information"]["value"] == 26
    assert processed[0]["information"]["status"] == "extracted"
    assert processed[0]["evidence"]["status"] == "verified"


def test_processed_fallback_information():
    fallback = Mock(return_value={
        "candidates": [age_candidate()]
    })

    result = run_pipeline(
        "제 나이는 twenty-six예요.",
        fallback=fallback,
    )

    item = result["processed_information"][0]

    assert item["information"]["value"] == 26
    assert item["information"]["method"] == "llm"
    assert item["evidence"]["status"] == "unverified"


def test_invalid_fallback_value_preserved():
    fallback = Mock(return_value={
        "candidates": [{
            "field": "basic_profile.age",
            "raw_value": 150,
            "quote": "백오십",
        }]
    })

    result = run_pipeline(
        "제 나이는 백오십이에요.",
        fallback=fallback,
    )

    item = result["processed_information"][0]

    assert item["information"]["status"] == "invalid"
    assert "value" not in item["information"]
    assert item["evidence"]["status"] == "skipped"


def test_fallback_value_mismatch():
    fallback = Mock(return_value={
        "candidates": [{
            "field": "basic_profile.age",
            "raw_value": 28,
            "quote": "26살",
        }]
    })

    result = run_pipeline(
        "저는 26살입니다. 상담을 진행해 주세요.",
        fallback=fallback,
    )

    processed = result["processed_information"]

    assert len(processed) == 2

    statuses = {
        item["information"]["value"]: item["evidence"]["status"]
        for item in processed
    }

    assert statuses == {
        26: "verified",
        28: "mismatch",
    }


def test_range_information_not_verified():
    result = run_pipeline(
        "월 생활비는 100만원 이하입니다."
    )

    processed = result["processed_information"]

    assert processed
    assert all(
        item["evidence"]["status"] != "verified"
        for item in processed
    )


def test_unresolved_income_not_lost():
    result = run_pipeline(
        "저는 26살이고 월급 300만원입니다."
    )

    assert result["extraction"]["status"] == "partial"
    assert result["extraction"]["unresolved_candidates"]

    processed = result["processed_information"]

    assert len(processed) == 1
    assert processed[0]["information"]["field"] == "basic_profile.age"
    assert processed[0]["evidence"]["status"] == "verified"


def test_classification_failure_preserved_in_processed():
    classifier = Mock(
        side_effect=RuntimeError("failure")
    )

    result = run_pipeline(
        "저는 26살입니다. 상담을 진행해 주세요.",
        classifier=classifier,
    )

    item = result["processed_information"][0]

    assert result["classification"]["status"] == "failed"
    assert item["information"]["subject"] == "unknown"
    assert item["information"]["context"] == "unknown"
    assert item["information"]["assertion"] == "unknown"

    # Evidence verification is independent of classification.
    assert item["evidence"]["status"] == "verified"


def test_processed_information_preserves_other_subject():
    def classifier(request):
        return {
            "classifications": [
                {
                    "candidate_id": item["candidate_id"],
                    "subject": (
                        "self"
                        if item["raw_value"] == 26
                        else "other"
                    ),
                    "context": "actual",
                    "assertion": "statement",
                }
                for item in request["candidates"]
            ]
        }

    result = run_pipeline(
        "저는 26살이고 친구는 28살입니다.",
        classifier=classifier,
    )

    processed = result["processed_information"]

    assert {
        item["information"]["value"]:
        item["information"]["subject"]
        for item in processed
    } == {
        26: "self",
        28: "other",
    }

    assert all(
        item["evidence"]["status"] == "verified"
        for item in processed
    )


def test_processed_information_empty():
    result = run_pipeline("안녕하세요.")

    assert result["processed_information"] == []


def test_original_extraction_preserved():
    result = run_pipeline("저는 26살입니다.")

    original = result["extraction"]["information"][0]
    normalized = result["processed_information"][0]["information"]

    assert original["raw_value"] == 26
    assert "value" not in original

    assert normalized["value"] == 26
    assert "raw_value" not in normalized


def test_no_additional_model_calls():
    fallback = Mock(return_value={"candidates": []})
    classifier = Mock(side_effect=classify_all)

    result = run_pipeline(
        "저는 26살입니다. 상담을 진행해 주세요.",
        fallback=fallback,
        classifier=classifier,
    )

    fallback.assert_called_once()
    classifier.assert_called_once()

    assert result["processed_information"]


def test_processed_information_alignment():
    result = run_pipeline(
        "저는 26살이고 월 생활비는 100만원입니다."
    )

    original = result["extraction"]["information"]
    processed = result["processed_information"]

    assert len(original) == len(processed)

    for raw, item in zip(original, processed, strict=True):
        normalized = item["information"]

        assert raw["field"] == normalized["field"]
        assert raw["quote"] == normalized["quote"]
        assert raw["turn_id"] == normalized["turn_id"]
        assert raw["method"] == normalized["method"]
        assert raw["subject"] == normalized["subject"]
        assert raw["context"] == normalized["context"]
        assert raw["assertion"] == normalized["assertion"]
