"""Bounded deterministic repair of presentation-only errors.

All repaired drafts pass the same strict builder and Output Guard. The model
is not called again. Unknown body refs, unsafe links, authority overrides and
unverified profile-write claims remain hard failures.
"""
from __future__ import annotations

import re
from copy import deepcopy

from ..contracts import AdviceContractError
from .metric_display import primary_metric_keys
from .response_builder import TOKEN, build_advice, _section_text, _resolve_token, _PROFILE_WRITE_CLAIM, SUMMARY_KINDS

_MAX_REPAIRS = 4
_SECTION_FIELD = re.compile(r'^sections\[([0-9]+)\]\.(title|body)$')
_NUMBER_ERRORS = frozenset(('unreferenced_number', 'malformed_token'))
_SUMMARY_ERRORS = frozenset(('UNDECLARED_TEXT_REFERENCE', 'INVALID_SUMMARY_REFERENCES',
                             'METRIC_LABEL_CONFLICT'))


def _declared_refs(resolved, section):
    if not isinstance(section, dict):
        return []
    refs = section.get('refs')
    if (not isinstance(refs, list) or len(refs) > 80
            or not all(isinstance(key, str) and key in resolved.items for key in refs)):
        return []
    return list(dict.fromkeys(refs))


def _safe_section(resolved, section, index):
    if not isinstance(section, dict) or set(section) != {'title', 'body', 'refs'}:
        return False
    keys = _declared_refs(resolved, section)
    if section.get('refs') and not keys:
        return False
    try:
        for part, limit in (('title', 160), ('body', 6000)):
            _section_text(resolved, section[part], keys, field=f'sections[{index}].{part}',
                          max_len=limit, title=part == 'title')
    except AdviceContractError:
        return False
    return True


def _summary_from_verified_sections(resolved, draft, comparison):
    visible, declared = [], []
    for index, section in enumerate(draft['sections']):
        if not _safe_section(resolved, section, index):
            continue
        keys = _declared_refs(resolved, section)
        declared.extend(keys)
        visible.extend(key for key in TOKEN.findall(section['body']) if key in keys)
    if len(resolved.scenarios) > 1:
        return ('각 전략에서 확인된 결과를 나누어 안내합니다. '
                '동일 기준으로 검증된 항목만 비교합니다.' if comparison and comparison.get('status') == 'comparable_metrics'
                else '각 전략의 확인된 결과와 비교 제한을 구분하여 안내합니다.'), []
    # Prefer a relevant metric explicitly used by the model. If the model only
    # declared the evidence, the same verified scope may still supply a result.
    primary = primary_metric_keys(resolved.items, visible, resolved.question, limit=1,
                                  explicit_only=True)
    if not primary:
        primary = primary_metric_keys(resolved.items, declared, resolved.question, limit=1)
    if primary:
        key = primary[0]
        return '계산 결과: [[' + key + ']].', [key]
    if any(resolved.items[key]['kind'] == 'C' for key in declared):
        return '확인된 후보와 조건을 아래에 정리했습니다.', []
    return '확인된 결과와 적용 조건을 아래에 정리했습니다.', []


def _section_replacement(resolved, keys):
    # Recover only from references already declared for this section. Group
    # multiple scenarios explicitly rather than calling a cross-branch winner.
    scenario_order = {s['id']: i for i, s in enumerate(resolved.scenarios)}
    ordinals = ('첫 번째 전략', '두 번째 전략', '세 번째 전략')
    primary = primary_metric_keys(resolved.items, keys, resolved.question, limit=4)
    chosen = list(dict.fromkeys([*primary, *[key for key in keys if resolved.items[key]['kind'] == 'C'],
                                 *[key for key in keys if resolved.items[key]['kind'] in ('M', 'F', 'T', 'D')]]))
    lines = []
    for key in chosen:
        item = resolved.items[key]
        try:
            rendered = _resolve_token(item)
        except AdviceContractError:
            continue
        if len(rendered) > 1600:
            continue
        sid = item['payload'].get('scenario_id')
        if item['kind'] == 'C':
            sid = item['context'].get('scenario_id')
        index = scenario_order.get(sid)
        prefix = (ordinals[index] + ': ' if len(scenario_order) > 1 and index is not None
                  and index < len(ordinals) else '')
        lines.append('- ' + prefix + '[[' + key + ']]')
        if len(lines) >= 6:
            break
    return '\n'.join(lines) if lines else None


