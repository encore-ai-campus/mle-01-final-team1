from typing import Any, Literal, NotRequired, TypedDict


# 1. Information request and scope

RequirementType = Literal[
    "required",
    "optional",
    "conditional",
]

InformationStatus = Literal[
    "available",
    "missing",
    "not_loaded",
    "failed",
    "declined",
    "ambiguous",
    "invalid",
    "not_applicable",
]

InformationSource = Literal[
    "profile_db",
    "current_consultation",
    "user_input",
    "temporary_scenario",
]

ProfileSaveStatus = Literal[
    "saved",
    "updated",
    "unchanged",
    "not_saved",
    "failed",
]


class InformationScope(TypedDict):
    scope_type: Literal[
        "global",
        "consultation",
        "scenario",
        "task",
    ]
    scope_id: NotRequired[str]


class InformationCondition(TypedDict):
    field: str
    operator: Literal[
        "equals",
        "not_equals",
        "exists",
    ]
    value: NotRequired[Any]
    scope: NotRequired[InformationScope]


class InformationRequest(TypedDict):
    field: str
    requirement: RequirementType
    scope: InformationScope
    purpose: NotRequired[str]
    condition: NotRequired[InformationCondition]


class InformationResult(TypedDict):
    field: str
    scope: InformationScope
    status: InformationStatus
    value: NotRequired[Any]
    source: NotRequired[InformationSource]
    source_ref: NotRequired[str]
    quote: NotRequired[str]
    reason: NotRequired[str]


class ProfileUpdateResult(TypedDict):
    field: str
    status: ProfileSaveStatus
    previous_value: NotRequired[Any]
    value: NotRequired[Any]
    reason: NotRequired[str]


# 2. Memory retrieval

MemoryPolicy = Literal[
    "none",
    "if_relevant",
    "required",
]

MemoryRetrievalStatus = Literal[
    "not_requested",
    "found",
    "no_match",
    "failed",
    "access_denied",
]


class RetrievedMemory(TypedDict):
    memory_id: str
    memory_type: Literal[
        "consultation_summary",
        "recommendation",
        "user_decision",
    ]
    content: str
    consultation_id: NotRequired[str | None]
    source_ref: str
    target_ref: NotRequired[str | None]
    metadata: NotRequired[dict[str, Any]]
    similarity_score: NotRequired[float]


class MemoryContextResult(TypedDict):
    retrieval_status: MemoryRetrievalStatus
    retrieved_memories: list[RetrievedMemory]


# 3. Prepare context

class PrepareContextRequest(TypedDict):
    operation: Literal["prepare_context"]
    consultation_purpose: str
    information_requests: list[InformationRequest]
    memory_policy: MemoryPolicy
    memory_purpose: NotRequired[str | None]


class PendingInformationQuestion(TypedDict):
    field: str
    scope: InformationScope
    question: str
    reason: NotRequired[str]


class PrepareContextResult(TypedDict):
    status: Literal[
        "ready",
        "waiting_for_user",
        "failed",
    ]
    resolved_information: list[InformationResult]
    profile_updates: list[ProfileUpdateResult]
    missing_required_fields: list[InformationRequest]
    pending_questions: list[PendingInformationQuestion]
    memory: MemoryContextResult


# 4. Record memory

MemoryType = Literal[
    "consultation_summary",
    "recommendation",
    "user_decision",
]


class RecordMemoryRequest(TypedDict):
    operation: Literal["record_memory"]
    event_id: str
    consultation_id: str
    turn_id: str
    event_type: Literal[
        "consultation_progress",
        "consultation_completed",
        "user_decision",
    ]
    response_status: NotRequired[
        Literal[
            "completed",
            "partial",
            "waiting_for_user",
        ]
    ]
    final_advice: NotRequired[dict[str, Any]]
    user_decision: NotRequired[dict[str, Any] | None]


class MemoryRecordResult(TypedDict):
    memory_type: MemoryType
    status: Literal[
        "inserted",
        "updated",
        "duplicate",
        "skipped",
        "failed",
    ]
    memory_id: NotRequired[str]
    reason: NotRequired[str]


class RecordMemoryResult(TypedDict):
    status: Literal[
        "saved",
        "partial",
        "skipped",
        "duplicate",
        "failed",
        "access_denied",
    ]
    saved_memories: list[MemoryRecordResult]
