# LLM output boundary. Public Supervisor/MainState contracts remain unchanged.
from __future__ import annotations

import json
import re
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, ConfigDict, WithJsonSchema, ValidationError, model_validator
from pydantic.json_schema import SkipJsonSchema

from agent.supervisor.services.llm.prompts import SYSTEM_PROMPT
from agent.supervisor.services.llm.schema_constraints import search_schema, decision_branches
from agent.supervisor.engine.contracts import SupervisorContractError, validate_decision
from agent.supervisor.services.profile_fields import READ_FIELDS, overlay_json_schema
from agent.supervisor.services.ports import MEMORY_TYPES, validate_profile_request, validate_memory_request
from agent.supervisor.services.scenarios import assumption_json_schema
from agent.contracts.search_spec import delegate_spec

SuppliedValuesSchema = Annotated[dict[str, Any], WithJsonSchema(overlay_json_schema(supplied=True))]
OverrideSchema = Annotated[dict[str, Any], WithJsonSchema(overlay_json_schema(supplied=False))]
AssumptionsSchema = Annotated[dict[str, Any], WithJsonSchema(assumption_json_schema())]
ReadField = Annotated[str, WithJsonSchema({"type": "string", "enum": sorted(READ_FIELDS)})]
MemoryType = Annotated[str, WithJsonSchema({"type": "string", "enum": list(MEMORY_TYPES)})]
ProductSearchSpec = Annotated[dict[str, Any], WithJsonSchema(search_schema("product"))]
PolicySearchSpec = Annotated[dict[str, Any], WithJsonSchema(search_schema("policy"))]


