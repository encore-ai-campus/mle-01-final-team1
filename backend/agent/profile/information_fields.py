from typing import Literal, TypedDict

from agent.supervisor.tools.profile_fields import READ_FIELDS
from agent.supervisor.node_planning.registry import REGISTRY


FieldCategory = Literal[
    "profile",
    "consultation",
    "derived",
]


class InformationField(TypedDict):
    field: str
    category: FieldCategory


# Reuse the existing profile schema.
PROFILE_FIELDS = frozenset(READ_FIELDS)


# Reuse the existing consultation template requirements.
CONSULTATION_FIELDS = frozenset(
    requirement.field
    for template in REGISTRY.values()
    for requirement in template.requirements
)


# Only unambiguous short profile names are accepted.
PROFILE_ALIASES = {}

for path in PROFILE_FIELDS:
    leaf = path.rsplit(".", 1)[1]

    matches = [
        candidate
        for candidate in PROFILE_FIELDS
        if candidate.rsplit(".", 1)[1] == leaf
    ]

    if len(matches) == 1:
        PROFILE_ALIASES[leaf] = path


def resolve_information_field(field: str) -> InformationField:
    """Resolve a known field without changing user data."""

    if not isinstance(field, str) or not field.strip():
        raise ValueError("Field must be a nonempty string")

    # Age is a view-only field, not a DB column.
    if field in ("age", "basic_profile.age"):
        return {
            "field": "basic_profile.age",
            "category": "derived",
        }

    # Explicit profile paths take precedence.
    if field in PROFILE_FIELDS:
        return {
            "field": field,
            "category": "profile",
        }

    # Consultation goals are distinct from saved profile goals.
    if field == "goals" and field in CONSULTATION_FIELDS:
        return {
            "field": field,
            "category": "consultation",
        }

    # Known profile aliases take precedence.
    if field in PROFILE_ALIASES:
        return {
            "field": PROFILE_ALIASES[field],
            "category": "profile",
        }

    # Consultation-only fields.
    if field in CONSULTATION_FIELDS:
        return {
            "field": field,
            "category": "consultation",
        }

    raise ValueError("Unknown information field")


def is_known_information_field(field: str) -> bool:
    try:
        resolve_information_field(field)
        return True
    except ValueError:
        return False