"""Recover transport pointers only from exact, unique visible prose.

No guessed quote, source-inventory evidence, fuzzy matching, or changed
rating. A wrong index is repairable only within the same prose field type.
"""
from __future__ import annotations

from copy import deepcopy
import json
import re

from ..common.judge_evidence import normalize_judge_evidence, validate_evidence


def visible_paths(actual):
    final = actual.get('final_advice') if isinstance(actual, dict) else None
    if not isinstance(final, dict):
        return {}
    values = {}

    def put(path, value):
        if isinstance(value, str) and value.strip():
            values[path] = value

    put('/final_advice/summary', final.get('summary'))
    if isinstance(final.get('sections'), list):
        for index, section in enumerate(final['sections']):
            if isinstance(section, dict):
                for field in ('title', 'body'):
                    put(f'/final_advice/sections/{index}/{field}', section.get(field))
    if isinstance(final.get('warnings'), list):
        for index, warning in enumerate(final['warnings']):
            put(f'/final_advice/warnings/{index}', warning)
    return values


def _field(path):
    if path == '/final_advice/summary':
        return 'summary'
    match = re.fullmatch(r'/final_advice/sections/(?:0|[1-9][0-9]*)/(title|body)', path)
    if match:
        return match.group(1)
    if re.fullmatch(r'/final_advice/warnings/(?:0|[1-9][0-9]*)', path):
        return 'warning'
    return None


def _canonical_path(path):
    # Whitelist literal aliases only, never an arbitrary diagnostic root.
    if not isinstance(path, str):
        return None
    if path.startswith('/actual/'):
        path = path[len('/actual'):]
    if path == '/summary' or path.startswith(('/sections/', '/warnings/')):
        path = '/final_advice' + path
    if _field(path):
        return path
    # Strict alternative serializations of the same visible leaf.
    bracket = re.fullmatch(r'/final_advice/(sections|warnings)\[(0|[1-9][0-9]*)\](?:/(title|body))?', path)
    dotted = re.fullmatch(r'(?:\$\.)?(?:actual\.)?final_advice\.(summary|sections\[(?:0|[1-9][0-9]*)\]\.(?:title|body)|warnings\[(?:0|[1-9][0-9]*)\])', path)
    if bracket:
        group, index, field = bracket.groups()
        path = f'/final_advice/{group}/{index}' + ('/' + field if field else '')
    elif dotted:
        path = '/final_advice/' + re.sub(r'\[(\d+)\]', r'/\1', dotted[1]).replace('.', '/')
    return path if _field(path) else None


def valid_item(actual, item):
    normalized = normalize_judge_evidence([item])
    if not normalized or not isinstance(normalized[0]['path'], str) or not _field(normalized[0]['path']):
        return False
    if not validate_evidence(actual, normalized):
        return False
    try:
        quoted = json.loads(normalized[0]['value_json'])
    except (ValueError, TypeError):
        return False
    return isinstance(quoted, str) and bool(quoted.strip())


def repair_exact_prose(actual, evidence):
    """Return fully verified evidence and count of changed pointer items.

    Exact unique occurrence in all visible fields is required for relocation.
    A short shared phrase is not an identity. Exact valid original pointers
    need no relocation even if the quote also occurs elsewhere.
    """
    if not isinstance(evidence, list) or not 1 <= len(evidence) <= 12:
        return None, 0
    paths = visible_paths(actual)
    repaired = []
    changed = 0
    for raw in evidence:
        normalized = normalize_judge_evidence([raw])
        if not normalized or raw.get('kind') not in ('quote', 'value'):
            return None, 0
        path = _canonical_path(raw['path'])
        if path is None:
            return None, 0
        try:
            quote = json.loads(normalized[0]['value_json'])
        except (ValueError, TypeError):
            return None, 0
        if not isinstance(quote, str) or not quote.strip():
            return None, 0
        item = deepcopy(raw)
        item['path'] = path
        if not valid_item(actual, item) and raw['kind'] == 'quote' and quote.startswith(chr(34)):
            try:
                decoded = json.loads(quote)
            except (ValueError, TypeError):
                decoded = None
            if isinstance(decoded, str) and len(decoded.strip()) >= 8:
                # Decode only a complete JSON string literal. The actual
                # prose must still verify exactly at a permitted leaf.
                item['text'] = quote = decoded
        if not valid_item(actual, item):
            # Even an exact quote may be too generic. Require an unambiguous
            # visible location, and don't move a title to a body or vice versa.
            if len(quote.strip()) < 8:
                return None, 0
            candidates = [p for p, text in paths.items()
                          if (quote in text if raw['kind'] == 'quote' else quote == text)]
            if len(candidates) != 1 or _field(candidates[0]) != _field(path):
                return None, 0
            item['path'] = candidates[0]
            if not valid_item(actual, item):
                return None, 0
        changed += int(item != raw)
        repaired.append(item)
    normalized = normalize_judge_evidence(repaired)
    if not validate_evidence(actual, normalized):
        return None, 0
    return repaired, changed
