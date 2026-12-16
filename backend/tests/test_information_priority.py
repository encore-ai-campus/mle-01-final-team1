from copy import deepcopy

import pytest

from agent.profile.information_priority import (
    resolve_information_priority,
)


INCOME = "financial_profile.monthly_net_income_krw"
ASSETS = "financial_profile.total_assets_krw"

GLOBAL = {"scope_type": "global"}

SCENARIO = {
    "scope_type": "scenario",
    "scope_id": "scenario-1",
}


def observation(
    value=None,
    *,
    field=INCOME,
    source="profile_db",
    status="available",
    scope=None,
):
    result = {
        "field": field,
        "scope": deepcopy(
            GLOBAL if scope is None else scope
        ),
        "status": status,
    }

    if source is not None:
        result["source"] = source

    if status == "available":
        result["value"] = value

    return result


def resolve(*items):
    return resolve_information_priority(list(items))


# 1. Information source priority

@pytest.mark.parametrize("old_source,new_source", [
    ("profile_db", "current_consultation"),
    ("profile_db", "user_input"),
    ("current_consultation", "user_input"),
])
@pytest.mark.parametrize("reverse", [False, True])
def test_source_priority(old_source, new_source, reverse):
    items = [
        observation(2000000, source=old_source),
        observation(3000000, source=new_source),
    ]

    if reverse:
        items.reverse()

    result = resolve(*items)

    assert len(result) == 1
    assert result[0]["value"] == 3000000
    assert result[0]["source"] == new_source


@pytest.mark.parametrize("source", [
    "profile_db",
    "current_consultation",
    "user_input",
])
def test_scenario_value_priority(source):
    result = resolve(
        observation(
            2000000,
            source=source,
            scope=SCENARIO,
        ),
        observation(
            4000000,
            source="temporary_scenario",
            scope=SCENARIO,
        ),
    )

    assert result[0]["value"] == 4000000


# 2. Duplicate and conflicting information

@pytest.mark.parametrize("source", [
    "profile_db",
    "current_consultation",
    "user_input",
])
def test_same_value_deduplicated(source):
    result = resolve(
        observation(3000000, source=source),
        observation(3000000, source=source),
    )

    assert len(result) == 1
    assert result[0]["value"] == 3000000


@pytest.mark.parametrize("source", [
    "profile_db",
    "current_consultation",
    "user_input",
])
def test_same_priority_conflict(source):
    result = resolve(
        observation(2000000, source=source),
        observation(3000000, source=source),
    )

    assert len(result) == 1
    assert result[0]["status"] == "ambiguous"
    assert result[0]["reason"] == "conflicting_information"
    assert "value" not in result[0]


def test_lower_priority_conflict_does_not_block():
    result = resolve(
        observation(2000000),
        observation(2500000),
        observation(3000000, source="user_input"),
    )

    assert result[0]["value"] == 3000000


# 3. Unresolved or declined information

@pytest.mark.parametrize("status", [
    "ambiguous",
    "invalid",
    "declined",
])
def test_new_unresolved_information_blocks_old_value(status):
    result = resolve(
        observation(2000000),
        observation(
            source="user_input",
            status=status,
        ),
    )

    assert result[0]["status"] == status
    assert "value" not in result[0]


@pytest.mark.parametrize("status", [
    "ambiguous",
    "invalid",
    "declined",
])
def test_new_valid_value_overrides_old_status(status):
    result = resolve(
        observation(
            source="current_consultation",
            status=status,
        ),
        observation(
            3000000,
            source="user_input",
        ),
    )

    assert result[0]["status"] == "available"
    assert result[0]["value"] == 3000000


@pytest.mark.parametrize("status", [
    "missing",
    "not_loaded",
    "failed",
])
def test_database_failure_preserves_current_value(status):
    result = resolve(
        observation(status=status),
        observation(
            3000000,
            source="user_input",
        ),
    )

    assert result[0]["value"] == 3000000


@pytest.mark.parametrize("status", [
    "ambiguous",
    "invalid",
    "declined",
    "failed",
    "not_loaded",
])
def test_unavailable_status_priority(status):
    result = resolve(
        observation(status="missing"),
        observation(
            source=None,
            status=status,
        ),
    )

    assert result[0]["status"] == status


# 4. Scope isolation

def test_global_and_scenario_are_separate():
    result = resolve(
        observation(3000000),
        observation(
            4000000,
            source="temporary_scenario",
            scope=SCENARIO,
        ),
    )

    assert len(result) == 2
    assert result[0]["value"] == 3000000
    assert result[1]["value"] == 4000000


@pytest.mark.parametrize("scope_type", [
    "consultation",
    "scenario",
    "task",
])
def test_different_scope_ids_are_separate(scope_type):
    result = resolve(
        observation(
            2000000,
            source="user_input",
            scope={
                "scope_type": scope_type,
                "scope_id": "scope-1",
            },
        ),
        observation(
            3000000,
            source="user_input",
            scope={
                "scope_type": scope_type,
                "scope_id": "scope-2",
            },
        ),
    )

    assert len(result) == 2


def test_different_fields_are_separate():
    result = resolve(
        observation(3000000),
        observation(10000000, field=ASSETS),
    )

    assert len(result) == 2


def test_temporary_information_requires_scenario():
    with pytest.raises(
        ValueError,
        match="Temporary information requires scenario scope",
    ):
        resolve(
            observation(
                3000000,
                source="temporary_scenario",
            )
        )


# 5. Input safety

def test_empty_observations():
    assert resolve() == []


@pytest.mark.parametrize("invalid", [None, {}, "invalid", 1])
def test_invalid_observation_container(invalid):
    with pytest.raises(ValueError):
        resolve_information_priority(invalid)


def test_available_information_requires_source():
    with pytest.raises(ValueError):
        resolve(
            observation(3000000, source=None)
        )


def test_available_information_requires_valid_value():
    with pytest.raises(ValueError):
        resolve(
            observation(-3000000)
        )


def test_input_not_modified():
    items = [
        observation(2000000),
        observation(3000000, source="user_input"),
    ]

    original = deepcopy(items)

    resolve_information_priority(items)

    assert items == original


def test_result_is_independent_copy():
    item = observation(3000000)

    result = resolve(item)

    result[0]["value"] = 5000000

    assert item["value"] == 3000000
