"""v31 regression suite. No live OpenAI, PostgreSQL, or Neo4j calls."""
from copy import deepcopy
from io import BytesIO
import json
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from agent.supervisor.contracts import SupervisorContractError
from agent.supervisor.llm.adapter import DecisionSchema, function_schema, parse_decision
from agent.supervisor.llm.openai_api import OpenAIDecider
from agent.supervisor.tools.profile_read_adapter import build_profile_reader
from agent.supervisor.tools.profile_prepare_adapter import normalize_prepare_result
from agent.supervisor.tools.profile_inspection import inspect_fields
from agent.supervisor.tools.profile_fields import source_with_reads
from agent.supervisor.tools.ports import normalize_profile_result, SupervisorPorts
from agent.profile.profile_agent import run_profile_agent

NET = "financial_profile.monthly_net_income_krw"
LIVING = "financial_profile.monthly_living_expenses_krw"
HOLDINGS = "financial_profile.holdings"
LIABILITIES = "financial_profile.liabilities"


def plan(agent="product", spec=None):
    task = {"task_id": "t1", "agent": agent, "objective": "검색 또는 계산", "depends_on": []}
    if spec is not None:
        task["search_spec"] = spec
    return {"kind": "submit_plan", "reason": "현재 요청 처리", "intent": {"purpose": "적금 추천", "operation": "new"},
            "execution_plan": {"tasks": [task]}}


def tool(name, data):
    return {"kind": "call_tool", "reason": "필수 정보 조회", "tool_name": name, "tool_input": data}


def inspect_request(paths):
    return {"operation": "inspect", "instruction": "필요 필드 조회", "is_temporary": True, "fields": paths}


def test_schema_product_policy_fund_and_modes():
    schema = DecisionSchema.model_json_schema()
    defs = schema["$defs"]
    for name, domain, forbidden in (
        ("ProductTaskDraftSchema", "product", {"semantic_query", "retrieval"}),
        ("PolicyTaskDraftSchema", "policy", {"semantic_query", "retrieval", "product_types"}),
    ):
        task = defs[name]
        assert task["properties"]["agent"]["const"] == domain
        assert "search_spec" in task["required"]
        branches = task["properties"]["search_spec"]["anyOf"]
        assert {x["properties"]["mode"]["enum"][0] for x in branches} == {"recommendations", "facts", "mixed"}
        for branch in branches:
            mode = branch["properties"]["mode"]["enum"][0]
            # Search terms and strategy belong to the specialist agent (delegated request).
            assert not forbidden & set(branch["properties"])
            assert branch["additionalProperties"] is False
            assert branch["required"] == ["mode"]
            if mode == "facts":
                assert not set(branch["properties"]) & {"filters", "sort", "product_types", "requested_limit"}
            if mode == "recommendations":
                assert not set(branch["properties"]) & {"targets", "fact_fields"}
    assert "search_spec" not in defs["FundTaskDraftSchema"]["properties"]
    transport = function_schema()
    assert transport["type"] == "object" and "anyOf" not in transport
    assert transport["required"] == ["decision"]
    assert len(transport["properties"]["decision"]["anyOf"]) == 6


@pytest.mark.parametrize("agent,spec", [
    ("product", {"mode": "recommendations", "product_types": ["savings"]}),
    ("product", {"mode": "facts", "targets": [{"kind": "product_name", "name": "적금"}], "fact_fields": ["product_name"]}),
    ("product", {"mode": "mixed", "product_types": ["savings"], "targets": [{"kind": "product_name", "name": "적금"}], "fact_fields": ["product_name"]}),
    ("policy", {"mode": "recommendations", "semantic_query": "청년 현금 지원"}),
    ("policy", {"mode": "facts", "targets": [{"kind": "policy_name", "name": "청년정책"}], "fact_fields": ["benefits"]}),
    ("fund", None),
])
def test_valid_search_wire_format(agent, spec):
    draft = plan(agent, spec)
    parsed = parse_decision({"decision": draft})
    assert parsed == draft
    assert parse_decision(json.dumps(draft)) == draft  # old flat model response


@pytest.mark.parametrize("agent,spec", [
    ("product", {"mode": "recommendations", "product_types": ["unknown_kind"]}),
    ("product", {"mode": "recommendations", "product_types": ["savings"], "requested_limit": 5}),
    ("policy", {"mode": "recommendations", "semantic_query": "청년", "product_types": ["savings"]}),
    ("product", {"mode": "facts", "targets": [{"kind": "product_name", "name": "적금"}], "fact_fields": ["product_name"], "filters": []}),
    ("product", None),
    ("fund", {"mode": "recommendations", "product_types": ["savings"]}),
])
def test_invalid_search_is_rejected_before_execution(agent, spec):
    with pytest.raises(SupervisorContractError):
        parse_decision({"decision": plan(agent, spec)})