class ProfileInspectSchema(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    operation: Literal["inspect"]
    instruction: str = Field(min_length=1)
    is_temporary: Literal[True]
    fields: list[ReadField] = Field(min_length=1)


class ProfilePrepareSchema(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    operation: Literal["prepare"] = "prepare"
    instruction: str = Field(min_length=1)
    is_temporary: bool
    required_fields: list[ReadField] | None = Field(default=None, min_length=1, description="주입된 기존 프로필의 필드 검증(추가 DB 조회 아님)")
    change_requested: bool = Field(default=False, description="사용자의 명시적 실제 프로필 변경 요청만 true; 임시 상담/가정은 false")


class MemorySearchSchema(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    query: str = Field(min_length=1)
    limit: int | None = Field(default=None, ge=1, le=20)
    memory_types: list[MemoryType] | None = Field(default=None, min_length=1)


class PendingQuestionSchema(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str | None = None
    question: str = Field(min_length=1)
    fields: list[str] = Field(min_length=1)
    target: str = "supervisor"
    scenario_id: str | None = None
    status: Literal["pending"] | None = None


class TaskDraftSchema(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    task_id: str = Field(min_length=1, description="고유 작업 ID")
    objective: str = Field(min_length=1, description="한국어 1~2문장: 이번 작업 목적·필요 결과·고유 제약")
    depends_on: list[str] = Field(default_factory=list, description="직접 선행 task_id")
    scenario_id: str | None = Field(default=None, description="해당 분기 ID; 비분기 또는 공통 조회는 null")

    @model_validator(mode="after")
    def check_search_contract(self):
        # Same authority as the Plan node, not a second divergent validator.
        # Preserve raw dict and omission semantics for the existing Plan normalizer.
        if hasattr(self, "agent"):
            try:
                delegate_spec(self.agent, getattr(self, "search_spec", None), self.depends_on)
            except (ValueError, TypeError, KeyError) as exc:
                code = str(exc)
                if not re.fullmatch(r"SEARCH_[A-Z_]+", code):
                    code = "SEARCH_SPEC_INVALID"
                raise ValueError(code) from None
        return self


class ProductTaskDraftSchema(TaskDraftSchema):
    agent: Literal["product"]
    search_spec: ProductSearchSpec


class PolicyTaskDraftSchema(TaskDraftSchema):
    agent: Literal["policy"]
    search_spec: PolicySearchSpec


class FundTaskDraftSchema(TaskDraftSchema):
    agent: Literal["fund"]
    candidate_source_task_id: str | None = Field(default=None, min_length=1, description="독립 대안 분석용 직접 추천 검색 task_id. 선택 시 서버가 후보별 terminal Fund 작업을 발행한다. 결합 전략이나 사실 조회에는 생략.")
    # Accept a legacy explicit null on input, never expose it as an output field.
    search_spec: SkipJsonSchema[None] = None


class PlanDraftSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tasks: list[ProductTaskDraftSchema | PolicyTaskDraftSchema | FundTaskDraftSchema] = Field(
        min_length=1, max_length=12, description="전체 작업 DAG; agent별 search_spec")


class ScenarioBranchSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str | None = Field(default=None, description="작업이 참조할 고유 분기 ID")
    label: str = Field(min_length=1)
    overrides: OverrideSchema = Field(default_factory=dict, description="평면 프로필 가정만")
    assumptions: AssumptionsSchema = Field(default_factory=dict, description="가상 금융 행동·배분·기간·추가 가정 notes")


class ScenarioDraftSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenarios: list[ScenarioBranchSchema] = Field(min_length=1, max_length=3)
    baseline_ref: str | None = Field(default=None, description="검증된 계약 스냅샷 참조")


class IntentDraftSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")
    purpose: str | None = Field(default=None, description="사용자 목적과 상담 목표 금액·기간·제약")
    operation: Literal["new", "continue", "revise", "compare", "explain"] | None = None
    analysis_mode: Literal["candidate_compare", "strategy_compare", "roadmap"] | None = None
    strategy_preference: Any = None
    supplied_values: SuppliedValuesSchema | None = Field(default=None, description="새 실제 프로필 값(평면 키), 없으면 생략")
    profile_update_status: SkipJsonSchema[Literal["not_needed", "pending", "waiting", "done"] | None] = None
    target_advice_ref: str | None = None


class DecisionSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["call_tool", "submit_plan", "ask_user", "compose"]
    reason: str
    tool_name: Literal["profile_agent", "retrieve_memory", "prepare_scenarios"] | None = None
    tool_input: ProfileInspectSchema | ProfilePrepareSchema | MemorySearchSchema | ScenarioDraftSchema | None = None
    intent: IntentDraftSchema | None = None
    execution_plan: PlanDraftSchema | None = None
    scenario_state: ScenarioDraftSchema | None = Field(default=None, description="submit_plan과 함께 제출할 분기 초안")
    selected_scenario_id: str | None = Field(default=None, description="이전 상담에서 선택한 분기 ID")
    retry_task_ids: list[str] | None = Field(default=None, min_length=1, max_length=12, description="재실행이 필요한 현재 failed 작업 ID만")
    pending_input: list[PendingQuestionSchema] | None = Field(default=None, description="ask_user만: 질문 초안; 답변 및 해결 상태 금지")
    goal_mode: Literal["merge", "replace"] | None = None

    @model_validator(mode="after")
    def check_decision_contract(self):
        data = self.model_dump(exclude_none=True)
        try:
            validate_decision(data)
        except SupervisorContractError:
            raise ValueError("DECISION_CONTRACT_INVALID") from None
        if self.kind == "submit_plan" and self.execution_plan is None:
            raise ValueError("DECISION_PLAN_REQUIRED")
        if self.kind == "ask_user" and not self.pending_input:
            raise ValueError("DECISION_QUESTIONS_REQUIRED")
        if self.kind == "call_tool":
            tool_types = {
                "profile_agent": (ProfileInspectSchema, ProfilePrepareSchema),
                "retrieve_memory": (MemorySearchSchema,),
                "prepare_scenarios": (ScenarioDraftSchema,),
            }
            if self.tool_name not in tool_types or not isinstance(self.tool_input, tool_types[self.tool_name]):
                raise ValueError("DECISION_TOOL_INPUT_MISMATCH")
            if self.tool_name == "profile_agent":
                try:
                    validate_profile_request(data["tool_input"])
                except SupervisorContractError:
                    raise ValueError("DECISION_PROFILE_INPUT_INVALID") from None
            elif self.tool_name == "retrieve_memory":
                try:
                    validate_memory_request(data["tool_input"])
                except SupervisorContractError:
                    raise ValueError("DECISION_MEMORY_INPUT_INVALID") from None
        return self

    @classmethod
    def model_json_schema(cls, *args, **kwargs):
        return decision_branches(super().model_json_schema(*args, **kwargs))


def function_schema() -> dict[str, Any]:
    """Root remains an object; only its decision property is a union.

    The one-property envelope is internal to LLM transport. Parsed decisions keep
    the historical flat shape, including compatibility with legacy responses.
    """
    schema = DecisionSchema.model_json_schema()
    return {"title": "supervisor_decision", "description": "Return one structured decision, not financial advice.",
            "type": "object", "properties": {"decision": {"anyOf": schema["anyOf"]}},
            "required": ["decision"], "additionalProperties": False,
            "$defs": schema["$defs"]}


def parse_decision(value: Any) -> dict[str, Any]:
    """Never leak model values, PII, or provider errors in contract diagnostics."""
    try:
        if isinstance(value, str):
            value = json.loads(value)
        if isinstance(value, BaseModel):
            value = value.model_dump(exclude_none=True)
        if isinstance(value, dict) and "decision" in value:
            if set(value) != {"decision"}:
                raise SupervisorContractError("DECISION_ENVELOPE_INVALID")
            value = value["decision"]
        return DecisionSchema.model_validate(value).model_dump(exclude_none=True)
    except ValidationError as exc:
        errors = exc.errors(include_input=False, include_context=False, include_url=False)
        # Error messages are never copied verbatim; only known machine codes.
        codes = sorted({code for item in errors for code in re.findall(
            r"\b(?:SEARCH_SPEC_[A-Z_]+|DECISION_[A-Z_]+)\b", item.get("msg", ""))})
        locations = [".".join(str(p)[:48] for p in item["loc"])[:160] + ": " + item["type"]
                     for item in errors[:5]]
        raise SupervisorContractError("Decision 계약 오류: " + "; ".join([*codes, *locations])) from None
    except SupervisorContractError:
        raise
    except (TypeError, ValueError, KeyError):
        raise SupervisorContractError("DECISION_INVALID_JSON_OR_SHAPE") from None


class StructuredLLMDecider:
    """Optional ChatModel path; uses the same transport schema and parser."""
    def __init__(self, model: Any, **structured_options: Any):
        self._chain = model.with_structured_output(function_schema(), **structured_options)

    def __call__(self, context: dict[str, Any]) -> dict[str, Any]:
        from langchain_core.messages import HumanMessage, SystemMessage
        result = self._chain.invoke([
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=json.dumps(context, ensure_ascii=False, default=str, separators=(",", ":"))),
        ])
        return parse_decision(result)
