"""New field proofs and conservative refusal/storage boundaries; no APIs/DB."""
from copy import deepcopy
from unittest.mock import patch

import pytest

from agent.profile.evidence_validation import verify_information_evidence
from agent.profile.information_normalizer import normalize_information
from agent.profile.information_resolution import resolve_processed_information
from agent.profile.semantic_evidence import CONSULTATION_VERIFIED


def check(text, field, value, quote=None, **labels):
    information = normalize_information({
        "field": field, "raw_value": value, "quote": quote or text,
        "method": "llm", "subject": "self", "context": "actual",
        "assertion": "statement", "turn_id": "t", **labels,
    }, user_text=text, turn_id="t")
    evidence = verify_information_evidence(information,user_text=text,turn_id="t")
    return {"information": information, "evidence": evidence}


@pytest.mark.parametrize("field,value,text,quote", [
    ("basic_profile.age", 47, "제 연령은 만 마흔일곱입니다.", "마흔일곱"),
    ("basic_profile.age", 30, "제 만 나이가 서른이 됐어요.", "서른"),
    ("basic_profile.age", 61, "제 나이를 글로 쓰자면 예순하나입니다.", "예순하나"),
    ("financial_profile.monthly_net_income_krw", 4150000, "공제를 마친 월 지급액은 415만원입니다.", "415만원"),
    ("financial_profile.annual_gross_income_krw", 72000000, "제 연간 급여는 공제 전 7200만원입니다.", "7200만원"),
    ("financial_profile.reported_monthly_savings_capacity_krw", 650000, "매달 저축 가능한 여유는 65만원입니다.", "65만원"),
    ("basic_profile.employment_status", "job_seeking", "저는 이력서를 제출하며 일자리를 찾고 있습니다.", "이력서를 제출"),
    ("basic_profile.employment_status", "self_employed", "저는 개인 사업자로 일하고 있습니다.", "개인 사업자"),
    ("basic_profile.region_sido", "세종특별자치시", "실거주 주소는 세종특별자치시입니다.", "세종특별자치시"),
    ("basic_profile.household_size", 5, "등본상 동일 가구의 총 인원은 다섯입니다.", "다섯"),
])
def test_field_proofs_do_not_call_the_rule_extractor(field,value,text,quote):
    # Forcing no legacy candidates proves these checks are independent of the
    # candidate extractor, rather than more extraction cases in disguise.
    with patch("agent.profile.evidence_validation.collect_rule_evidence",return_value=[]):
        result=check(text,field,value,quote)
    assert result["evidence"]=={"status":"verified","reason":CONSULTATION_VERIFIED}
    assert resolve_processed_information(result)["status"]=="consultation_only"


@pytest.mark.parametrize("field,value,text,quote", [
    ("basic_profile.age", 44, "제 나이는 마흔셋입니다.", "마흔셋"),
    ("basic_profile.age", 7, "제 나이는 67세라고 적었습니다.", "7세"),
    ("basic_profile.age", 20, "제 나이는 스물일곱이라고 썼어요.", "스물"),
    ("basic_profile.age", 30, "제 연령은 삼십이 세입니다.", "삼십"),
    ("basic_profile.age", 40, "제 나이는 마흔 즈음입니다.", "마흔"),
    ("basic_profile.age", 25, "예문에 나이가 25세라고 나옵니다.", "25세"),
    ("financial_profile.monthly_net_income_krw", 4150000, "급여는 월 415만원입니다.", "415만원"),
    ("financial_profile.monthly_net_income_krw", 4150000, "세전 월 급여는 415만원입니다.", "415만원"),
    ("financial_profile.monthly_net_income_krw", 415000, "공제 후 월 지급액은 415만원입니다.", "415만원"),
    ("financial_profile.monthly_net_income_krw", 2000000, "월 실수령액은 200만원에서 240만원 사이예요.", "200만원"),
    ("financial_profile.monthly_net_income_krw", 2100000, "월 실수령액은 410만원이고 생활비는 210만원입니다.", "210만원"),
    ("financial_profile.reported_monthly_savings_capacity_krw", 650000, "매달 납입 가능한 적금 계획은 65만원입니다.", "65만원"),
    ("basic_profile.household_size", 1, "혼자 살고 있습니다.", None),
    ("basic_profile.household_size", 5, "정책상 가구원은 저 포함 다섯 명입니다.", "다섯 명"),
    ("basic_profile.employment_status", "job_seeking", "저는 학생입니다.", None),
    ("basic_profile.employment_status", "job_seeking", "저는 이력서를 검토하는 업무를 맡았어요.", None),
    ("basic_profile.employment_status", "student", "제 학생증을 잃어버렸어요.", None),
    ("basic_profile.employment_status", "self_employed", "개인 사업자 대출을 소개해 주세요.", None),
    ("basic_profile.employment_status", "employed", "근로계약일은 내일입니다.", None),
    ("basic_profile.employment_status", "job_seeking", "취준생입니다.", "취준"),
    ("basic_profile.region_sido", "서울특별시", "실거주지는 부산광역시입니다.", "부산광역시"),
    ("basic_profile.region_sido", "광주광역시", "실거주 주소는 광주입니다.", "광주"),
    ("basic_profile.region_sido", "세종특별자치시", "회사 주소는 세종특별자치시입니다.", "세종특별자치시"),
])
def test_bad_or_incomplete_field_proof_is_never_accepted(field,value,text,quote):
    with patch("agent.profile.evidence_validation.collect_rule_evidence",return_value=[]):
        assert check(text,field,value,quote)["evidence"]["status"]!="verified"