def test_wrong_domain_machine_code_is_retained():
    with pytest.raises(SupervisorContractError, match=r"SEARCH_SPEC_[A-Z_]+") as caught:
        parse_decision(plan("policy", {"mode": "recommendations", "product_types": ["savings"],
                                       "review_focus": ["private value"]}))
    assert "private value" not in str(caught.value)


def test_supervisor_search_terms_never_reach_the_agent():
    """A Supervisor-authored query/strategy is dropped unread; only conditions are delegated."""
    from agent.supervisor.contracts import normalize_task_search_spec
    task = {"agent": "product", "depends_on": [],
            "search_spec": {"mode": "recommendations", "product_types": ["savings"], "semantic_query": "private value",
                            "retrieval": {"strategy": "keyword", "keywords": {"required": ["x"]}}}}
    spec = normalize_task_search_spec(task)
    assert spec == {"mode": "recommendations", "product_types": ["savings"], "planning": "agent"}
    assert "private value" not in json.dumps(spec, ensure_ascii=False)


@pytest.mark.parametrize("name,tool_request", [
    ("profile_agent", {"query": "적금"}),
    ("retrieve_memory", inspect_request([NET])),
    ("profile_agent", {"operation": "inspect", "instruction": "조회", "is_temporary": True}),
    ("profile_agent", {"operation": "inspect", "instruction": "조회", "is_temporary": True, "fields": ["financial_profile.invalid_field"]}),
    ("profile_agent", {"operation": "prepare", "instruction": "저장", "is_temporary": True, "change_requested": True}),
])
def test_invalid_tool_combination_rejected(name, tool_request):
    with pytest.raises(SupervisorContractError):
        parse_decision(tool(name, tool_request))


def test_http_boundary_uses_envelope_and_retains_flat_internal_result():
    draft = plan("product", {"mode": "recommendations", "product_types": ["savings"]})
    raw = {"status": "completed", "output": [{"type": "function_call", "name": "supervisor_decision",
                                                   "arguments": json.dumps({"decision": draft})}]}
    def respond(req, timeout):
        body = json.loads(req.data)
        assert body["tools"][0]["parameters"]["required"] == ["decision"]
        assert body["tools"][0]["strict"] is False
        assert body["tool_choice"]["name"] == "supervisor_decision"
        return BytesIO(json.dumps(raw).encode())
    with patch("agent.supervisor.llm.openai_api.urlopen", side_effect=respond):
        decider = OpenAIDecider("unit-key", "unit-model")
        assert decider({}) == draft
        assert decider.calls == 1


def make_reader():
    service = Mock()
    def regular(paths):
        values = {NET: 3000000, LIVING: None}
        return {"financial_profile": {p.split(".", 1)[1]: values[p] for p in paths}}
    service.get_profile_fields.side_effect = regular
    def snapshot(fields):
        return {"status": "ok", "baseline_ref": "baseline-" + str(service.get_contract_snapshot.call_count),
                "profile": {"financial_profile": {p.rsplit(".", 1)[1]: [] for p in fields}},
                "field_status": {p: "available" for p in fields}}
    service.get_contract_snapshot.side_effect = snapshot
    return service, build_profile_reader(service)


def test_snapshot_and_regular_profile_are_deep_merged():
    service, reader = make_reader()
    result = reader([HOLDINGS, NET, LIVING])
    assert result["profile"] == {"financial_profile": {"holdings": [], "monthly_net_income_krw": 3000000, "monthly_living_expenses_krw": None}}
    assert result["field_status"] == {HOLDINGS: "available", NET: "available", LIVING: "missing"}
    assert result["missing_info"] == [LIVING]
    assert result["baseline_ref"]
    service.get_contract_snapshot.assert_called_once_with(fields=[HOLDINGS])
    service.get_profile_fields.assert_called_once_with([NET, LIVING])


def test_missing_row_distinguished_from_service_failure():
    service, reader = make_reader()
    service.get_profile_fields.side_effect = None
    service.get_profile_fields.return_value = {}
    assert reader([NET]) == {"financial_profile": {"monthly_net_income_krw": None}}
    service.get_contract_snapshot.side_effect = None
    for envelope in ({"status": "unavailable", "profile": {}, "baseline_ref": None},
                     {"status": "unavailable", "error_code": "profile_not_registered", "profile": {}, "baseline_ref": None}):
        service.get_contract_snapshot.return_value = envelope
        assert reader([HOLDINGS])["field_status"] == {HOLDINGS: "missing"}
    service.get_contract_snapshot.return_value = {"status": "unavailable", "error_code": "db_timeout", "profile": {}, "baseline_ref": None}
    assert reader([HOLDINGS]) == {"status": "unavailable", "profile": {}, "missing_info": []}
    service.get_contract_snapshot.return_value = {"status": "access_denied", "profile": {"private": 1}}
    assert reader([HOLDINGS]) == {"status": "access_denied", "profile": {}, "missing_info": []}
    service.get_profile_fields.side_effect = RuntimeError("db unavailable")
    with pytest.raises(RuntimeError):
        reader([NET])


