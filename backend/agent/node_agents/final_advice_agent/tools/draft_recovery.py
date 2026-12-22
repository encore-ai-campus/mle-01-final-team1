"""Bounded, sentence-local repair of presentation errors; no new model call.

Repair never accepts a raw result number. Known input quotations may be
rebound to an I reference. A damaged statement is otherwise reconstructed
from its own verified references; unaffected sentences and sections survive.
The canonical draft is still validated by the unchanged Output Guard.
"""
from __future__ import annotations

import re
from copy import deepcopy

from ..contracts import AdviceContractError
from ..individual_advice.candidate_authority import validate_authority_text
from .input_conditions import (draft_item, has_draft_ref, input_refs_in_literal,
                               period_ref, scenario_ref, repair_input_attribution)
from .metric_display import primary_metric_keys
from .response_builder import (TOKEN, build_advice, _section_text, _resolve_token,
                               _PROFILE_WRITE_CLAIM, SUMMARY_KINDS)
from .source_text import RAW_LINK
from .semantic_recovery import bind_result_literals, repair_empty_sections
from .goal_targets import bind_goal_literals, goal_label
from .response_builder import _summary_keys

_MAX_REPAIRS = 4
_SECTION_FIELD = re.compile(r'^sections\[([0-9]+)\]\.(title|body)$')
# Do not split a decimal number or a source token. Preserve blank lines and
# sentence boundaries so an unrelated valid conclusion is not regenerated.
_SENTENCE_BREAK = re.compile(r'(?<=[.!?。！？])(?=\s|$)|(?=\n)')
_SUMMARY_ERRORS = frozenset(('UNDECLARED_TEXT_REFERENCE', 'INVALID_SUMMARY_REFERENCES',
                             'METRIC_LABEL_CONFLICT'))


def _unique(values):
    return list(dict.fromkeys(values))


def _declared_refs(resolved, section):
    if not isinstance(section, dict):
        return []
    refs = section.get('refs')
    if (not isinstance(refs, list) or len(refs) > 80
            or not all(has_draft_ref(resolved, key) for key in refs)):
        return []
    return _unique(refs)


def _safe_section(resolved, section, index):
    if not isinstance(section, dict) or set(section) != {'title', 'body', 'refs'}:
        return False
    keys = _declared_refs(resolved, section)
    if section.get('refs') and not keys:
        return False
    try:
        for part, limit in (('title', 160), ('body', 6000)):
            validate_authority_text(resolved, section[part], field=f'sections[{index}].{part}')
            _section_text(resolved, section[part], keys, field=f'sections[{index}].{part}',
                          max_len=limit, title=part == 'title')
    except AdviceContractError:
        return False
    return True


def _visible_output(resolved, value, keys):
    return _unique(key for key in TOKEN.findall(value) if key in keys and key in resolved.items
                   and resolved.items[key]['kind'] in 'CMFTD')


def _unsafe_field(value):
    return (not isinstance(value, str) or RAW_LINK.search(value) or '<' in value or '>' in value
            or _PROFILE_WRITE_CLAIM.search(value))


def _permitted(exc, *, summary=False):
    details = exc.details or {}
    code, reason = str(exc), details.get('reason')
    if code == 'UNREFERENCED_NUMBER_LINK_OR_TOKEN':
        return reason == 'unreferenced_number' or (summary and reason == 'malformed_token')
    if code == 'INVALID_DRAFT_TEXT':
        return reason in ('empty_or_too_long', 'expanded_text_too_long',
                          'unauthorized_candidate_or_strategy_decision')
    return code in ('METRIC_LABEL_CONFLICT', 'INPUT_SCOPE_MISMATCH', 'INPUT_PROVENANCE_MISMATCH',
                    'GOAL_SCOPE_MISMATCH', 'COMPARISON_PROSE_MISMATCH',
                    'UNVERIFIED_PERSONAL_ELIGIBILITY', 'UNSUPPORTED_LOAN_CATALOG_CLAIM') or (
                        summary and code in _SUMMARY_ERRORS
                    )


