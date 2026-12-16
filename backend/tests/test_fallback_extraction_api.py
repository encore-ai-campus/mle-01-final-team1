import json
from unittest.mock import MagicMock, patch

import pytest

from agent.graph.execution_policy import (
    ExecutionBudget,
    budget_scope,
)
from agent.profile.fallback_extraction_api import (
    OpenAIFallbackExtractor,
    FallbackAPIError,
    fallback_schema,
)
from agent.profile.fallback_extraction_validation import (
    ALLOWED_FALLBACK_FIELDS,
)


MODULE = "agent.profile.fallback_extraction_api"
FUNCTION_NAME = "extract_missing_candidates"


@pytest.fixture
def api():
    return OpenAIFallbackExtractor(
        api_key="test-key",
        model="test-model",
    )


@pytest.fixture
def request_data():
    return {
        "user_text": "제 나이는 스물여섯이에요.",
        "allowed_fields": ["basic_profile.age"],
        "existing_candidates": [],
        "unresolved_income_quotes": [],
    }


@pytest.fixture
def candidate():
    return {
        "field": "basic_profile.age",
        "raw_value": 26,
        "quote": "스물여섯",
    }


def make_response(candidates):
    return {
        "status": "completed",
        "output": [
            {
                "type": "function_call",
                "name": FUNCTION_NAME,
                "arguments": json.dumps(
                    {"candidates": candidates},
                    ensure_ascii=False,
                ),
            }
        ],
        "usage": {
            "input_tokens": 100,
            "output_tokens": 30,
            "total_tokens": 130,
        },
    }


def mock_http_response(raw):
    response = MagicMock()

    response.__enter__.return_value = response

    response.read.return_value = json.dumps(
        raw,
        ensure_ascii=False,
    ).encode("utf-8")

    return response


def make_budget(max_calls=1):
    return ExecutionBudget(
        seconds=30,
        max_calls=max_calls,
    )


# 1. Configuration and schema

@pytest.mark.parametrize(
    "key, model",
    [
        ("", "test-model"),
        ("test-key", ""),
        ("   ", "test-model"),
        ("test-key", "   "),
    ],
)
def test_invalid_configuration(key, model):
    with pytest.raises(ValueError):
        OpenAIFallbackExtractor(key, model)


@pytest.mark.parametrize("timeout", [0, -1])
def test_invalid_timeout(timeout):
    with pytest.raises(ValueError):
        OpenAIFallbackExtractor(
            "test-key",
            "test-model",
            timeout=timeout,
        )


def test_schema_fields():
    schema = fallback_schema()
    properties = schema["properties"]["candidates"]["items"]["properties"]

    assert set(properties["field"]["enum"]) == ALLOWED_FALLBACK_FIELDS


def test_schema_raw_value_types():
    schema = fallback_schema()
    properties = schema["properties"]["candidates"]["items"]["properties"]

    assert {
        item["type"]
        for item in properties["raw_value"]["anyOf"]
    } == {"string", "integer", "boolean"}


def test_schema_strict():
    schema = fallback_schema()
    item = schema["properties"]["candidates"]["items"]

    assert schema["additionalProperties"] is False
    assert item["additionalProperties"] is False

    assert set(item["required"]) == {
        "field", "raw_value", "quote"
    }


# 2. Budget protection

def test_budget_required(api, request_data):
    with patch(f"{MODULE}.urlopen") as opener:
        with pytest.raises(
            FallbackAPIError,
            match="FALLBACK_BUDGET_REQUIRED",
        ):
            api(request_data)

        opener.assert_not_called()


def test_empty_allowed_fields(api, request_data):
    request_data["allowed_fields"] = []

    with patch(f"{MODULE}.urlopen") as opener:
        assert api(request_data) == {"candidates": []}
        opener.assert_not_called()


def test_exhausted_budget(api, request_data, candidate):
    budget = make_budget()

    with patch(
        f"{MODULE}.urlopen",
        return_value=mock_http_response(
            make_response([candidate])
        ),
    ) as opener:
        with budget_scope(budget):
            api(request_data)

            with pytest.raises(
                FallbackAPIError,
                match="FALLBACK_BUDGET_UNAVAILABLE",
            ):
                api(request_data)

        assert opener.call_count == 1


# 3. Successful response

def test_successful_response(api, request_data, candidate):
    with patch(
        f"{MODULE}.urlopen",
        return_value=mock_http_response(
            make_response([candidate])
        ),
    ):
        with budget_scope(make_budget()):
            result = api(request_data)

    assert result == {"candidates": [candidate]}
    assert api.calls == 1


def test_empty_candidates(api, request_data):
    with patch(
        f"{MODULE}.urlopen",
        return_value=mock_http_response(
            make_response([])
        ),
    ):
        with budget_scope(make_budget()):
            result = api(request_data)

    assert result == {"candidates": []}


def test_token_usage(api, request_data, candidate):
    with patch(
        f"{MODULE}.urlopen",
        return_value=mock_http_response(
            make_response([candidate])
        ),
    ):
        with budget_scope(make_budget()):
            api(request_data)

    assert api.usage == [
        {
            "input_tokens": 100,
            "output_tokens": 30,
            "total_tokens": 130,
        }
    ]


