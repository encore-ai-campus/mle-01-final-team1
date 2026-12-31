"""New Supervisor boundary. No DB access, no model-authored execution IDs."""
from __future__ import annotations
from dataclasses import dataclass, asdict
from typing import Any, Protocol, Mapping
from copy import deepcopy

class ContractError(ValueError):
    """A boundary contract was violated."""


class LegacyRouteRequired(ContractError):
    """The existing native planner must handle this protected or unsupported route."""

AGENTS = frozenset({'product', 'policy', 'fund'})
MEMORY_POLICIES = ('none', 'if_relevant', 'required')
CURRENT_SOURCES = frozenset({'current_message', 'user_confirmation', 'authenticated_profile', 'validated_session', 'derived'})
MISSING_STATES = frozenset({'missing', 'invalid', 'ambiguous', 'conflict', 'declined', 'failed', 'access_denied', 'unavailable'})

@dataclass(frozen=True)
class Requirement:
    field: str
    label: str
    kind: str = 'money'
    stage: str = 'intake'
    required: bool = True
    source: str = 'user'

@dataclass(frozen=True)
class Template:
    id: str
    title: str
    description: str
    requirements: tuple[Requirement, ...] = ()
    reads: tuple[str, ...] = ()
    memory_policy: str = 'none'
    memory_purpose: tuple[str, ...] = ()
    examples: tuple[str, ...] = ()
    exclusions: tuple[str, ...] = ()
    agents: tuple[str, ...] = ()
    mode: str = 'candidate_compare'
    category: str = 'consultation'
    version: int = 1

    def selection_view(self):
        return {'id': self.id, 'title': self.title, 'description': self.description,
                'examples': list(self.examples), 'exclusions': list(self.exclusions),
                'category': self.category, 'mode': self.mode}

@dataclass(frozen=True)
class Selection:
    template_id: str
    quote: str
    purpose: str
    constraints: tuple[dict, ...] = ()
    reference: str = ''
    info: dict | None = None
    memory_policy: str = ""  # Empty preserves the old selection contract.
    scenario_branch: str = ""  # Only an optional ordinary template has a branch.

    @property
    def scope(self):
        return 'template:' + self.template_id

SUMMARY_ROUTE = 'consultation_summary_recall'
SUMMARY_GUIDANCE = (
    '이전 상담의 목적이나 저장된 요약 자체만 묻는 경우 consultation_summary_recall, selections=[]. '
    '특정 주제는 reference에 원문 주제만 지정하고 최근 상담은 비워 둔다. '
    '기억 사용 금지, 이전 상품 재조회, 조건 변경 추천, 근거 재분석에는 사용하지 않는다.'
)


@dataclass(frozen=True)
class Route:
    """Summary recall uses an empty reference for latest, a literal topic otherwise."""
    kind: str
    selections: tuple[Selection, ...] = ()
    excluded_agents: tuple[dict, ...] = ()
    reference: str = ''
    memory_opt_out: str = ''
    ambiguity: str = ''
    continuity: dict | None = None
    consultation_reality: str = 'unknown'
    reality_quote: str = ''
    memory_storage_opt_out: str = ''

@dataclass(frozen=True)
class Turn:
    """Authenticated server supplies IDs/recent context. Never hydrate from a browser MainState."""
    consultation_id: str
    turn_id: str
    question: str
    recent: tuple[dict, ...] = ()
    scenario_id: str | None = None
    active_context: dict | None = None

    def __post_init__(self):
        if not self.consultation_id or not self.turn_id:
            raise ContractError('MISSING_SERVER_ID')
        if not isinstance(self.question, str) or not self.question.strip() or len(self.question)>16000 or '\x00' in self.question:
            raise ContractError('INVALID_USER_INPUT')
        if self.scenario_id is not None:
            raise ContractError('NEW_SCENARIO_ORCHESTRATION_DISABLED')

class DecisionPort(Protocol):
    def __call__(self, turn: Turn, catalog: Mapping[str, Template], *, reference_context: dict | None = None) -> Route:
        ...

class ProfilePort(Protocol):
    def __call__(self, request: dict, *, answers: dict | None = None) -> dict:
        ...

class CompilerPort(Protocol):
    def extract_public(self, selection: Selection, question: str) -> dict | None:
        ...
    def validate_value(self, field: str, value: Any) -> Any:
        ...
    def compile(self, selection: Selection, question: str, facts: dict) -> dict:
        ...
    def validate(self, tasks: list[dict]) -> None:
        ...

@dataclass
class Outcome:
    status: str
    route: Route | None = None
    profile_request: dict | None = None
    context: dict | None = None
    tasks: list[dict] | None = None
    questions: list[dict] | None = None
    blocked_scopes: list[str] | None = None
    reason: str = ''
    ticket: dict | None = None
    task_bindings: dict | None = None
    deferred_scopes: list[dict] | None = None
    # Preview only. Parent graph must publish validated native plan, IDs and revisions.
    def as_dict(self):
        out=asdict(self)
        out.pop("ticket", None)
        return deepcopy(out)