def _group_result_refs(resolved, keys, *, summary=False):
    """Keep target, branch and period with each result, without inventing claims."""
    groups = {}
    for key in _unique(keys):
        item = resolved.items.get(key)
        if not item or item['kind'] not in (SUMMARY_KINDS if summary else 'CMFTD'):
            continue
        try:
            rendered = _resolve_token(item)
        except AdviceContractError:
            continue
        # Very long original texts remain in structured refs rather than an
        # overlong summary. Do not truncate original facts or source texts.
        if len(rendered) > (350 if summary else 2200):
            continue
        p, c = item['payload'], item['context']
        sid = p.get('scenario_id', c.get('scenario_id'))
        period = period_ref(resolved, key)
        # D tokens carry their own source/target direction. Never prefix a D
        # with one side of the comparison.
        branch = scenario_ref(resolved, sid) if sid is not None and item['kind'] != 'D' else None
        # Do not associate a candidate with an unrelated calculation period.
        scope = (branch, period, p.get('source_task_id'), item['internal'].get('alias'))
        groups.setdefault(scope, []).append(key)
    return groups


def _contextual_text(resolved, keys, *, summary=False, limit=None):
    lines, declared = [], []
    for (branch, period, _, _), group in _group_result_refs(resolved, keys, summary=summary).items():
        prefixes = []
        if branch:
            # A scoped calculation-input phrase can already include the branch.
            period_item = draft_item(resolved, period) if period else None
            if not period_item or period_item['context'].get('scenario_id') is None:
                prefixes.append(branch)
        if period:
            prefixes.append(period)
        if limit is not None:
            room = limit - len(_unique([*declared, *prefixes]))
            if room < 1:
                continue
            group = group[:room]
        if not group:
            continue
        # F and T are rendered as source-qualified phrases by the builder.
        # We do not infer new relationships or a strategy winner.
        label = ' · '.join('[[' + key + ']]' for key in prefixes)
        # Rebuild complete result sentences, not a bare token list.
        body = '. '.join('[[' + key + ']]입니다' for key in group) + '.'
        lines.append((label + ': ' if label else '') + body)
        declared.extend([*prefixes, *group])
    return ('; '.join(lines) if summary else '\n'.join('- ' + line for line in lines)), _unique(declared)


def _summary_from_verified_sections(resolved, draft, comparison):
    visible, declared = [], []
    for index, section in enumerate(draft['sections']):
        if not _safe_section(resolved, section, index):
            continue
        keys = _declared_refs(resolved, section)
        declared.extend(keys)
        visible.extend(_visible_output(resolved, section['body'], keys))
    if len(resolved.scenarios) > 1:
        per_branch = {sid: set() for sid in (s['id'] for s in resolved.scenarios)}
        for key in _unique([*visible, *declared]):
            item = resolved.items.get(key)
            if item and item['kind'] == 'M' and item['payload'].get('scenario_id') in per_branch:
                period = period_ref(resolved, key)
                if period:
                    per_branch[item['payload']['scenario_id']].add(period)
        periods = set().union(*per_branch.values())
        common_period = next(iter(periods)) if len(periods) == 1 and all(per_branch.values()) else None
        lead = '[[' + common_period + ']]를 기준으로 ' if common_period else ''
        message = ('동일 기준으로 검증된 지표만 비교합니다.'
                   if comparison and comparison.get('status') == 'comparable_metrics'
                   else '각 전략의 확인된 결과와 비교 제한을 구분하여 안내합니다.')
        return lead + message, [common_period] if common_period else []
    allocations = [key for key in _unique([*visible, *declared]) if key in resolved.items
                   and goal_label(resolved.items[key]) and resolved.items[key]['payload'].get('name') == 'monthly_allocation_krw']
    if allocations:
        result, keys = _contextual_text(resolved, allocations[:4], summary=True, limit=8)
        if result:
            return result, keys
    primary = primary_metric_keys(resolved.items, visible, resolved.question, limit=1, explicit_only=True)
    if not primary:
        primary = primary_metric_keys(resolved.items, declared, resolved.question, limit=1)
    if primary:
        result, keys = _contextual_text(resolved, primary, summary=True, limit=8)
        if result:
            return result, keys
    fact_keys = [key for key in _unique([*visible, *declared])
                 if key in resolved.items and resolved.items[key]['kind'] == 'F']
    result, keys = _contextual_text(resolved, fact_keys[:1], summary=True, limit=8)
    if result:
        return result, keys
    if any(key in resolved.items and resolved.items[key]['kind'] == 'C' for key in declared):
        return '확인된 후보와 조건을 아래에 정리했습니다.', []
    return '확인된 결과와 적용 조건을 아래에 정리했습니다.', []


def _section_replacement(resolved, keys):
    # Last resort, only inside the affected section's existing result scope.
    primary = primary_metric_keys(resolved.items, keys, resolved.question, limit=4)
    chosen = _unique([*primary, *[key for key in keys if key in resolved.items
                                 and resolved.items[key]['kind'] in 'CMFTD']])[:6]
    return _contextual_text(resolved, chosen)


