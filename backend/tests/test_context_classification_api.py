import json
from copy import deepcopy
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError

import pytest

from agent.graph.execution_policy import (
    ExecutionBudget,
    budget_scope,
)
from agent.profile.context_classification_api import (
    OpenAIContextClassifier,
    ClassificationAPIError,
    classification_schema,
)


@pytest.fixture
def classifier():
    return OpenAIContextClassifier(
        api_key="mock-key",
        model="mock-model",
    )


@pytest.fixture
def classification_request():
    return {
        "user_text": "저는 26살입니다.",
        "candidates": [
            {
                "candidate_id": "c1",
                "field": "age",
                "raw_value": 26,
                "quote": "26살",
            },
        ],
    }


@pytest.fixture
def valid_response():
    return {
        "status": "completed",
        "output": [
            {
                "type": "function_call",
                "name": "classify_candidates",
                "arguments": json.dumps({
                    "classifications": [
                        {
                            "candidate_id": "c1",
                            "subject": "self",
                            "context": "actual",
                            "assertion": "statement",
                        },
                    ],
                }),
            },
        ],
        "usage": {
            "input_tokens": 500,
            "output_tokens": 50,
            "total_tokens": 550,
        },
    }


@pytest.fixture
def budget():
    return ExecutionBudget(
        seconds=60,
        max_calls=5,
        terminal_seconds=10,
        terminal_calls=1,
    )


def mock_http_response(raw):
    response = MagicMock()

    response.__enter__.return_value.read.return_value = (
        json.dumps(raw).encode("utf-8")
    )

    return response


API_OPENER = (
    "agent.profile.context_classification_api.urlopen"
)


# 1. 초기 설정 검증


@pytest.mark.parametrize(
    "api_key,model",
    [
        ("", "mock-model"),
        ("mock-key", ""),
        (" ", "mock-model"),
        ("mock-key", " "),
    ],
)
def test_invalid_configuration(api_key, model):
    with pytest.raises(ValueError):
        OpenAIContextClassifier(api_key, model)


@pytest.mark.parametrize("timeout", [0, -1])
def test_invalid_timeout(timeout):
    with pytest.raises(ValueError):
        OpenAIContextClassifier(
            "mock-key",
            "mock-model",
            timeout=timeout,
        )


def test_schema_structure():
    schema = classification_schema()

    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False
    assert schema["required"] == ["classifications"]

    item = schema["properties"]["classifications"]["items"]

    assert item["additionalProperties"] is False

    assert set(item["required"]) == {
        "candidate_id",
        "subject",
        "context",
        "assertion",
    }


# 2. 정상 API 호출


def test_successful_api_call(
    classifier,
    classification_request,
    valid_response,
    budget,
):
    with patch(
        API_OPENER,
        return_value=mock_http_response(valid_response),
    ) as opener:
        with budget_scope(budget):
            result = classifier(classification_request)

    assert result["classifications"][0]["subject"] == "self"
    assert result["classifications"][0]["context"] == "actual"

    opener.assert_called_once()


def test_api_payload(
    classifier,
    classification_request,
    valid_response,
    budget,
):
    with patch(
        API_OPENER,
        return_value=mock_http_response(valid_response),
    ) as opener:
        with budget_scope(budget):
            classifier(classification_request)

    http_request = opener.call_args.args[0]
    payload = json.loads(http_request.data)

    assert http_request.full_url == (
        "https://api.openai.com/v1/responses"
    )

    assert payload["model"] == "mock-model"
    assert payload["store"] is False
    assert payload["parallel_tool_calls"] is False
    assert payload["tools"][0]["strict"] is True

    assert payload["tool_choice"]["name"] == (
        "classify_candidates"
    )

    assert json.loads(payload["input"]) == (
        classification_request
    )


def test_usage_tracking(
    classifier,
    classification_request,
    valid_response,
    budget,
):
    with patch(
        API_OPENER,
        return_value=mock_http_response(valid_response),
    ):
        with budget_scope(budget):
            classifier(classification_request)

    assert classifier.calls == 1

    assert classifier.usage == [{
        "input_tokens": 500,
        "output_tokens": 50,
        "total_tokens": 550,
    }]


def test_request_not_modified(
    classifier,
    classification_request,
    valid_response,
    budget,
):
    original = deepcopy(classification_request)

    with patch(
        API_OPENER,
        return_value=mock_http_response(valid_response),
    ):
        with budget_scope(budget):
            classifier(classification_request)

    assert classification_request == original


# 3. 실행 예산 검증


def test_budget_required(
    classifier,
    classification_request,
):
    with patch(API_OPENER) as opener:
        with budget_scope(None):
            with pytest.raises(
                ClassificationAPIError,
                match="CLASSIFICATION_BUDGET_REQUIRED",
            ):
                classifier(classification_request)

    opener.assert_not_called()


def test_empty_candidates_skips_api(classifier):
    request = {
        "user_text": "안녕하세요.",
        "candidates": [],
    }

    with patch(API_OPENER) as opener:
        result = classifier(request)

    assert result == {"classifications": []}
    opener.assert_not_called()


def test_budget_call_count(
    classifier,
    classification_request,
    valid_response,
    budget,
):
    with patch(
        API_OPENER,
        return_value=mock_http_response(valid_response),
    ):
        with budget_scope(budget):
            classifier(classification_request)

    assert budget.report()["llm_calls"] == 1


def test_terminal_reserve_protected(
    classifier,
    classification_request,
):
    budget = ExecutionBudget(
        seconds=60,
        max_calls=2,
        terminal_calls=1,
    )

    budget.reserve("planner", 10)

    with patch(API_OPENER) as opener:
        with budget_scope(budget):
            with pytest.raises(
                ClassificationAPIError,
                match="CLASSIFICATION_BUDGET_UNAVAILABLE",
            ):
                classifier(classification_request)

    opener.assert_not_called()


