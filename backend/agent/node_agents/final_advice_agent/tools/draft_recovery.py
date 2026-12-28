"""Bounded, sentence-local repair of presentation errors; no new model call.

Repair never accepts a raw result number. Known input quotations may be
rebound to an I reference. A damaged statement is otherwise reconstructed
from its own verified references; unaffected sentences and sections survive.
The canonical draft is still validated by the unchanged Output Guard.
"""
from __future__ import annotations

import re
from copy import deepcopy
from time import perf_counter

from ..contracts import AdviceContractError
from ..individual_advice.candidate_authority import validate_authority_text
from .input_conditions import (draft_item, has_draft_ref, input_refs_in_literal,
                               period_ref, scenario_ref, repair_input_attribution)
from .metric_display import primary_metric_keys
from .response_builder import (TOKEN, build_advice, _section_text, _resolve_token,
                               _PROFILE_WRITE_CLAIM, SUMMARY_KINDS)
from .result_owners import CODE as RESULT_OWNER_MISMATCH, candidate_ref
from .source_text import RAW_LINK
from .semantic_recovery import bind_result_literals, repair_empty_sections
from .native_relations import bind_native_relation_literals, relation_for_keys
from .reference_semantics import rebind_input_roles
from .scoped_recovery import (bind_exact_fact_sentence, fact_field_replacement,
                              fact_fallback_draft, recover_scenario_declarations)
from .goal_targets import bind_goal_literals, goal_label
from .response_builder import _summary_keys
from .input_conditions import (input_catalog, bind_scoped_condition_literals,
                               rebuild_declared_conditions, scoped_condition_conflict)
from .presentation_refinements import verified_empty_search, empty_search_summary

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
                    'GOAL_SCOPE_MISMATCH', 'COMPARISON_PROSE_MISMATCH', RESULT_OWNER_MISMATCH,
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
        scope = (branch, period, candidate_ref(resolved, item), p.get('source_task_id'), item['internal'].get('alias'))
        groups.setdefault(scope, []).append(key)
    # Results headed by their own product need no separate product line; a
    # wrongly attributed name in the damaged sentence must not head them.
    if any(scope[2] for scope in groups):
        groups = {scope: [k for k in rows if resolved.items[k]['kind'] != 'C'] for scope, rows in groups.items()}
    return {scope: rows for scope, rows in groups.items() if rows}


def _contextual_text(resolved, keys, *, summary=False, limit=None):
    lines, declared = [], []
    for (branch, period, product, _, _), group in _group_result_refs(resolved, keys, summary=summary).items():
        prefixes = []
        if branch:
            # A scoped calculation-input phrase can already include the branch.
            period_item = draft_item(resolved, period) if period else None
            if not period_item or period_item['context'].get('scenario_id') is None:
                prefixes.append(branch)
        if product:
            prefixes.append(product)
        if period:
            prefixes.append(period)
        if limit is not None:
            room = limit - len(_unique([*declared, *prefixes]))
            if room < 1:
                continue
            group = group[:room]
        if not group:
            continue
        relation = relation_for_keys(resolved, group)
        if relation is not None and set(group) == set(relation[1]):
            spec, relation_keys = relation
            body = spec.sentence.format(*relation_keys)
            label = ' · '.join('[[' + key + ']]' for key in prefixes)
            lines.append((label + ': ' if label else '') + body)
            declared.extend([*prefixes, *relation_keys])
            continue
        # F and T are rendered as source-qualified phrases by the builder.
        # We do not infer new relationships or a strategy winner.
        label = ' · '.join('[[' + key + ']]' for key in prefixes)
        # Rebuild complete result sentences, not a bare token list.
        body = '. '.join('[[' + key + ']]입니다' for key in group) + '.'
        lines.append((label + ': ' if label else '') + body)
        declared.extend([*prefixes, *group])
    return ('; '.join(lines) if summary else '\n'.join('- ' + line for line in lines)), _unique(declared)


