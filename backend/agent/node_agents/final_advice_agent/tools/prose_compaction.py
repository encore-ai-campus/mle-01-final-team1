"""Presentation-only, scope-local compaction of already validated draft text.

Do not infer semantic similarity, compare money values, change references, or
remove a sentence from another section. Tokens remain literal identities.
"""
from __future__ import annotations

import re

_SENTENCE_BOUNDARY = re.compile(r'(?<=[.!?。！？])(?=[ \t]|$)')


def compact_adjacent_prose(value: str) -> str:
    """Remove exact adjacent repeats within a line or adjacent equal lines.

    Keep paragraph boundaries, indentation, punctuation, distinct token forms,
    and all non-identical text. Never use this as an input validation step.
    """
    if not isinstance(value, str) or not value:
        return value
    lines: list[str] = []
    previous_line: str | None = None
    for raw in value.splitlines(keepends=True):
        line = raw.rstrip('\r\n')
        ending = raw[len(line):]
        if not line.strip():
            lines.append(raw)
            previous_line = None
            continue
        parts: list[str] = []
        previous_sentence: str | None = None
        for part in _SENTENCE_BOUNDARY.split(line):
            key = part.strip()
            if not key:
                parts.append(part)
                continue
            if key != previous_sentence:
                parts.append(part)
            previous_sentence = key
        compacted = ''.join(parts)
        # Keep distinct indentation and list markers; compare complete lines.
        if compacted != previous_line:
            lines.append(compacted + ending)
        previous_line = compacted
    return ''.join(lines)
