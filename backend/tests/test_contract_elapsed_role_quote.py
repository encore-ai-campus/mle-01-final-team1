"""A paid duration that recurs elsewhere ("앞으로 N년 뒤") keeps its role in the quote."""
from agent.consultation.scope import contract_inputs
from agent.profile.scoped_consultation_adapter import extract_scoped_consultation_information
from agent.supervisor.context.intake import extract

SWITCH = "contract_switch"
TEXT = ("현재 하늘 자유적금에 매월 20만 원씩 2년 동안 납입했고 원금은 480만 원이에요. "
        "원래 3년짜리 적금이고 약정금리는 연 3.8%예요. "
        "중도해지 이율은 연 1.5%로 가정해 주세요. "
        "앞으로 2년 뒤 자산 기준으로 유지와 해지 중 무엇이 나을까요?")


def test_intake_keeps_role_phrase_for_repeated_period():
    facts = extract(TEXT, SWITCH)
    assert facts["contract_elapsed_months"]["value"] == 24
    assert facts["contract_elapsed_months"]["quote"] == "2년 동안 납입"
    assert facts["horizon_months"]["value"] == 24
    assert facts["horizon_months"]["quote"] == "앞으로 2년 뒤"
    # A period stated once keeps its bare quote.
    assert facts["contract_term_months"]["quote"] == "3년"


def test_unique_period_quote_unchanged():
    facts = extract("지금 별빛 적금에 매달 15만 원씩 5개월 동안 납입했어요. 원래 12개월짜리 적금이에요.", SWITCH)
    assert facts["contract_elapsed_months"] == {"value": 5, "quote": "5개월", "source": "user_reported"}


def test_contract_inputs_role_covers_paid_duration():
    text = ("지금 하늘 정기적금에 매달 20만 원씩 1년 동안 넣어서 원금 240만 원을 모았어요. "
            "원래 2년짜리 적금이고 약정금리는 연 3.5%예요. 해지하면 앞으로 1년 뒤 자산이 어떻게 될까요?")
    row = contract_inputs(text, "turn_a")["contract_elapsed_months"]
    assert row["value"] == 12
    assert text.count(row["quote"]) == 1 and row["quote"].startswith("1년 동안")


def test_scoped_observation_binds_elapsed_months():
    req = {
        "user_text": TEXT,
        "turn_id": "turn_b",
        "objectives": [{"scope": f"template:{SWITCH}", "objective": SWITCH, "quote": TEXT, "constraints": []}],
        "internal_request": {"information_requests": [
            {"field": name, "requirement": "required", "scope": {"scope_type": "task", "scope_id": SWITCH}}
            for name in ("contract_elapsed_months", "contract_term_months", "horizon_months")]},
    }
    found = {row["field"]: row for row in extract_scoped_consultation_information(req)}
    assert found["contract_elapsed_months"]["value"] == 24
    assert found["contract_term_months"]["value"] == 36
    assert found["horizon_months"]["value"] == 24
