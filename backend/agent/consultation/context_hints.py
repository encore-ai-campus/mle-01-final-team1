"""Advisory language cues for semantic interpretation.

These cues never decide intent, discard facts, or authorize writes. They only
point the language model to parts of the original message worth interpreting.
"""
from __future__ import annotations

import re

from agent.consultation.amounts import OTHER_OWNER, _PLAN_NEGATED
from agent.profile.numeric_uncertainty import uncertain_spans


_MARKERS = (
    ("contrast_or_revision", re.compile(r"아니라|아닌데|말고|대신|정정|수정")),
    ("conditional_or_assumption", re.compile(r"만약|이라면|라면|한다면|가정")),
    ("ownership_or_negation", re.compile(
        rf"{OTHER_OWNER}|취소|{_PLAN_NEGATED}|하지\s*않|하지\s*못|안\s*할"
    )),
)
_NUMERIC_KINDS = frozenset({
    "choice", "limit", "qualifier", "approximate", "uncertain",
})


def build_context_hints(text: str, *, limit: int = 32) -> list[dict]:
    """Return source-grounded advisory spans; never return a decision."""
    if not isinstance(text, str) or not text:
        return []
    hints = set()
    for kind, pattern in _MARKERS:
        for match in pattern.finditer(text):
            hints.add((match.start(), match.end(), kind))
    for start, end, kind in uncertain_spans(text):
        if kind in _NUMERIC_KINDS:
            hints.add((start, end, "numeric_" + kind))
    return [
        {"kind": kind, "quote": text[start:end], "start": start, "end": end}
        for start, end, kind in sorted(hints)[:limit]
    ]


def validate_context_hints(text: str, hints=None) -> list[dict]:
    """Accept only exact source spans produced by the shared hint extractor."""
    expected = build_context_hints(text)
    if hints is None:
        return expected
    if not isinstance(hints, list) or len(hints) > 32:
        raise ValueError("Invalid context hints")
    allowed = {
        (row["kind"], row["quote"], row["start"], row["end"])
        for row in expected
    }
    seen = set()
    for row in hints:
        if not isinstance(row, dict) or set(row) != {"kind", "quote", "start", "end"}:
            raise ValueError("Invalid context hint")
        key = (row["kind"], row["quote"], row["start"], row["end"])
        if key not in allowed or key in seen:
            raise ValueError("Ungrounded context hint")
        seen.add(key)
    return [row for row in expected if (
        row["kind"], row["quote"], row["start"], row["end"]
    ) in seen]


def has_context_hints(text: str) -> bool:
    return bool(build_context_hints(text))
