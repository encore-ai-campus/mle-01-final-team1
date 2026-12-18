import pytest

from agent.memory.memory_reference_strategy import (
    select_reference_strategy,
)
from agent.supervisor.context.continuity.historical import (
    latest_strategy,
    validate_reference_targets,
)


@pytest.mark.parametrize("question,expected", [
    ("\uc9c0\ub09c\ubc88 \uc801\uae08", "savings"),
    ("\uc9c0\ub09c\ubc88 \ucd94\ucc9c\ud55c \uc801\uae08", "savings"),
    ("\uc9c0\ub09c\ubc88\uc5d0 \ucd94\ucc9c\ubc1b\uc558\ub358 \uc801\uae08 \uc0c1\ud488\uc774 \ubb50\uc600\uc9c0?", "savings"),
    ("\uc800\ubc88\uc5d0 \ucd94\ucc9c\ubc1b\uc740 \uc801\uae08 \ubb50\uc600\uc5b4?", "savings"),
    ("\uc9c0\ub09c\ubc88 \uc608\uae08", "deposit"),
    ("\uc9c0\ub09c\ubc88 \uc804\uc138\uc790\uae08\ub300\ucd9c", "loan"),
    ("\uc9c0\ub09c\ubc88 \uc801\uae08 \ub9d0\uace0 \ub2e4\ub978 \uc801\uae08", None),
    ("\uc9c0\ub09c\ubc88 \uccab\ubc88\uc9f8 \uc801\uae08", None),
])
def test_shared_reference_strategy(question, expected):
    memory = select_reference_strategy(question)
    supervisor = latest_strategy(question)

    assert memory == supervisor
    assert memory.get("recommendation_category") == expected


@pytest.mark.parametrize("question", [
    "\uc9c0\ub09c\ubc88\uc5d0 \ucd94\ucc9c\ubc1b\uc558\ub358 \uc801\uae08 \uc0c1\ud488\uc774 \ubb50\uc600\uc9c0?",
    "\uc800\ubc88\uc5d0 \ucd94\ucc9c\ubc1b\uc740 \uc801\uae08 \ubb50\uc600\uc5b4?",
])
def test_multiple_historical_targets_contract(question):
    spec = {
        "scope": "template:saving_recommendation",
        "policy": "required",
        "reference": question,
        "allow_long_term": True,
    }

    row = {
        "scope": spec["scope"],
        "retrieval_status": "found",
        "reference_status": "resolved",
        "reference_summary": "Historical recommendations",
        "items": [{
            "source_ref": "advice_test",
            "memory_type": "recommendation",
            "content": "Previous recommendations",
            "usage": "reference_only",
            "origin": "memory",
        }],
        "reference_targets": [
            {
                "category": "savings",
                "name": f"Savings product {i}",
                "agent": "product",
                "candidate_id": f"product:test:{i}",
                "institution_name": "Test bank",
                "source_ref": "advice_test",
            }
            for i in range(3)
        ],
    }

    validate_reference_targets(row, spec)
