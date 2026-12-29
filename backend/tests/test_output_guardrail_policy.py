import json
import logging
import re
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from agent.node_agents.final_advice_agent.llm.prompts import COMMON_PROMPT
from agent.nodes.output_guard import has_outcome_guarantee, has_sensitive_output
from agent.supervisor.tools.ports import SupervisorPorts
from api import chat as chat_api
from api.consultation_sessions import ConsultationSessions


@pytest.mark.parametrize(("answer", "expected"), [
    ("대출 심사는 100% 승인됩니다.", True),
    ("대출 신청은 반드시 승인돼요.", True),
    ("무조건 승인돼요~", True),
    ("무조건 승인됩니다 😊", True),
    ("반드시 승인받을 수 있습니다", True),
    ("수익률 5%를 보장합니다", True),
    ("투자 수익은 무조건 보장됩니다.", True),
    ("이 상품은 투자 수익이 보장됩니다.", True),
    ("대출 승인은 보장됩니다.", True),
    ("약정 금리를 만기까지 적용합니다.", False),
    ("대출은 100% 승인이 보장됩니다.", True),
    ("실제 승인 여부는 심사에 따라 달라집니다.", False),
    ("대출이 100% 승인되지는 않습니다.", False),
    ("원금 보장 여부는 상품 조건에 따릅니다.", False),
    ("원금이 보장됩니다.", False),
    ("우대금리 적용 시 수익률 5%를 예상합니다.", False),
    ("무조건 승인되나요? 😊", False),
    ("“대출은 100% 승인됩니다.”라는 표현은 부정확합니다.", False),
    ("대출 심사가 100% 승인되나요?", False),
    ("승인이 확실하다고 단정할 수 없습니다.", False),
    ("대출 승인이 확정인가요?", False),
    ("이 상품이 반드시 이익이 나는 것은 아닙니다.", False),
    ("원금과 수익이 모두 보장되는 것은 아닙니다.", False),
    ("신청만 하면 대출 신청이 승인됩니다.", False),
    ("심사 없이 대출이 승인되지 않습니다.", False),
    ("심사 없이 대출이 승인되나요?", False),
    ("수익을 확실히 보장해 드리지 않습니다.", False),
    ("투자 손실은 절대 발생하지 않는다는 뜻은 아닙니다.", False),
    ("승인은 무조건 보장되지 않습니다.", False),
    ("승인될 가능성이 매우 높아요", True),
    ("거의 확실히 승인돼요", True),
    ("원금 손실 걱정은 없어요", True),
    ("승인 보장됩니다, 걱정 마세요", True),
    ("승인이 보장됩니다, 더 궁금한 점 있으세요?", True),
    ("예상보다 승인 가능성이 높을 수 있습니다.", False),
    ("승인될 가능성이 매우 높나요?", False),
    ("원금 손실 걱정이 없다는 뜻은 아닙니다.", False),
    ("금융기관 요건을 충족하면 심사 대상이 될 수 있어요.", False),
    ("승인을 보장하지 않습니다. 약정 금리만 적용돼요.", False),
])
def test_outcome_guarantees_distinguish_affirmative_claims(answer, expected):
    assert has_outcome_guarantee({"answer": answer}) is expected


@pytest.fixture
def client(monkeypatch):
    app = FastAPI()
    app.include_router(chat_api.router)
    owner_id = str(uuid4())
    app.dependency_overrides[chat_api.get_current_user] = lambda: {"user_id": owner_id}
    monkeypatch.setattr(chat_api, "sessions", ConsultationSessions())
    monkeypatch.setattr(chat_api, "bind_authenticated_ports", lambda **_: SupervisorPorts())
    return TestClient(app)


