"""Verify evidence against exact JSON Pointer locations, not serialized JSON text."""
from __future__ import annotations
import json
import re

MISSING = object()


def pointer(value, path):
    if not isinstance(path, str) or not path.startswith('/') or len(path) > 1024:
        return MISSING
    for token in path[1:].split('/'):
        if re.search(r'~(?![01])', token):
            return MISSING
        token = token.replace('~1', '/').replace('~0', '~')
        if isinstance(value, dict) and token in value:
            value = value[token]
        elif isinstance(value, (list, tuple)) and token.isdecimal() and str(int(token)) == token and int(token) < len(value):
            value = value[int(token)]
        else:
            return MISSING
    return value


def validate_evidence(actual, evidence, *, blocked_roots=()):
    if not isinstance(evidence, list) or not evidence or len(evidence) > 12:
        return False
    for item in evidence:
        if not isinstance(item, dict) or set(item) != {'path', 'kind', 'value_json'}:
            return False
        path = item['path']
        if not isinstance(path, str) or any(path == p or path.startswith(p + '/') for p in blocked_roots):
            return False
        value = pointer(actual, path)
        if value is MISSING or not isinstance(item['value_json'], str) or len(item['value_json']) > 12000:
            return False
        try:
            quoted = json.loads(item['value_json'])
            if item['kind'] == 'quote':
                if not isinstance(value, str) or not isinstance(quoted, str) or not quoted.strip() or quoted not in value:
                    return False
            elif item['kind'] == 'value':
                # JSON type-sensitive equality: false is not numeric zero.
                if json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False) != json.dumps(quoted, ensure_ascii=False, sort_keys=True, allow_nan=False):
                    return False
            elif item['kind'] == 'absent':
                if not isinstance(value, dict) or not isinstance(quoted, str) or not quoted or quoted in value:
                    return False
            else:
                return False
        except (ValueError, TypeError, OverflowError):
            return False
    return True


def normalize_judge_evidence(evidence):
    """Convert typed v2 transport to the unchanged strict v1 verification format.

    Quotes and absent keys are plain strings, not JSON encoded inside a string.
    Exact JSON values retain their type via value_json. Never search other paths
    or repair the content of a quote. Malformed rows are rejected, not dropped.
    """
    if not isinstance(evidence, list) or not evidence or len(evidence) > 12:
        return None
    result = []
    for item in evidence:
        if not isinstance(item, dict) or set(item) != {'path', 'kind', 'text', 'value_json'}:
            return None
        kind = item['kind']
        if kind in ('quote', 'absent'):
            if not isinstance(item['text'], str) or not item['text'].strip() or item['value_json'] is not None:
                return None
            value = json.dumps(item['text'], ensure_ascii=False)
        elif kind == 'value':
            if item['text'] is not None or not isinstance(item['value_json'], str):
                return None
            value = item['value_json']
        else:
            return None
        result.append({'path': item['path'], 'kind': kind, 'value_json': value})
    return result
