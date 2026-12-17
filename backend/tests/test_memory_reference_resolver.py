from copy import deepcopy

import pytest

from agent.memory.memory_reference_resolver import (
    resolve_memory_reference,
)


def memory(
    name="청년희망적금",
    candidate_id="product_01",
    source_ref="advice_01",
):
    return {
        "memory_type": "recommendation",
        "source_ref": source_ref,
        "metadata": {
            "recommendations": [{
                "candidate_id": candidate_id,
                "name": name,
                "institution_name": "테스트은행",
            }],
        },
    }


def resolve(reference, *items):
    return resolve_memory_reference(
        reference,
        list(items),
    )


def test_explicit_product_name():
    result = resolve(
        "지난번 추천한 청년희망적금",
        memory(),
    )

    assert result["reference_status"] == "resolved"
    assert "청년희망적금" in result["reference_summary"]


def test_whitespace_normalization():
    result = resolve(
        "청년 희망 적금",
        memory(),
    )

    assert result["reference_status"] == "resolved"


def test_unknown_product():
    result = resolve(
        "다른은행 적금",
        memory(),
    )

    assert result["reference_status"] == "unresolved"


def test_generic_reference_not_resolved():
    result = resolve(
        "지난번 추천한 적금",
        memory(),
    )

    assert result["reference_status"] == "unresolved"


def test_multiple_matching_products():
    result = resolve(
        "청년희망적금",
        memory(candidate_id="product_01"),
        memory(candidate_id="product_02"),
    )

    assert result["reference_status"] == "unresolved"


def test_multiple_historical_recommendations():
    result = resolve(
        "청년희망적금",
        memory(source_ref="advice_01"),
        memory(source_ref="advice_02"),
    )

    assert result["reference_status"] == "unresolved"


def test_duplicate_record_deduplicated():
    item = memory()

    result = resolve(
        "청년희망적금",
        item,
        deepcopy(item),
    )

    assert result["reference_status"] == "resolved"


def test_summary_is_not_product_identity():
    item = memory()
    item["memory_type"] = "consultation_summary"

    result = resolve(
        "청년희망적금",
        item,
    )

    assert result["reference_status"] == "unresolved"


def test_missing_metadata():
    item = memory()
    item.pop("metadata")

    result = resolve(
        "청년희망적금",
        item,
    )

    assert result["reference_status"] == "unresolved"


@pytest.mark.parametrize("reference", [
    "",
    " ",
    None,
])
def test_empty_reference(reference):
    result = resolve(reference, memory())

    assert result["reference_status"] == "unresolved"


def test_no_memories():
    assert resolve(
        "청년희망적금"
    )["reference_status"] == "unresolved"


def test_generic_product_name_rejected():
    result = resolve(
        "지난번 금융상품",
        memory(name="금융상품"),
    )

    assert result["reference_status"] == "unresolved"


def test_current_conditions_not_guaranteed():
    result = resolve(
        "청년희망적금",
        memory(),
    )

    assert "재확인" in result["reference_summary"]


def test_input_not_mutated():
    item = memory()
    original = deepcopy(item)

    resolve("청년희망적금", item)

    assert item == original