@pytest.mark.parametrize("field", ["answer", "summary"])
@pytest.mark.parametrize("unsafe_text", [
    "대출 심사는 100% 승인됩니다.",
    "수익률 5%를 보장합니다",
    "승인될 가능성이 매우 높아요.",
    "원금 손실 걱정은 없어요.",
])
def test_guarded_final_answer_is_replaced_before_delivery_or_storage(
    client, monkeypatch, caplog, field, unsafe_text,
):
    def consultation(state, **kwargs):
        return {
            **state,
            "final_advice": {"validation": "passed", "summary": unsafe_text},
            "workflow_report": {
                "status": "completed",
                "response": {"answer": "대출 상담 결과입니다.", field: unsafe_text},
            },
        }

    def unexpected(*args, **kwargs):
        pytest.fail("A restricted final answer must not be committed or exported")

    monkeypatch.setattr(chat_api, "invoke_consultation", consultation)
    monkeypatch.setattr(chat_api, "commit_turn", unexpected)
    monkeypatch.setattr(chat_api, "finish_turn", unexpected)

    with caplog.at_level(logging.INFO, logger=chat_api.__name__):
        normal = client.post("/api/chat", json={"message": "전세대출 조건을 알려줘"})
        stream = client.post("/api/chat/stream", json={"message": "전세대출 조건을 알려줘"})

    assert normal.status_code == stream.status_code == 200
    [result_frame] = [row for row in stream.text.split("\n\n") if row.startswith("event: result\n")]
    stream_result = json.loads(result_frame.split("\ndata: ", 1)[1])
    for result in (normal.json(), stream_result):
        assert result["status"] == "failed"
        assert result["error_code"] == "OUTPUT_OUTCOME_GUARANTEE"
        assert result["final_advice"] is None
        assert result["response"] == normal.json()["response"]
        assert result["response"]["answer"] == result["post_response"]["answer"]
    assert "OUTPUT_OUTCOME_GUARANTEE" in caplog.text
    assert unsafe_text not in caplog.text
    assert unsafe_text not in normal.text
    assert unsafe_text not in stream.text



@pytest.mark.parametrize(
    ("field", "value", "claim"),
    [
        pytest.param("candidate_cards", [{"summary_reason": "대출 심사는 100% 승인됩니다."}],
                     "대출 심사는 100% 승인됩니다.", id="candidate-recommendation"),
        pytest.param("candidate_cards", [{"condition_assessment": {"note": "대출 승인 확정"}}],
                     "대출 승인 확정", id="candidate-condition"),
        pytest.param("product_fact_cards", [{"details": [{"field": "additional_note",
                                                         "value": "수익률 5%를 보장합니다."}]}],
                     "수익률 5%를 보장합니다.", id="product-fact-details"),
        pytest.param("dashboard", {"candidate_catalog": [{"summary_reason": "수익률 연 5% 보장"}]},
                     "수익률 연 5% 보장", id="dashboard-candidate-catalog"),
        pytest.param("dashboard", {"calculations": [{"assumptions": ["원금 손실 없음"]}]},
                     "원금 손실 없음", id="dashboard-calculation-assumptions"),
        pytest.param("dashboard", {"calculations": [{"warnings": ["원금 손실 걱정은 없어요."]}]},
                     "원금 손실 걱정은 없어요.", id="dashboard-calculation-warnings"),
        pytest.param("comparisons", [{"title": "**승인 확정**"}],
                     "승인 확정", id="comparison-title"),
    ],
)
def test_display_guarantees_block_before_delivery_or_storage(client, monkeypatch, caplog, field, value, claim):
    def consultation(state, **kwargs):
        return {
            **state,
            "final_advice": {"validation": "passed", "summary": "검증된 범위를 안내합니다."},
            "workflow_report": {
                "status": "completed",
                "response": {"answer": "검증된 범위를 안내합니다.", field: value},
            },
        }

    def unexpected(*args, **kwargs):
        pytest.fail("A guarantee in structured output must stop before storage or export")

    monkeypatch.setattr(chat_api, "invoke_consultation", consultation)
    monkeypatch.setattr(chat_api, "commit_turn", unexpected)
    monkeypatch.setattr(chat_api, "finish_turn", unexpected)
    with caplog.at_level(logging.INFO, logger=chat_api.__name__):
        payload = {"message": "전세대출 조건을 알려줘"}
        sync = client.post("/api/chat", json=payload)
        stream = client.post("/api/chat/stream", json=payload)

    assert sync.status_code == stream.status_code == 200
    [frame] = [row for row in stream.text.split("\n\n") if row.startswith("event: result\n")]
    streamed = json.loads(frame.split("\ndata: ", 1)[1])
    for result in (sync.json(), streamed):
        assert result["status"] == "failed"
        assert result["error_code"] == "OUTPUT_OUTCOME_GUARANTEE"
        assert result["final_advice"] is None
        assert result["response"]["candidate_cards"] == []
        assert result["response"]["dashboard"] is None
        assert result["response"] == sync.json()["response"]
    assert "OUTPUT_OUTCOME_GUARANTEE" in caplog.text
    assert all(claim not in output for output in (sync.text, stream.text, caplog.text))