def _verified_sections(resolved, draft):
    # Called only after summary validation failed. A presentation-only heading
    # must not make a safe body unavailable for independent summary recovery.
    safe = []
    for index, section in enumerate(draft['sections']):
        if _safe_section(resolved, section, index):
            safe.append(section)
            continue
        if (not isinstance(section, dict) or set(section) != {'title', 'body', 'refs'}
                or _unsafe_field(section['title'])):
            continue
        keys = _declared_refs(resolved, section)
        field = f'sections[{index}].title'
        try:
            _validate_piece(resolved, section['title'], keys, field, title=True)
        except AdviceContractError as exc:
            reason = (exc.details or {}).get('reason')
            if (_repairable_heading(str(exc), reason)
                    and _safe_section(resolved, {**section, 'title': _neutral_heading(resolved, section)}, index)):
                safe.append(section)
    return safe


def _summary_from_verified_sections(resolved, draft, comparison, *, safe_sections=None):
    visible, declared = [], []
    for section in (_verified_sections(resolved, draft) if safe_sections is None else safe_sections):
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


def _bind_unavailable_period(resolved, value):
    """Quote an exact question period in a verified missing-calculation notice.

    This is not permission to attach a question duration to a product or a
    computed value. A partially completed, non-scenario consultation with no
    surviving calculation result may explain the unavailable projection.
    """
    if (resolved.general or resolved.scenarios or not (resolved.blocked or resolved.omissions)
            or any(i['kind'] == 'D' or (i['kind'] == 'M' and not i['payload'].get('candidate_id'))
                   for i in resolved.items.values()) or TOKEN.search(value)):
        return value, []
    # Closed grammar: one explicit missing-result statement, not a number
    # extraction rule for arbitrary financial prose. The period must be the
    # exact, unique question quotation (no conversion or inferred scope).
    match = re.fullmatch(
        r'(?:(?:앞으로|요청하신|질문하신)\s+)?'
        r'(?P<period>\d{1,3}\s*(?:개월|년)\s*(?:뒤|후))\s*'
        r'(?:(?:예상|전망)\s*)?(?P<target>순\s*자산|총\s*자산|계산\s*결과|전망\s*결과)'
        r'\s*(?:은|는|이|가|을|를)\s*(?:(?:현재|아직|이번 상담에서)\s*)?'
        r'(?:(?:확인|계산|산출)(?:하지\s*못했습니다|할\s*수\s*없습니다|되지\s*않았습니다)'
        r'|(?:확인된\s*)?(?:자료|계산값|계산\s*결과)(?:가|이)\s*없어\s*'
        r'(?:금액을\s*)?(?:확인|안내|제시|제공)(?:해\s*드릴\s*수\s*없습니다|드릴\s*수\s*없습니다|할\s*수\s*없습니다))'
        r'[.。]?', value)
    if not match or re.sub(r'\s+', '', match['target']) not in re.sub(r'\s+', '', resolved.question or ''):
        return value, []
    periods = [(k, i['context']['literal']) for k, i in input_catalog(resolved).items()
               if i['context'].get('source') == 'user_question' and i['context'].get('role') == 'period']
    if len(periods) != 1:
        return value, []
    key, literal = periods[0]
    if re.sub(r'\s+', '', literal) != re.sub(r'\s+', '', match['period']):
        return value, []
    return value[:match.start('period')] + '[[' + key + ']]' + value[match.end('period'):], [key]


def _only_bound_limitation(stats):
    """An empty declaration list gains only a proven input quotation."""
    return bool(stats['unavailable_period_bindings'] and not stats['discarded_fragments']
                and not stats['replaced_fragments'])