def compose_with_recovery(resolved, draft, comparison):
    """Return (advice, canonical_draft, sanitized repair diagnostics)."""
    current = draft
    repairs = []
    repaired_fields = set()
    for _ in range(_MAX_REPAIRS + 1):
        try:
            advice = build_advice(resolved, current, comparison)
            return advice, current, repairs
        except AdviceContractError as exc:
            details = exc.details or {}
            field = details.get('field', '')
            reason = details.get('reason', '')
            code = str(exc)
            if (resolved.general or not resolved.accepted or not resolved.items or
                    not isinstance(current, dict) or field in repaired_fields or len(repairs) >= _MAX_REPAIRS):
                raise
            number_error = code == 'UNREFERENCED_NUMBER_LINK_OR_TOKEN' and reason in _NUMBER_ERRORS
            length_error = code == 'INVALID_DRAFT_TEXT' and reason in ('empty_or_too_long', 'expanded_text_too_long')
            if field == 'summary' and (number_error or length_error or code in _SUMMARY_ERRORS):
                # Reject unsafe markup/URL even if the first failure was a bad
                # declaration; no arbitrary model string is ever copied.
                value = current.get('summary')
                from .source_text import RAW_LINK
                if (not isinstance(value, str) or RAW_LINK.search(value) or '<' in value or '>' in value
                        or _PROFILE_WRITE_CLAIM.search(value)):
                    raise
                current = deepcopy(current)
                # A valid existing token can be promoted to summary_refs only
                # when independently declared in a safe body section. Do not
                # guess which reference an arbitrary numeric literal meant.
                tokens = list(dict.fromkeys(TOKEN.findall(value)))
                body_keys = {key for i, section in enumerate(current['sections'])
                             if _safe_section(resolved, section, i)
                             for key in _declared_refs(resolved, section)}
                retain = len(tokens) <= 8 and all(
                    key in body_keys and resolved.items[key]['kind'] in SUMMARY_KINDS for key in tokens)
                if retain:
                    try:
                        _section_text(resolved, value, tokens, field='summary', max_len=1200,
                                      kinds=SUMMARY_KINDS, literal_refs=False)
                    except AdviceContractError:
                        retain = False
                if retain:
                    current['summary_refs'] = tokens
                else:
                    current['summary'], current['summary_refs'] = _summary_from_verified_sections(
                        resolved, current, comparison)
            else:
                match = _SECTION_FIELD.fullmatch(field)
                if match is None or not (number_error or length_error or code == 'METRIC_LABEL_CONFLICT'):
                    raise
                index, part = int(match.group(1)), match.group(2)
                sections = current['sections']
                section = sections[index]
                keys = _declared_refs(resolved, section)
                # Legacy single-section raw numbers still fail closed. A
                # correctly scoped explicit label conflict may be repaired
                # without discarding that section's verified metrics.
                sibling_ok = any(i != index and _safe_section(resolved, s, i)
                                 for i, s in enumerate(sections))
                summary_ok = bool(current.get('summary_refs'))
                if not keys or (not sibling_ok and not summary_ok and code != 'METRIC_LABEL_CONFLICT'):
                    raise
                current = deepcopy(current)
                if part == 'title':
                    current['sections'][index]['title'] = '확인된 결과'
                else:
                    body = _section_replacement(resolved, keys)
                    if not body:
                        raise
                    current['sections'][index]['body'] = body
            repairs.append({'field': field, 'code': code, 'reason': reason})
            repaired_fields.add(field)
    raise AssertionError('bounded advice repair loop exhausted')