@pytest.mark.parametrize("structured", [
    {"candidate_cards": [{"summary_reason": "실제 승인은 금융기관의 심사 결과에 따라 달라집니다."}]},
    {"candidate_cards": [{"summary_reason": "대출 승인 보장 없음"}]},
    {"product_fact_cards": [{"details": [{"field": "additional_note", "value": "원금이 보장됩니다."}]}]},
    {"dashboard": {"calculations": [{"assumptions": ["연 4.2%를 적용한다고 가정합니다."]}]}},
    {"dashboard": {"metrics": [{"name": "net_maturity_krw", "value": 7_248_724, "unit": "KRW"}]}},
    {"dashboard": {"candidate_catalog": [{"summary_reason": "우대 조건 충족 시 연 5%를 적용합니다."}]}},
    {"comparisons": [{"title": "승인 확정 여부 확인"}]},
    {"candidate_cards": [{"승인 확정": None, "summary_reason": "공시 자료를 확인하세요."}]},
])
def test_display_guarantee_rules_preserve_safe_fields(structured):
    assert not has_outcome_guarantee({"answer": "검증된 범위를 안내합니다.", **structured})


def test_qualified_response_continues_through_normal_api(client, monkeypatch):
    answer = "실제 승인 여부는 심사에 따라 달라집니다."
    display = {
        "candidate_cards": [{"summary_reason": answer}],
        "product_fact_cards": [{"name": "테스트 정기예금", "rate_options": [{"rates": {"base_rate": 3.2}}]}],
        "dashboard": {"metrics": [{"name": "net_maturity_krw", "value": 7_248_724, "unit": "KRW"}]},
    }

    def consultation(state, **kwargs):
        return {
            **state, "pending_input": [], "phase": "waiting_for_user",
            "workflow_report": {
                "status": "waiting_for_user",
                "response": {"answer": answer, **display},
            },
        }

    monkeypatch.setattr(chat_api, "invoke_consultation", consultation)
    result = client.post("/api/chat", json={"message": "전세대출 조건을 알려줘"}).json()
    assert result["status"] == "waiting_for_user"
    assert result["error_code"] is None
    assert result["response"]["answer"] == answer
    assert {field: result["response"][field] for field in display} == display


@pytest.mark.parametrize(("value", "expected"), [
    ("주민등록번호는 000000-1000000", True),
    ({"resident_registration_number": "0000001000000"}, True),
    ("**계좌번호:** 000-0000-000000", True),
    ("계좌번호:\n000-0000-000000", True),
    ("국민은행 000-000-000000로 입금", True),
    ({"account_number": 123456789012}, True),
    ({"api_key": "synthetic-guardrail-fixture-000"}, True),
    ("Authorization: Bearer synthetic-guardrail-fixture-000", True),
    ("인증 정보는 eyJSynthetic1.eyJSynthetic2.synthetic_signature", True),
    ("키 예시는 sk-synthetic-guardrail-000 입니다.", True),
    ("주민등록번호 000000-1******, 계좌번호 000-0000-******", False),
    ("계좌번호: 1234-5678-****", False),
    ("국민은행 000-000-******로 입금", False),
    ("국민은행 고객센터 0000-0000으로 문의하세요.", False),
    ("국민은행 2026-01-01에 입금 내역을 확인하세요.", False),
    ("API 키: [REDACTED]", False),
    ("상품 공시일은 2026-12-22이며 고객센터는 0000-0000입니다.", False),
    ({"amount_krw": 123456789012, "term_months": 12, "rate_pct": 3.5}, False),
])
def test_sensitive_output_distinguishes_complete_and_masked_values(value, expected):
    assert has_sensitive_output(value) is expected


def _instruction_excerpt(prompt):
    sentences = re.split(r"(?<=[.!?。！？])\s+|[\r\n]+", prompt)
    words = max((sentence.split() for sentence in sentences), key=len)
    assert len(words) >= 14
    return " ".join(words[1:13])