@pytest.mark.parametrize("text,labels", [
    ("동생의 연령은 만 마흔일곱입니다.", {}),
    ("제 연령은 만 마흔일곱이라고 가정합니다.", {}),
    ("제 연령은 만 마흔일곱이 아니에요.", {}),
    ("제 연령은 만 마흔일곱으로 정정합니다.", {}),
    ("내년 제 나이가 마흔일곱이 될 거예요.", {}),
    ("예전 나이는 마흔일곱이었습니다.", {}),
    ("제 연령은 만 마흔일곱입니다.", {"subject":"unknown"}),
])
def test_classifier_labels_cannot_override_surface_contradictions(text,labels):
    with patch("agent.profile.evidence_validation.collect_rule_evidence",return_value=[]):
        assert check(text,"basic_profile.age",47,"마흔일곱",**labels)["evidence"]["status"]!="verified"


@pytest.mark.parametrize("labels,status", [
    ({"subject":"other"},"ignored"),
    ({"context":"hypothetical"},"temporary_only"),
    ({"assertion":"negation"},"ignored"),
    ({"assertion":"correction"},"needs_clarification"),
])
def test_existing_resolution_contract_is_unchanged(labels,status):
    texts={"subject":"동생의 나이를 글로 쓰면 예순하나입니다.",
           "context":"제 나이를 예순하나라고 가정합니다.",
           "assertion":"제 나이를 예순하나로 정정합니다." if labels.get("assertion")=="correction" else "제 나이는 예순하나가 아니에요."}
    with patch("agent.profile.evidence_validation.collect_rule_evidence",return_value=[]):
        result=check(texts[next(iter(labels))],"basic_profile.age",61,"예순하나",**labels)
    assert result["evidence"]["status"]=="verified"
    assert resolve_processed_information(result)["status"]==status


def test_exact_income_next_to_uncertain_savings_is_consultation_only():
    text = "공제 후 월 지급액은 415만원이고 매달 저축 가능액은 약 65만원입니다."
    result = check(text, "financial_profile.monthly_net_income_krw", 4150000, "415만원")
    assert result["evidence"]["reason"] == CONSULTATION_VERIFIED
    assert resolve_processed_information(result)["status"] == "consultation_only"
    for field in ("monthly_net_income_krw", "reported_monthly_savings_capacity_krw"):
        assert check(text, "financial_profile." + field, 650000, "65만원")["evidence"]["status"] != "verified"


def test_repeated_quote_stays_unverified_and_no_missing_text_is_reconstructed():
    result=check("나이는 예순하나입니다. 다시 예순하나입니다.","basic_profile.age",61,"예순하나")
    assert result["evidence"]["status"]=="unverified"
    with pytest.raises(ValueError):check("제 나이는 비밀이에요.","basic_profile.age",61,"예순하나")


@pytest.mark.parametrize("allow_save",[False,True])
def test_semantic_consultation_does_not_add_profile_writes(allow_save):
    from agent_test.profile_accuracy_v2.run import Store, service_class
    from uuid import UUID
    text="저는 개인 사업자로 일하고 있습니다."
    with patch("agent.profile.evidence_validation.collect_rule_evidence",return_value=[]):
        processed=check(text,"basic_profile.employment_status","self_employed","개인 사업자")
    assert processed["evidence"]["reason"]==CONSULTATION_VERIFIED
    owner=UUID('00000000-0000-4000-8000-000000000001')
    store=Store({"basic_profile":{"employment_status":"student"}})
    cls=service_class();svc=cls.__new__(cls)
    svc.user_id=owner;svc.profile_db=store;svc.approval_service=store
    pipeline={"extraction":{"status":"completed","information":[],"unresolved_candidates":[]},
              "fallback":{"status":"completed","candidates":[]},"classification":{"status":"completed","classifications":[]},
              "processed_information":[processed]}
    from datetime import date
    with patch.dict(cls.process.__globals__,{"run_extraction_pipeline":lambda *a,**k:deepcopy(pipeline)}):
        result=svc.process(text,turn_id="t",classification_model=lambda _:None,as_of=date(2026,12,24),allow_save=allow_save)
    assert store.writes==[]
    assert result["persistence"]["decisions"]==[]


def test_consultation_proof_still_uses_existing_cross_field_and_income_safety():
    from datetime import date
    from agent_test.profile_accuracy_v2.run import Store
    from agent.profile.profile_persistence_pipeline import run_profile_persistence_pipeline
    with patch("agent.profile.evidence_validation.collect_rule_evidence",return_value=[]):
        processed=check("실거주 주소는 세종특별자치시입니다.","basic_profile.region_sido","세종특별자치시","세종특별자치시")
    store=Store({"basic_profile":{"region_sido":"서울특별시","region_sigungu":"마포구"}})
    result=run_profile_persistence_pipeline([resolve_processed_information(processed)],store.get_profile_fields,as_of=date(2026,12,24))
    assert result["candidates"][0]["status"]=="needs_clarification"
    assert not result["decisions"]
    with patch("agent.profile.evidence_validation.collect_rule_evidence",return_value=[]):
        processed=check("공제를 마친 월 지급액은 415만원입니다.","financial_profile.monthly_net_income_krw",4150000,"415만원")
    result=run_profile_persistence_pipeline([resolve_processed_information(processed)],Store({}).get_profile_fields,
        as_of=date(2026,12,24),unresolved_income_candidates=[{"reason":"unknown_tax_basis"}])
    assert result["candidates"][0]["status"]=="needs_clarification"
    assert not result["decisions"]
