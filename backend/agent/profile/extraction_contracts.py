from typing import Any, Literal, NotRequired, TypedDict

from agent.profile.contracts import InformationScope


ExtractionMethod = Literal[
    "rule",
    "llm",
]

InformationSubject = Literal[
    "self",
    "other",
    "unknown",
]

InformationContext = Literal[
    "actual",
    "consultation",
    "hypothetical",
    "unknown",
]

AssertionType = Literal[
    "statement",
    "correction",
    "negation",
    "question",
    "unknown",
]

ExtractionStatus = Literal[
    "extracted",
    "ambiguous",
    "invalid",
    "conflict",
]


class ExtractedInformation(TypedDict):
    field: str
    raw_value: Any
    quote: str
    method: ExtractionMethod
    subject: InformationSubject
    context: InformationContext
    assertion: AssertionType
    turn_id: str
    scope: NotRequired[InformationScope]


class NormalizedInformation(TypedDict):
    field: str
    status: ExtractionStatus
    quote: str
    method: ExtractionMethod
    subject: InformationSubject
    context: InformationContext
    assertion: AssertionType
    turn_id: str
    value: NotRequired[Any]
    scope: NotRequired[InformationScope]
    reason: NotRequired[str]


class UnresolvedIncomeCandidate(TypedDict):
    type: Literal["income"]
    period: Literal["monthly", "annual"]
    raw_amount: str
    amount_krw: int | None
    tax_basis: Literal["net", "gross", "unknown"]
    quote: str
    method: ExtractionMethod
    turn_id: str
    reason: Literal[
        "unknown_tax_basis",
        "conflicting_tax_basis",
        "unsupported_income_type",
        "invalid_income_amount",
    ]


class ExtractionResult(TypedDict):
    status: Literal[
        "completed",
        "partial",
        "failed",
    ]
    information: list[ExtractedInformation]
    unresolved_candidates: NotRequired[
        list[UnresolvedIncomeCandidate]
    ]
    reason: NotRequired[str]