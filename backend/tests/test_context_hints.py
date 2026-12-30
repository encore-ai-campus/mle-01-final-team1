from agent.consultation.context_hints import build_context_hints, validate_context_hints


def test_hints_are_source_grounded_and_advisory_only():
    text = "예금 말고 적금으로 매달 20만원 정도 넣고, 2년 이상이면 계산해줘."
    hints = build_context_hints(text)
    assert hints
    assert all(text[row["start"]:row["end"]] == row["quote"] for row in hints)
    assert {row["kind"] for row in hints} >= {
        "contrast_or_revision", "numeric_qualifier",
    }


def test_hint_absence_does_not_require_special_treatment():
    assert build_context_hints("매달 20만원씩 2년 적금 추천") == []


def test_hint_validation_rejects_changed_quote_and_offset():
    text = "월 20만원 말고 30만원으로 해줘."
    hints = build_context_hints(text)
    assert validate_context_hints(text, hints) == hints
    forged = [dict(hints[0], quote="다른 값")]
    try:
        validate_context_hints(text, forged)
    except ValueError:
        pass
    else:
        raise AssertionError("forged hint must be rejected")


def test_hint_validation_rejects_unknown_fields():
    text = "가정으로 20만원 계산해줘."
    hints = build_context_hints(text)
    forged = [dict(hints[0], decision="reject")]
    try:
        validate_context_hints(text, forged)
    except ValueError:
        pass
    else:
        raise AssertionError("unknown hint fields must be rejected")


def test_hint_generation_does_not_modify_original_text():
    text = "월 30만원 말고 20만원, 2년 정도로 해줘."
    original = text[:]
    build_context_hints(text)
    assert text == original


def test_multiple_markers_are_bounded():
    text = " ".join(["가정", "말고", "대신", "정도"] * 20)
    assert len(build_context_hints(text)) <= 32