def _validate_piece(resolved, value, keys, field, *, title=False, summary=False):
    validate_authority_text(resolved, value, field=field)
    return _section_text(resolved, value, keys, field=field,
                         max_len=1200 if summary else (160 if title else 6000),
                         title=title, kinds=SUMMARY_KINDS if summary else None,
                         literal_refs=not summary)


def _repair_sentences(resolved, value, keys, field, *, summary=False, title=False):
    """Return revised field and refs, preserving every independently safe span."""
    result, added = [], []
    last_rebuilt = False

    def append_piece(piece, original, *, rebuilt=False):
        nonlocal last_rebuilt
        if result:
            leading = original[:len(original) - len(original.lstrip())]
            separator = '\n' if (not summary and not title and ('\n' in leading or rebuilt or last_rebuilt)) else ' '
            result.append(separator)
        result.append(piece)
        last_rebuilt = rebuilt

    stats = {'preserved_fragments': 0, 'replaced_fragments': 0, 'discarded_fragments': 0,
             'input_bindings': 0, 'result_bindings': 0}
    if _unsafe_field(value):
        return None, [], stats
    if not summary and any(key not in keys for key in TOKEN.findall(value)):
        # Never hide an undeclared body reference behind another repair.
        return None, [], stats
    fragments = [value] if title else [s for s in _SENTENCE_BREAK.split(value) if s.strip()]
    for fragment in fragments:
        trimmed = fragment.strip()
        visible = _visible_output(resolved, trimmed, keys)
        # Use a fragment's actual result tokens when available, not a numeric
        # coincidence elsewhere. A literal can only become an I, never an M.
        target_bound, goal_keys = bind_goal_literals(resolved, trimmed, keys) if not title else (trimmed, [])
        converted, input_keys = input_refs_in_literal(resolved, target_bound, visible or keys, title=title)
        converted = repair_input_attribution(resolved, converted)
        converted, result_keys = bind_result_literals(resolved, converted, keys)
        result_keys = _unique([*goal_keys, *result_keys])
        scoped = _unique([*keys, *added, *input_keys, *result_keys])
        try:
            _validate_piece(resolved, converted, scoped, field, title=title, summary=summary)
            append_piece(converted, fragment)
            added.extend([*input_keys, *result_keys])
            stats['preserved_fragments'] += 1
            stats['input_bindings'] += len(input_keys)
            stats['result_bindings'] += len(result_keys)
            continue
        except AdviceContractError as exc:
            if not _permitted(exc, summary=summary):
                raise
            if str(exc) == 'UNSUPPORTED_LOAN_CATALOG_CLAIM':
                if title:
                    stats['discarded_fragments'] += 1
                else:
                    append_piece('현재 대출 상품 조회 범위는 전세자금대출입니다.', fragment, rebuilt=True)
                    stats['replaced_fragments'] += 1
                continue
        # A sentence with a damaged label/number is not trusted as an entire
        # claim. Preserve the explicitly referenced results and their identity.
        if not title:
            replacement, replacement_refs = _contextual_text(
                resolved, _unique([*visible, *result_keys]), summary=summary, limit=8 if summary else None)
            if replacement:
                append_piece(replacement, fragment, rebuilt=True)
                added.extend(replacement_refs)
                stats['replaced_fragments'] += 1
                continue
        stats['discarded_fragments'] += 1
    if not result:
        return None, [], stats
    # Preserve sentence order and line breaks for bullet/paragraph boundaries.
    joined = ''.join(result)
    final_keys = _unique([*keys, *added])
    if summary:
        final_keys = _unique(TOKEN.findall(joined))
    if len(final_keys) > (8 if summary else 80):
        return None, [], stats
    try:
        _validate_piece(resolved, joined, final_keys, field, title=title, summary=summary)
    except AdviceContractError as exc:
        if not _permitted(exc, summary=summary):
            raise
        return None, [], stats
    return joined, final_keys, stats


def _summary_allowed(resolved, draft):
    keys = []
    declared = draft.get('summary_refs')
    if isinstance(declared, list) and len(declared) <= 8:
        keys.extend(key for key in declared if has_draft_ref(resolved, key)
                    and draft_item(resolved, key)['kind'] in SUMMARY_KINDS)
    for index, section in enumerate(draft['sections']):
        if _safe_section(resolved, section, index):
            keys.extend(key for key in _declared_refs(resolved, section)
                        if draft_item(resolved, key)['kind'] in SUMMARY_KINDS)
    return _unique(keys)