def _heading_replacement_state(resolved, section, index):
    """A safe heading can precede a separately recoverable body error.

    Never trust the pending body or change it here. Prove that the existing
    sentence repair can preserve a verified span, then let the ordinary full
    builder expose the body error on the next iteration.
    """
    if _safe_section(resolved, section, index):
        return 'verified'
    if not isinstance(section, dict) or set(section) != {'title', 'body', 'refs'}:
        return None
    keys = _declared_refs(resolved, section)
    body = section['body']
    if (not isinstance(section['refs'], list) or (section['refs'] and not keys)
            or _unsafe_field(body) or any(k not in keys for k in TOKEN.findall(body))):
        return None
    field = f'sections[{index}]'
    try:
        _validate_piece(resolved, section['title'], keys, field + '.title', title=True)
    except AdviceContractError:
        return None
    try:
        _validate_piece(resolved, body, keys, field + '.body')
    except AdviceContractError as exc:
        if not _permitted(exc):
            return None
    else:
        # The complete section failed a different structural check.
        return None
    try:
        repaired, refs, stats = _repair_sentences(resolved, body, keys, field + '.body')
    except AdviceContractError:
        return None
    if not repaired or (not keys and not _only_bound_limitation(stats)):
        return None
    if (_visible_output(resolved, repaired, refs) or stats['input_bindings']
            or stats['condition_reconstructions']):
        return 'deferred'
    return None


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
             'input_bindings': 0, 'result_bindings': 0, 'condition_reconstructions': 0,
             'unavailable_period_bindings': 0, 'native_relation_bindings': 0, 'input_role_bindings': 0}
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
        relation_bound, relation_keys = (bind_native_relation_literals(resolved, trimmed, keys)
                                         if not title else (trimmed, []))
        role_bound, role_keys = (rebind_input_roles(resolved, relation_bound, _unique([*keys, *relation_keys]))
                                 if not title else (relation_bound, []))
        target_bound, goal_keys = bind_goal_literals(resolved, role_bound, keys) if not title else (role_bound, [])
        # Try the role/scope-bound grammar before the legacy local binder.
        scoped_bound, scoped_keys = (bind_scoped_condition_literals(resolved, target_bound, keys)
                                     if not title and not summary else (target_bound, []))
        if not title and not summary and scoped_condition_conflict(resolved, scoped_bound, _unique([*keys, *scoped_keys])):
            converted, input_keys = scoped_bound, []
        else:
            converted, input_keys = input_refs_in_literal(resolved, scoped_bound, visible or keys, title=title)
        limitation_keys = []
        if not title and not summary:
            converted, limitation_keys = _bind_unavailable_period(resolved, converted)
        input_keys = _unique([*scoped_keys, *input_keys, *limitation_keys, *role_keys])
        converted = repair_input_attribution(resolved, converted)
        converted, result_keys = bind_result_literals(resolved, converted, keys)
        result_keys = _unique([*goal_keys, *result_keys, *relation_keys])
        scoped = _unique([*keys, *added, *input_keys, *result_keys])
        try:
            _validate_piece(resolved, converted, scoped, field, title=title, summary=summary)
            append_piece(converted, fragment)
            added.extend([*input_keys, *result_keys])
            stats['preserved_fragments'] += 1
            stats['input_bindings'] += len(input_keys)
            stats['unavailable_period_bindings'] += len(limitation_keys)
            stats['result_bindings'] += len(result_keys)
            stats['native_relation_bindings'] += int(bool(relation_keys))
            stats['input_role_bindings'] += len(role_keys)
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
            failure = (str(exc), (exc.details or {}).get('reason'))
        # A condition-only fragment can be reconstructed from the original
        # declared native inputs when literal rebinding was ambiguous. Never
        # guess a branch from a matching value; the verified semantic contract
        # supplies core results and limitations through the usual builder.
        if (not title and not summary
                and failure == ('UNREFERENCED_NUMBER_LINK_OR_TOKEN', 'unreferenced_number')):
            replacement, condition_keys = rebuild_declared_conditions(resolved, trimmed, keys)
            if replacement:
                try:
                    _validate_piece(resolved, replacement, _unique([*keys, *condition_keys]), field)
                except AdviceContractError:
                    pass
                else:
                    append_piece(replacement, fragment, rebuilt=True)
                    added.extend(condition_keys)
                    stats['replaced_fragments'] += 1
                    stats['condition_reconstructions'] += 1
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


def _summary_allowed(resolved, draft, *, safe_sections=None):
    keys = []
    declared = draft.get('summary_refs')
    if isinstance(declared, list) and len(declared) <= 8:
        keys.extend(key for key in declared if has_draft_ref(resolved, key)
                    and draft_item(resolved, key)['kind'] in SUMMARY_KINDS)
    for section in (_verified_sections(resolved, draft) if safe_sections is None else safe_sections):
        keys.extend(key for key in _declared_refs(resolved, section)
                    if draft_item(resolved, key)['kind'] in SUMMARY_KINDS)
    return _unique(keys)