def test_timeout_clamped_by_budget(
    classifier,
    classification_request,
    valid_response,
):
    budget = ExecutionBudget(
        seconds=5,
        max_calls=5,
    )

    with patch(
        API_OPENER,
        return_value=mock_http_response(valid_response),
    ) as opener:
        with budget_scope(budget):
            classifier(classification_request)

    timeout = opener.call_args.kwargs["timeout"]

    assert 0 < timeout <= 5


# 4. API 통신 실패


@pytest.mark.parametrize(
    "status_code",
    [400, 401, 403, 404, 429, 500],
)
def test_http_error(
    classifier,
    classification_request,
    budget,
    status_code,
):
    error = HTTPError(
        url="https://api.openai.com/v1/responses",
        code=status_code,
        msg="Sensitive provider error",
        hdrs=None,
        fp=None,
    )

    with patch(API_OPENER, side_effect=error):
        with budget_scope(budget):
            with pytest.raises(
                ClassificationAPIError,
                match=f"CLASSIFICATION_HTTP_{status_code}",
            ) as exc:
                classifier(classification_request)

    assert "Sensitive provider error" not in str(exc.value)

    expected_calls = 2 if status_code in (429, 500) else 1
    assert budget.report()["llm_calls"] == expected_calls


@pytest.mark.parametrize("status_code", [429, 500, 503])
def test_transient_http_error_recovers(
    classifier,
    classification_request,
    valid_response,
    budget,
    status_code,
    monkeypatch,
):
    monkeypatch.setattr(
        "agent.graph.transport_retry.time.sleep",
        lambda _: None,
    )

    error = HTTPError(
        url="https://api.openai.com/v1/responses",
        code=status_code,
        msg="Temporary provider error",
        hdrs=None,
        fp=None,
    )

    with patch(
        API_OPENER,
        side_effect=[
            error,
            mock_http_response(valid_response),
        ],
    ) as opener:
        with budget_scope(budget):
            result = classifier(classification_request)

    assert result["classifications"][0]["subject"] == "self"
    assert result["classifications"][0]["context"] == "actual"
    assert opener.call_count == 2
    assert budget.report()["llm_calls"] == 2

    diagnostics = budget.report()["diagnostics"]
    assert any(
        item["code"] == "TRANSPORT_RETRY_RESPONSE"
        for item in diagnostics
    )


@pytest.mark.parametrize(
    "error",
    [
        TimeoutError("timeout"),
        URLError("network error"),
        OSError("connection error"),
    ],
)
def test_network_error(
    classifier,
    classification_request,
    budget,
    error,
):
    with patch(API_OPENER, side_effect=error):
        with budget_scope(budget):
            with pytest.raises(
                ClassificationAPIError,
                match="CLASSIFICATION_API_ERROR",
            ):
                classifier(classification_request)


# 5. 잘못된 API 응답 검증


@pytest.mark.parametrize(
    "status",
    ["failed", "incomplete", "cancelled", None],
)
def test_incomplete_response(
    classifier,
    classification_request,
    valid_response,
    budget,
    status,
):
    valid_response["status"] = status

    with patch(
        API_OPENER,
        return_value=mock_http_response(valid_response),
    ):
        with budget_scope(budget):
            with pytest.raises(
                ClassificationAPIError,
                match="CLASSIFICATION_RESPONSE_INCOMPLETE",
            ):
                classifier(classification_request)


@pytest.mark.parametrize("output", [None, {}, "invalid"])
def test_invalid_output(
    classifier,
    classification_request,
    valid_response,
    budget,
    output,
):
    valid_response["output"] = output

    with patch(
        API_OPENER,
        return_value=mock_http_response(valid_response),
    ):
        with budget_scope(budget):
            with pytest.raises(
                ClassificationAPIError,
                match="CLASSIFICATION_INVALID_OUTPUT",
            ):
                classifier(classification_request)


@pytest.mark.parametrize(
    "output",
    [
        [],
        [
            {
                "type": "function_call",
                "name": "unknown_function",
            },
        ],
        [
            {
                "type": "function_call",
                "name": "classify_candidates",
            },
            {
                "type": "function_call",
                "name": "classify_candidates",
            },
        ],
    ],
)
def test_invalid_function_call(
    classifier,
    classification_request,
    valid_response,
    budget,
    output,
):
    valid_response["output"] = output

    with patch(
        API_OPENER,
        return_value=mock_http_response(valid_response),
    ):
        with budget_scope(budget):
            with pytest.raises(
                ClassificationAPIError,
                match="CLASSIFICATION_INVALID_FUNCTION_CALL",
            ):
                classifier(classification_request)


@pytest.mark.parametrize(
    "arguments",
    [
        "invalid json",
        "{}",
        '{"classifications": []}',
        '{"classifications": null}',
    ],
)
def test_invalid_function_arguments(
    classifier,
    classification_request,
    valid_response,
    budget,
    arguments,
):
    valid_response["output"][0]["arguments"] = arguments

    with patch(
        API_OPENER,
        return_value=mock_http_response(valid_response),
    ):
        with budget_scope(budget):
            with pytest.raises(
                ClassificationAPIError,
                match="CLASSIFICATION_INVALID_RESPONSE",
            ):
                classifier(classification_request)


def test_invalid_json_response(
    classifier,
    classification_request,
    budget,
):
    response = MagicMock()

    response.__enter__.return_value.read.return_value = (
        b"invalid json"
    )

    with patch(API_OPENER, return_value=response):
        with budget_scope(budget):
            with pytest.raises(
                ClassificationAPIError,
                match="CLASSIFICATION_API_ERROR",
            ):
                classifier(classification_request)