def compose_with_recovery(resolved, draft, comparison):
    """Return advice, validated canonical draft and value-free diagnostics."""
    current = draft
    repairs, repaired_fields = [], set()
    minimal = repair_empty_sections(resolved, current, _summary_keys, _section_text)
    if minimal is not None:
        current = minimal
        repairs.append({'field': 'sections', 'code': 'INVALID_DRAFT_SECTIONS',
                        'reason': 'verified_summary_only_lookup', 'mode': 'minimal_verified_section'})
        repaired_fields.add('sections')
    for _ in range(_MAX_REPAIRS + 1):
        try:
            return build_advice(resolved, current, comparison), current, repairs
        except AdviceContractError as exc:
            details = exc.details or {}
            field, reason, code = details.get('field', ''), details.get('reason', ''), str(exc)
            if (resolved.general or not resolved.accepted or not resolved.items
                    or not isinstance(current, dict) or field in repaired_fields
                    or len(repairs) >= _MAX_REPAIRS or not _permitted(exc, summary=field == 'summary')):
                raise
            if field == 'summary':
                value = current.get('summary')
                if _unsafe_field(value):
                    raise
                allowed = _summary_allowed(resolved, current)
                repaired, refs, stats = _repair_sentences(resolved, value, allowed, field, summary=True)
                mode = 'sentence_repair'
                # A generic surviving phrase cannot replace a lost numerical
                # conclusion. Supplement only from safe verified body scope.
                if not repaired or (stats['discarded_fragments'] and not any(key in resolved.items for key in refs)):
                    fallback, fallback_refs = _summary_from_verified_sections(resolved, current, comparison)
                    if repaired and len(_unique([*refs, *fallback_refs])) <= 8 and len(repaired) + len(fallback) < 1200:
                        repaired, refs = repaired.rstrip() + ' ' + fallback, _unique([*refs, *fallback_refs])
                    else:
                        repaired, refs = fallback, fallback_refs
                    mode = 'scoped_summary'
                current = deepcopy(current)
                current['summary'], current['summary_refs'] = repaired, refs
            else:
                match = _SECTION_FIELD.fullmatch(field)
                if match is None:
                    raise
                index, part = int(match.group(1)), match.group(2)
                sections = current['sections']
                section = sections[index]
                value = section[part]
                if _unsafe_field(value) or any(key not in _declared_refs(resolved, section) for key in TOKEN.findall(value)):
                    raise
                keys = _declared_refs(resolved, section)
                output_keys = [key for key in keys if key in resolved.items]
                safe_body = part == 'title' and _safe_section(resolved, {**section, 'title': '확인된 결과'}, index)
                if not keys and not safe_body:
                    raise
                sibling_ok = any(i != index and _safe_section(resolved, s, i) for i, s in enumerate(sections))
                summary_ok = any(key in resolved.items for key in current.get('summary_refs', []))
                repaired, refs, stats = _repair_sentences(resolved, value, keys, field, title=part == 'title')
                mode = 'sentence_repair'
                if not output_keys and not safe_body and (not repaired or not stats['input_bindings']):
                    raise
                # Retain the legacy hard failure for an isolated invented raw
                # body amount with no referenced result or bound input span.
                if (not repaired or (stats['discarded_fragments'] and not stats['input_bindings']
                        and not _visible_output(resolved, repaired, refs) and not stats['replaced_fragments'])):
                    if not sibling_ok and not summary_ok and not safe_body and code not in (
                            'METRIC_LABEL_CONFLICT', 'GOAL_SCOPE_MISMATCH', 'COMPARISON_PROSE_MISMATCH'):
                        raise
                    if part == 'title':
                        repaired, refs = '확인된 결과', keys
                    else:
                        replacement, new_refs = _section_replacement(resolved, output_keys)
                        if not replacement:
                            raise
                        # A safe independent sentence is not discarded merely
                        # because the damaged one needed a scoped fallback.
                        repaired = '\n'.join(part for part in (repaired, replacement) if part)
                        refs = _unique([*keys, *new_refs])
                    mode = 'scoped_fallback'
                if len(refs) > 80:
                    raise
                current = deepcopy(current)
                current['sections'][index][part] = repaired
                current['sections'][index]['refs'] = refs
            repairs.append({'field': field, 'code': code, 'reason': reason, 'mode': mode, **stats})
            repaired_fields.add(field)
    raise AssertionError('bounded advice repair loop exhausted')