def _canonical_declarations(resolved, raw, *, kinds=None, limit):
    """Repair serialization of a known ID only; no new token option or authority."""
    from .reference_forms import declaration_id
    if not isinstance(raw, list) or len(raw) > limit:
        return None
    keys = []
    for entry in raw:
        key = declaration_id(entry)
        if not key or not has_draft_ref(resolved, key):
            return None
        if kinds is not None and draft_item(resolved, key)['kind'] not in kinds:
            return None
        keys.append(key)
    return _unique(keys)


def _repair_summary_declarations(resolved, draft, safe_sections):
    """Retain the complete original prose and its :v options when possible.

    Text IDs must have been declared in the summary (possibly serialized with
    :v) or in an independently safe section. Unused output IDs can be removed
    only if their evidence is still declared in a safe body. This is a repair
    of metadata, not permission to introduce a new result or scope.
    """
    raw = draft.get('summary_refs')
    original = _canonical_declarations(resolved, raw, kinds=SUMMARY_KINDS, limit=8)
    value = draft.get('summary')
    if original is None or _unsafe_field(value):
        return None
    visible = _unique(TOKEN.findall(value))
    if not visible or len(visible) > 8 or any(
            not has_draft_ref(resolved, k) or draft_item(resolved, k)['kind'] not in SUMMARY_KINDS
            for k in visible):
        return None
    body = {k for section in safe_sections for k in _declared_refs(resolved, section)}
    if not set(visible) <= set(original) | body:
        return None
    if any(k in resolved.items and k not in body for k in set(original) - set(visible)):
        return None
    if raw == visible:
        return None
    try:
        _validate_piece(resolved, value, visible, 'summary', summary=True)
    except AdviceContractError:
        return None
    return visible


def _repair_section_declarations(resolved, section, index):
    if not isinstance(section, dict) or set(section) != {'title', 'body', 'refs'}:
        return None
    keys = _canonical_declarations(resolved, section['refs'], limit=80)
    if keys is None or keys == section['refs']:
        return None
    if not _safe_section(resolved, {**section, 'refs': keys}, index):
        return None
    return keys


def _repairable_heading(code, reason):
    """Presentation-only errors; authority/provenance/unsafe text stay strict."""
    return (code in ('UNDECLARED_TEXT_REFERENCE', RESULT_OWNER_MISMATCH)
            or (code == 'UNREFERENCED_NUMBER_LINK_OR_TOKEN'
                and reason in ('unreferenced_number', 'malformed_token'))
            or (code == 'INVALID_DRAFT_TEXT'
                and reason in ('empty_or_too_long', 'expanded_text_too_long')))


def _neutral_heading(resolved, section):
    # Use the verified section role, never the rejected title or its raw number.
    kinds = {resolved.items[k]['kind'] for k in _declared_refs(resolved, section)
             if k in resolved.items}
    if not kinds:
        return '확인 범위 및 제한'
    if kinds <= {'C', 'F', 'T'}:
        return '확인된 결과' if 'C' in kinds else '조회 근거'
    return '확인된 결과'


def _timed_build(resolved, draft, comparison):
    start = perf_counter()
    timing = resolved.composition_timing
    timing['builder_attempts'] += 1
    try:
        return build_advice(resolved, draft, comparison)
    finally:
        timing['builder_seconds'] += perf_counter() - start


def _repair_fact_body(resolved, section, index):
    """Preserve valid sentences; rebuild only rejected exact-lookup prose."""
    authority = fact_field_replacement(resolved, section)
    if authority is None or _unsafe_field(section['body']):
        return None
    _, keys = authority
    field = f'sections[{index}].body'
    pieces, bound, discarded = [], [], 0
    for fragment in _SENTENCE_BREAK.split(section['body']):
        if not fragment.strip():
            continue
        original = fragment.strip()
        revised, refs = bind_exact_fact_sentence(resolved, original, keys)
        try:
            _validate_piece(resolved, revised, keys, field)
        except AdviceContractError as error:
            if (str(error), (error.details or {}).get('reason')) != (
                    'UNREFERENCED_NUMBER_LINK_OR_TOKEN', 'unreferenced_number'):
                return None
            discarded += 1
        else:
            pieces.append(revised)
            bound.extend(refs)
    if not bound and not discarded:
        return None
    if discarded:
        narrated = set(TOKEN.findall('\n'.join(pieces)))
        # All substituted facts were already declared in this exact lookup.
        # No claim from the invalid sentence survives by numeric similarity.
        pieces.extend('[[' + key + ']]' for key in keys if key not in narrated)
    body = '\n'.join(pieces)
    if not body or body == section['body']:
        return None
    _validate_piece(resolved, body, keys, field)
    return body, keys, {'fact_bindings': len(_unique(bound)),
                        'discarded_fragments': discarded,
                        'preserved_fragments': len(pieces) - sum(
                            piece in {'[[' + key + ']]' for key in keys} for piece in pieces)}