def test_request_payload(api, request_data, candidate):
    with patch(
        f"{MODULE}.urlopen",
        return_value=mock_http_response(
            make_response([candidate])
        ),
    ) as opener:
        with budget_scope(make_budget()):
            api(request_data)

    http_request = opener.call_args.args[0]
    payload = json.loads(http_request.data.decode("utf-8"))

    assert payload["model"] == "test-model"
    assert payload["store"] is False
    assert payload["parallel_tool_calls"] is False

    assert payload["tools"][0]["strict"] is True
    assert payload["tools"][0]["name"] == FUNCTION_NAME
    assert payload["tool_choice"]["name"] == FUNCTION_NAME

    assert json.loads(payload["input"]) == request_data


# 4. Invalid API responses

@pytest.mark.parametrize(
    "raw",
    [
        None,
        [],
        {},
        {"status": "failed"},
        {"status": "incomplete"},
        {"status": "completed", "output": None},
        {"status": "completed", "output": {}},
        {"status": "completed", "output": []},
    ],
)
def test_invalid_api_response(api, request_data, raw):
    with patch(
        f"{MODULE}.urlopen",
        return_value=mock_http_response(raw),
    ):
        with budget_scope(make_budget()):
            with pytest.raises(FallbackAPIError):
                api(request_data)


def test_wrong_function_name(api, request_data, candidate):
    raw = make_response([candidate])
    raw["output"][0]["name"] = "wrong_function"

    with patch(
        f"{MODULE}.urlopen",
        return_value=mock_http_response(raw),
    ):
        with budget_scope(make_budget()):
            with pytest.raises(
                FallbackAPIError,
                match="FALLBACK_INVALID_FUNCTION_CALL",
            ):
                api(request_data)


def test_multiple_function_calls(api, request_data, candidate):
    raw = make_response([candidate])
    raw["output"].append(raw["output"][0].copy())

    with patch(
        f"{MODULE}.urlopen",
        return_value=mock_http_response(raw),
    ):
        with budget_scope(make_budget()):
            with pytest.raises(FallbackAPIError):
                api(request_data)


@pytest.mark.parametrize(
    "arguments",
    [
        "invalid-json",
        "{}",
        '{"candidates": null}',
        '{"candidates": {}}',
        '{"candidates": [], "extra": true}',
    ],
)
def test_invalid_arguments(api, request_data, arguments):
    raw = make_response([])
    raw["output"][0]["arguments"] = arguments

    with patch(
        f"{MODULE}.urlopen",
        return_value=mock_http_response(raw),
    ):
        with budget_scope(make_budget()):
            with pytest.raises(FallbackAPIError):
                api(request_data)


# 5. Candidate validation

def test_invalid_quote(api, request_data, candidate):
    candidate["quote"] = "없는 원문"

    with patch(
        f"{MODULE}.urlopen",
        return_value=mock_http_response(
            make_response([candidate])
        ),
    ):
        with budget_scope(make_budget()):
            with pytest.raises(FallbackAPIError):
                api(request_data)


def test_disallowed_field(api, request_data, candidate):
    candidate["field"] = "basic_profile.household_size"

    with patch(
        f"{MODULE}.urlopen",
        return_value=mock_http_response(
            make_response([candidate])
        ),
    ):
        with budget_scope(make_budget()):
            with pytest.raises(FallbackAPIError):
                api(request_data)


def test_duplicate_candidates(api, request_data, candidate):
    with patch(
        f"{MODULE}.urlopen",
        return_value=mock_http_response(
            make_response([candidate, candidate])
        ),
    ):
        with budget_scope(make_budget()):
            with pytest.raises(FallbackAPIError):
                api(request_data)


# 6. Network failures

@pytest.mark.parametrize(
    "error",
    [
        TimeoutError("timeout"),
        OSError("network error"),
        ValueError("invalid data"),
    ],
)
def test_network_failure(api, request_data, error):
    with patch(
        f"{MODULE}.urlopen",
        side_effect=error,
    ) as opener:
        with budget_scope(make_budget()):
            with pytest.raises(FallbackAPIError):
                api(request_data)

    assert opener.call_count == 1


# 7. Usage on incomplete response

def test_incomplete_response_usage(api, request_data):
    raw = {
        "status": "incomplete",
        "usage": {
            "input_tokens": 100,
            "output_tokens": 200,
            "total_tokens": 300,
        },
    }

    with patch(
        f"{MODULE}.urlopen",
        return_value=mock_http_response(raw),
    ):
        with budget_scope(make_budget()):
            with pytest.raises(
                FallbackAPIError,
                match="FALLBACK_RESPONSE_INCOMPLETE",
            ):
                api(request_data)

    assert api.usage[0]["total_tokens"] == 300


def test_invalid_usage_values(api, request_data):
    raw = make_response([])
    raw["usage"] = {
        "input_tokens": -1,
        "output_tokens": True,
        "total_tokens": "100",
    }

    with patch(
        f"{MODULE}.urlopen",
        return_value=mock_http_response(raw),
    ):
        with budget_scope(make_budget()):
            api(request_data)

    assert api.usage == [{}]
