"""검색기와 전문 Agent 사이의 정규화된 읽기 전용 계약."""
from __future__ import annotations

from typing import Any, Literal, NotRequired, Protocol, TypedDict

Domain = Literal["policy", "product"]


class SearchRequest(TypedDict):
    domain: Domain
    objective: str
    user_query: str
    profile_view: dict[str, Any]
    as_of: str
    limit: int  # 최대 10개 고유 후보
    search_spec: dict[str, Any]
    fact_limit: NotRequired[dict[str, int]]
    search_criteria: dict[str, Any]  # Python에서 구성한 영역별 조회 조건
    revision_feedback: NotRequired[dict[str, Any]]
    upstream_results: NotRequired[dict[str, Any]]
    prior_advice: NotRequired[dict[str, Any]]


class Condition(TypedDict):
    field: str  # profile_view의 점 표기 경로
    op: Literal["eq", "in", "min", "max", "manual"]
    value: Any
    label: str
    evidence_ref: str


class SearchHit(TypedDict):
    domain: Domain
    source_id: str  # policy_id 또는 product_id. 옵션 단위 중복 반환 금지
    name: str
    category: str
    key_attributes: dict[str, Any]
    evidence_refs: list[str]
    availability: Literal["active", "expired", "upcoming", "unknown"]
    conditions: list[Condition]
    conditions_complete: bool
    official_url: NotRequired[str]
    application_url: NotRequired[str]
    as_of: NotRequired[str]
    linked_ids: NotRequired[list[str]]
    review_text: NotRequired[list[dict[str, str]]]  # field, text, evidence_ref


class Searcher(Protocol):
    def __call__(self, request: SearchRequest) -> SearchResponse | list[SearchHit]: ...


class Selector(Protocol):
    def __call__(self, context: dict[str, Any]) -> dict[str, Any]: ...


class SearchFact(TypedDict):
    fact_id: str
    entity_ref: dict[str, str]
    field: str
    status: Literal['verified','user_reported','unknown','conflicting']
    value: Any
    source_kind: Literal['contract_snapshot','catalog','policy_record','user_report']
    unit: NotRequired[str]
    as_of: NotRequired[str]
    evidence_ref: NotRequired[str]
    baseline_ref: NotRequired[str]
    target_name: NotRequired[str]
    institution_name: NotRequired[str]


class SearchResponse(TypedDict):
    hits: list[SearchHit]
    facts: list[SearchFact]
    outcome: Literal['found','partial','no_match','unsupported_scope']
    warnings: list[str]