def _compose_with_recovery(resolved, draft, comparison):
    """Return advice, validated canonical draft and value-free diagnostics."""
    current = draft
    repairs, repaired_fields = [], set()
    resolved.draft_recovery_attempts = repairs
    resolved.composition_timing = {'builder_attempts': 0, 'builder_seconds': 0.0}
    minimal = (repair_empty_sections(resolved, current, _summary_keys, _section_text)
               if isinstance(current, dict) and current.get('sections') == [] else None)
    if minimal is not None:
        current = minimal
        repairs.append({'field': 'sections', 'code': 'INVALID_DRAFT_SECTIONS',
                        'reason': 'verified_summary_only_lookup', 'mode': 'minimal_verified_section'})
        repaired_fields.add('sections')
    previous_draft = previous_error = None
    for _ in range(_MAX_REPAIRS + 1):
        # Every successful branch below creates a new canonical draft. Do
        # not spend another builder attempt on an identical repair. The
        # existing per-field and global bounds remain unchanged.
        if previous_error is not None and current == previous_draft:
            resolved.composition_timing['repair_no_progress'] = True
            raise previous_error
        try:
            return _timed_build(resolved, current, comparison), current, repairs
        except AdviceContractError as exc:
            details = exc.details or {}
            field, reason, code = details.get('field', ''), details.get('reason', ''), str(exc)
            resolved.recovery_outcome['builder_errors'].append({'field': field, 'code': code, 'reason': reason})
            title_match = _SECTION_FIELD.fullmatch(field)
            # Track distinct failure signatures. Declaration repair may be
            # followed by a raw-number or other independent field error.
            already_tried = any(r['field'] == field and r['code'] == code and r.get('reason') == reason for r in repairs)
            scoped_declarations = bool(title_match and code == 'UNDECLARED_TEXT_REFERENCE')
            title_repairable = bool(title_match and title_match.group(2) == 'title'
                                    and _repairable_heading(code, reason))
            empty_search = not resolved.items and verified_empty_search(resolved)
            refs_match = re.fullmatch(r'sections\[([0-9]+)\]\.refs', field)
            declaration_error = bool(refs_match and code == 'INVALID_SECTION_REFERENCES')
            if (resolved.general or not resolved.accepted
                    or (not resolved.items and not (empty_search and (field == 'summary' or title_repairable
                                                                      or declaration_error)))
                    or not isinstance(current, dict) or field in repaired_fields or already_tried
                    or len(repairs) >= _MAX_REPAIRS
                    or (not title_repairable and not declaration_error and not scoped_declarations
                        and not _permitted(exc, summary=field == 'summary'))):
                raise
            previous_draft, previous_error = current, exc
            if scoped_declarations:
                index, part = int(title_match.group(1)), title_match.group(2)
                section = current['sections'][index]
                keys = recover_scenario_declarations(resolved, section, part=part)
                if keys is not None and not _unsafe_field(section[part]):
                    try:
                        _validate_piece(resolved, section[part], keys, field, title=part == 'title')
                    except AdviceContractError as pending:
                        # A subsequent numeric presentation error is allowed
                        # to reach the next full Builder attempt. Scope,
                        # provenance, authority or unknown refs are not.
                        if (str(pending), (pending.details or {}).get('reason')) != (
                                'UNREFERENCED_NUMBER_LINK_OR_TOKEN', 'unreferenced_number'):
                            raise exc from None
                    current = deepcopy(current)
                    current['sections'][index]['refs'] = keys
                    repairs.append({'field': field, 'code': code, 'reason': reason,
                                    'mode': 'scoped_scenario_declarations', 'preserved_body': True,
                                    'input_bindings': len(keys) - len(_unique(section['refs']))})
                    # Do not mark the whole field repaired: a different
                    # signature may be exposed on the next Builder attempt.
                    continue
                if not title_repairable:
                    raise
            if declaration_error:
                index = int(refs_match.group(1))
                section = current['sections'][index]
                keys = _repair_section_declarations(resolved, section, index)
                if keys is None:
                    raise
                current = deepcopy(current)
                current['sections'][index]['refs'] = keys
                repairs.append({'field': field, 'code': code, 'reason': reason,
                                'mode': 'canonical_section_declarations', 'preserved_body': True})
                repaired_fields.add(field)
                continue
            if title_repairable:
                # A heading is optional presentation. Its unchanged body
                # must validate or be independently proven repairable.
                index = int(title_match.group(1))
                section = current['sections'][index]
                if _unsafe_field(section['title']):
                    raise
                replacement = {**section, 'title': _neutral_heading(resolved, section)}
                mode, bindings = 'neutral_title', []
                body_state = _heading_replacement_state(resolved, replacement, index)
                # Prefer exact, scope-checked input binding to discarding a
                # verified period in the heading. Do not bind result numbers.
                if (code == 'UNREFERENCED_NUMBER_LINK_OR_TOKEN'
                        and reason == 'unreferenced_number'):
                    keys = _declared_refs(resolved, section)
                    if keys:
                        heading, refs = input_refs_in_literal(
                            resolved, section['title'], keys, title=True)
                        candidate = {**section, 'title': heading,
                                     'refs': _unique([*keys, *refs])}
                        if refs and len(candidate['refs']) <= 80:
                            # New heading declarations must not authorize a
                            # previously undeclared body token. Deferred body
                            # eligibility is always checked with the old scope.
                            if body_state and _safe_section(resolved, candidate, index):
                                replacement, mode, bindings = candidate, 'sentence_repair', refs
                                body_state = 'verified'
                # If deferred, the full builder must still check the original
                # body and the existing body repair must pass on its own.
                if body_state is None:
                    raise
                current = deepcopy(current)
                current['sections'][index] = deepcopy(replacement)
                repairs.append({'field': field, 'code': code, 'reason': reason,
                                'mode': mode, 'preserved_body': True,
                                'preserved_refs': True, 'input_bindings': len(bindings),
                                'body_validation': body_state})
                repaired_fields.add(field)
                continue
            if field == 'summary':
                value = current.get('summary')
                if _unsafe_field(value):
                    raise
                safe_sections = _verified_sections(resolved, current)
                # Summary metadata mismatch is not a reason to regenerate
                # the validated prose. Keep original :v syntax and sentences.
                if code in ('INVALID_SUMMARY_REFERENCES', 'UNDECLARED_TEXT_REFERENCE'):
                    declarations = _repair_summary_declarations(resolved, current, safe_sections)
                    if declarations is not None:
                        current = deepcopy(current)
                        current['summary_refs'] = declarations
                        repairs.append({'field': field, 'code': code, 'reason': reason,
                                        'mode': 'canonical_summary_declarations', 'preserved_summary': True})
                        repaired_fields.add(field)
                        continue
                if empty_search:
                    # Only an independently verified empty-search summary is rebuilt.
                    if len(safe_sections) != len(current['sections']):
                        raise
                    repaired, refs = empty_search_summary(resolved, input_catalog(resolved))
                    _validate_piece(resolved, repaired, refs, field, summary=True)
                    current = deepcopy(current)
                    current['summary'], current['summary_refs'] = repaired, refs
                    repairs.append({'field': field, 'code': code, 'reason': reason,
                                    'mode': 'verified_empty_search_summary',
                                    'preserved_sections': len(current['sections']),
                                    'input_bindings': len(refs)})
                    repaired_fields.add(field)
                    continue
                allowed = _summary_allowed(resolved, current, safe_sections=safe_sections)
                repaired, refs, stats = _repair_sentences(resolved, value, allowed, field, summary=True)
                mode = 'sentence_repair'
                # A generic surviving phrase cannot replace a lost numerical
                # conclusion. Supplement only from safe verified body scope.
                if not repaired or (stats['discarded_fragments'] and not any(key in resolved.items for key in refs)):
                    fallback, fallback_refs = _summary_from_verified_sections(
                        resolved, current, comparison, safe_sections=safe_sections)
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
                if part == 'body' and (code, reason) == ('UNREFERENCED_NUMBER_LINK_OR_TOKEN', 'unreferenced_number'):
                    fact_repair = _repair_fact_body(resolved, section, index)
                    if fact_repair is not None:
                        body, refs, stats = fact_repair
                        current = deepcopy(current)
                        current['sections'][index]['body'] = body
                        current['sections'][index]['refs'] = refs
                        repairs.append({'field': field, 'code': code, 'reason': reason,
                                        'mode': 'verified_fact_sentence_repair', **stats})
                        repaired_fields.add(field)
                        continue
                output_keys = [key for key in keys if key in resolved.items]
                safe_body = part == 'title' and _safe_section(resolved, {**section, 'title': '확인된 결과'}, index)
                if not keys and (section['refs'] or part == 'title') and not safe_body:
                    raise
                sibling_ok = any(i != index and _safe_section(resolved, s, i) for i, s in enumerate(sections))
                summary_ok = any(key in resolved.items for key in current.get('summary_refs', []))
                repaired, refs, stats = _repair_sentences(resolved, value, keys, field, title=part == 'title')
                if not keys and not safe_body and not _only_bound_limitation(stats):
                    raise
                mode = 'sentence_repair'
                if (not output_keys and not safe_body and (not repaired or not (
                        stats['input_bindings'] or stats['condition_reconstructions']))):
                    raise
                # Retain the legacy hard failure for an isolated invented raw
                # body amount with no referenced result or bound input span.
                if (not repaired or (stats['discarded_fragments'] and not stats['input_bindings']
                        and not _visible_output(resolved, repaired, refs) and not stats['replaced_fragments'])):
                    if not sibling_ok and not summary_ok and not safe_body and code not in (
                            'METRIC_LABEL_CONFLICT', 'GOAL_SCOPE_MISMATCH', 'COMPARISON_PROSE_MISMATCH',
                            RESULT_OWNER_MISMATCH):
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