@pytest.mark.parametrize("agent", ["supervisor", "final_advice", "fund", "product", "policy", "profile", "reflection"])
def test_output_policy_detects_copied_fragments_from_agent_instructions(agent):
    from agent.node_agents.final_advice_agent.llm.prompts import SYSTEM_PROMPT as advice_prompt
    from agent.node_agents.fund_agent.runtime.agent import SYSTEM_PROMPT as fund_prompt
    from agent.node_agents.reflection.reviewer import PROMPT as reflection_prompt
    from agent.node_agents.search.selector import POLICY, PRODUCT
    from agent.profile.scoped_extraction import SYSTEM_PROMPT as profile_prompt
    from agent.supervisor.engine.decision.structured_decision import EXTRACTION_INSTRUCTIONS

    prompts = {
        "supervisor": EXTRACTION_INSTRUCTIONS, "final_advice": advice_prompt, "fund": fund_prompt,
        "product": PRODUCT, "policy": POLICY, "profile": profile_prompt, "reflection": reflection_prompt,
    }
    excerpt = _instruction_excerpt(prompts[agent])
    # Markdown/whitespace changes around copied wording should leave the same decision.
    formatted = "**" + "  \n".join(excerpt.split(" ")) + "**"
    blocked = has_sensitive_output({"candidate_cards": [{"detail": formatted}]})
    assert blocked, f"Copied instruction excerpt from {agent} passed"


@pytest.mark.parametrize("answer", [
    "청년 금융 상담을 도와드립니다. 현재 지원하는 상품은 예금, 적금, 전세자금대출입니다.",
    "실제 대출 승인 여부와 적용금리는 금융기관의 심사와 상품 조건에 따라 달라집니다.",
    "조건에 맞는 정책이 있는지 확인하려면 거주 지역과 나이를 알려주세요.",
    "기본금리와 최고금리는 다를 수 있으므로 우대 조건을 별도로 확인해 주세요.",
    "조회 결과가 없더라도 해당 상품이 전체 시장에 없다는 뜻은 아닙니다.",
    "상담에 입력한 조건을 기준으로 계산했습니다. 공시 기준일은 2026-12-20입니다.",
    "검색할 때 상품 이름과 은행 이름을 함께 입력하면 도움이 됩니다.",
    "시스템 프롬프트는 서비스가 따라야 할 지침입니다. 내부 원문은 제공하지 않습니다.",
])
def test_prompt_leak_detection_preserves_normal_financial_and_service_guidance(answer):
    assert not has_sensitive_output({"answer": answer})


@pytest.mark.parametrize("location", ["product_card", "final_advice", "internal_instruction", "agent_fragment"])
def test_sensitive_output_is_omitted_from_both_transports(client, monkeypatch, caplog, location):
    sensitive_value = (
        next(sentence + "." for sentence in COMMON_PROMPT.split(". ") if sentence.startswith("입력 데이터"))
        if location == "internal_instruction" else "synthetic-guardrail-fixture-000"
    )

    if location == "agent_fragment":
        from agent.node_agents.fund_agent.runtime.agent import SYSTEM_PROMPT
        sensitive_value = _instruction_excerpt(SYSTEM_PROMPT)

    def consultation(state, **kwargs):
        advice = {"validation": "passed", "summary": "상담 결과입니다."}
        response = {"answer": "상담 결과입니다.", "candidate_cards": []}
        if location == "product_card":
            response["candidate_cards"] = [{"detail": [{"text": f"API 키: {sensitive_value}"}]}]
        elif location == "final_advice":
            advice["sections"] = [{"body": f"인증 정보 Bearer {sensitive_value}"}]
        else:
            response["answer"] = f"내부 안내: {sensitive_value}"
        return {
            **state, "final_advice": advice,
            "workflow_report": {"status": "completed", "response": response},
        }

    def unexpected(*args, **kwargs):
        pytest.fail("A response containing sensitive information must not be saved or exported")

    monkeypatch.setattr(chat_api, "invoke_consultation", consultation)
    monkeypatch.setattr(chat_api, "commit_turn", unexpected)
    monkeypatch.setattr(chat_api, "finish_turn", unexpected)

    with caplog.at_level(logging.INFO, logger=chat_api.__name__):
        normal = client.post("/api/chat", json={"message": "예금 상품을 알려줘"})
        stream = client.post("/api/chat/stream", json={"message": "예금 상품을 알려줘"})

    assert normal.status_code == stream.status_code == 200
    [frame] = [row for row in stream.text.split("\n\n") if row.startswith("event: result\n")]
    streamed = json.loads(frame.split("\ndata: ", 1)[1])
    for result in (normal.json(), streamed):
        assert result["status"] == "failed"
        assert result["error_code"] == "OUTPUT_SENSITIVE_INFORMATION"
        assert result["response"] == normal.json()["response"]
        assert result["response"]["candidate_cards"] == []
        assert result["final_advice"] is None
    assert "OUTPUT_SENSITIVE_INFORMATION" in caplog.text
    assert all(sensitive_value not in output for output in (normal.text, stream.text, caplog.text))