def test_invalid_snapshot_is_not_treated_as_missing():
    service, reader = make_reader()
    service.get_contract_snapshot.side_effect = None
    service.get_contract_snapshot.return_value = {"status": "ok", "profile": {}, "field_status": {HOLDINGS: "available"}, "baseline_ref": "b"}
    with pytest.raises(SupervisorContractError):
        reader([HOLDINGS])


def test_separate_contract_reads_get_one_common_baseline_and_reuse_it():
    service, reader = make_reader()
    supervisor = SimpleNamespace(ports=SupervisorPorts(get_profile_fields=reader))
    state = {"source": {}, "observations": []}
    def read(paths):
        result = inspect_fields(supervisor, state, paths)
        state["observations"].append({"name": "profile_agent", "request": inspect_request(paths), "result": result})
        return result
    first = read([HOLDINGS])
    second = read([LIABILITIES])
    assert first["baseline_ref"] != second["baseline_ref"]
    combined = read([HOLDINGS, LIABILITIES])
    assert combined["baseline_ref"] not in {first["baseline_ref"], second["baseline_ref"]}
    assert service.get_contract_snapshot.call_count == 3
    assert read([HOLDINGS, LIABILITIES])["baseline_ref"] == combined["baseline_ref"]
    assert service.get_contract_snapshot.call_count == 3
    assert source_with_reads(state)["financial_profile"] == {"holdings": [], "liabilities": []}
    assert state["source"] == {}


def test_profile_explicit_no_change_and_missing_contract_details():
    original = {"basic_profile": {"goals": []}, "financial_profile": {"holdings": []}}
    before = deepcopy(original)
    args = {"instruction": "비상금 1,000만 원 목표 추가해 줘", "is_temporary": False, "change_requested": False}
    raw = run_profile_agent({**args, "current_profile": original})
    before_raw = deepcopy(raw)
    result = normalize_prepare_result(raw, current_profile=original, args=args)
    assert result["changes"] == []
    assert raw == before_raw
    args = {"instruction": "기존 적금을 등록해 줘", "is_temporary": False,
            "change_requested": True, "required_fields": [HOLDINGS]}
    result = run_profile_agent({**args, "current_profile": original})
    normalized = normalize_prepare_result(result, current_profile=original, args=args)
    assert normalized["field_status"][HOLDINGS] == "available"
    assert normalized["missing_info"] == []
    assert "holding_contract_details" in normalized["missing_inputs"]
    assert normalized["changes"] == []
    assert original == before


def test_one_off_delta_never_writes_real_profile():
    original = {"financial_profile": {"monthly_net_income_krw": 2800000}}
    args = {"instruction": "세후 월급 300만 원으로 계산해 줘", "is_temporary": False, "change_requested": False}
    raw = run_profile_agent({**args, "current_profile": original})
    result = normalize_prepare_result(raw, current_profile=original, args=args)
    assert result["profile"]["financial_profile"]["monthly_net_income_krw"] == 3000000
    assert result["changes"] == []
    assert original["financial_profile"]["monthly_net_income_krw"] == 2800000
    normalized = normalize_profile_result(result, current_profile=original)
    assert not normalized.get("verified_read")


def test_partial_authenticated_row_is_not_fabricated_as_missing():
    service, reader = make_reader()
    service.get_profile_fields.side_effect = None
    service.get_profile_fields.return_value = {"financial_profile": {"monthly_net_income_krw": 3000000}}
    with pytest.raises(SupervisorContractError, match="omitted a requested field"):
        reader([NET, LIVING])


def test_legacy_holding_missing_marker_and_actual_unloaded_field_stay_distinct():
    args = {"instruction": "기존 적금 등록해 줘", "is_temporary": False, "change_requested": True,
            "required_fields": [HOLDINGS]}
    raw = run_profile_agent({**args, "current_profile": {}})
    result = normalize_prepare_result(raw, current_profile={}, args=args)
    assert result["field_status"][HOLDINGS] == "not_loaded"
    assert not result["changes"]
    # When not requested as a saved field, the old marker means missing contract facts.
    args.pop("required_fields")
    raw = run_profile_agent({**args, "current_profile": {}})
    result = normalize_prepare_result(raw, current_profile={}, args=args)
    assert "holding_contract_details" in result["missing_inputs"]


def test_adapter_does_not_convert_ambiguous_income_or_allow_other_unrequested_proposals():
    args = {"instruction": "월급 350만 원으로 계산해 줘", "is_temporary": False, "change_requested": False}
    raw = run_profile_agent({**args, "current_profile": {}})
    result = normalize_prepare_result(raw, current_profile={}, args=args)
    assert result["profile"] == {} and result["ambiguities"] and result["changes"] == []
    args["instruction"] = "세후 월급 350만 원으로 계산해 줘"
    raw = run_profile_agent({**args, "current_profile": {}})
    raw["changes"] = [{"change_id": "change_test", "domain": "financial", "field": "monthly_net_income_krw", "value": 3500000}]
    with pytest.raises(SupervisorContractError):
        normalize_prepare_result(raw, current_profile={}, args=args)