def compose_with_recovery(resolved, draft, comparison):
    """One bounded, verified fallback after the existing repair loop fails.

    Count every Builder error even if no repair was recorded. Do not turn a
    blocked state, an unknown reference or an authority error into an answer.
    The new fallback is deliberately limited to the exact requested F-only
    lookup contract; other paths retain their existing failure behavior.
    """
    outcome = {'builder_errors': [], 'delivered': False, 'fallback_used': False}
    resolved.recovery_outcome = outcome
    try:
        try:
            result = _compose_with_recovery(resolved, draft, comparison)
        except AdviceContractError as exc:
            detail = exc.details or {}
            code, reason = str(exc), detail.get('reason', '')
            fallback_allowed = ((code, reason) == ('UNREFERENCED_NUMBER_LINK_OR_TOKEN', 'unreferenced_number')
                                or (code == 'INVALID_DRAFT_TEXT' and reason in ('empty_or_too_long', 'expanded_text_too_long')))
            candidate = fact_fallback_draft(resolved, draft) if fallback_allowed else None
            if candidate is None:
                raise
            fields = [draft['summary'], *draft['warnings'],
                      *(s[p] for s in draft['sections'] for p in ('title', 'body'))]
            if any(_unsafe_field(value) for value in fields):
                raise
            # Original authority must still hold; a fallback is not a way to
            # hide an explicit unauthorized rank or a profile write claim.
            from ..individual_advice.candidate_authority import validate_authority_claims
            validate_authority_claims(resolved, draft)
            # Try once. The fallback has no untrusted prose and the full
            # builder retains all semantic rules, warnings and evidence.
            try:
                advice = _timed_build(resolved, candidate, comparison)
            except AdviceContractError as fallback_error:
                details = fallback_error.details or {}
                outcome['builder_errors'].append({'field': details.get('field', ''),
                                                  'code': str(fallback_error), 'reason': details.get('reason', '')})
                outcome['fallback_failed'] = True
                raise exc from None
            repairs = resolved.draft_recovery_attempts
            repairs.append({'field': 'draft', 'code': code, 'reason': reason, 'mode': 'verified_fact_fallback'})
            outcome['fallback_used'] = True
            result = advice, candidate, repairs
        outcome['delivered'] = bool(result[0])
        return result
    finally:
        outcome['attempted'] = bool(outcome['builder_errors'])
        outcome['error_count'] = len(outcome['builder_errors'])
