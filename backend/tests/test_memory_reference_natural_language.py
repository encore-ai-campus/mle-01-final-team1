import pytest

from agent.memory.memory_reference_strategy import (
    select_reference_strategy,
)


@pytest.mark.parametrize("question,expected", [
    ("\uc9c0\ub09c\ubc88 \uc801\uae08", "savings"),
    ("\uc9c0\ub09c\ubc88 \ucd94\ucc9c\ud55c \uc801\uae08", "savings"),
    ("\uc9c0\ub09c\ubc88\uc5d0 \ucd94\ucc9c\ubc1b\uc558\ub358 \uc801\uae08 \uc0c1\ud488\uc774 \ubb50\uc600\uc9c0?", "savings"),
    ("\uc800\ubc88\uc5d0 \ucd94\ucc9c\ubc1b\uc740 \uc801\uae08 \ubb50\uc600\uc5b4?", "savings"),
    ("\uc9c0\ub09c\ubc88 \uc608\uae08", "deposit"),
    ("\uc9c0\ub09c\ubc88 \uc801\uae08 \ub9d0\uace0 \ub2e4\ub978 \uc801\uae08", None),
])
def test_natural_language_memory_reference(question, expected):
    strategy = select_reference_strategy(question)

    if expected is None:
        assert strategy == {}
    else:
        assert strategy["kind"] == "latest_recommendation"
        assert strategy["recommendation_category"] == expected
        assert strategy["memory_types"] == ["recommendation"]
        assert strategy["latest"] is True
