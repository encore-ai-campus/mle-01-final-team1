from typing import Any, Literal, TypedDict


ClassificationSubject = Literal[
    "self",
    "other",
    "unknown",
]

ClassificationContext = Literal[
    "actual",
    "consultation",
    "hypothetical",
    "unknown",
]

ClassificationAssertion = Literal[
    "statement",
    "correction",
    "negation",
    "question",
    "unknown",
]

ClassificationStatus = Literal[
    "completed",
    "skipped",
    "failed",
]


class ClassificationCandidate(TypedDict):
    """LLM에 전달할 정보 후보."""

    candidate_id: str
    field: str
    raw_value: Any
    quote: str


class ClassificationRequest(TypedDict):
    """LLM 문맥 판단 요청."""

    user_text: str
    candidates: list[ClassificationCandidate]


class CandidateClassification(TypedDict):
    """개별 후보에 대한 LLM 문맥 판단."""

    candidate_id: str
    subject: ClassificationSubject
    context: ClassificationContext
    assertion: ClassificationAssertion


class ClassificationResponse(TypedDict):
    """LLM이 반환할 문맥 판단 응답."""

    classifications: list[CandidateClassification]


class ClassificationResult(TypedDict):
    """Python에서 관리하는 문맥 판단 실행 결과."""

    status: ClassificationStatus
    classifications: list[CandidateClassification]