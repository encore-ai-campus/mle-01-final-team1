"""Deterministic presentation of approved references; no numerical inference."""
from __future__ import annotations

import re

from .metric_display import attached_metric_labels, metric_label, render_metric
from .source_text import LABELS, safe_source_text
from .goal_targets import goal_label, goal_qualified_label, goal_named_in_prefix
from .reference_forms import compact_requested, input_expression, difference_expression
from .presentation_refinements import (deduplicate_candidate_prefix, render_directional_sentences,
                                       compact_adjacent_candidate_tokens, inline_request_expression,
                                       request_prefix_with_origin)

_FACT_LABELS = {
    **LABELS,
    'eligible_member': '가입 대상', 'special_condition': '우대 및 특별 조건',
    'additional_note': '추가 유의사항', 'join_method': '가입 방법',
    'annual_rate_pct': '연 금리', 'term_months': '기간',
    'application_period': '신청 기간', 'application_method': '신청 방법',
    'policy_description': '정책 설명', 'support_amount_krw': '지원액',
    'base_rate': '기본금리', 'max_rate': '최고금리', 'min_rate': '최저금리',
    'average_rate': '평균금리',
}


def fact_label(item):
    return _FACT_LABELS.get(item['payload'].get('field'), '조회 항목')


def fact_target(item):
    c = item.get('context', {})
    name, institution = c.get('target_name'), c.get('institution_name')
    if not safe_source_text(name) or len(name) > 200 or any(ch in name for ch in '\n\r\t'):
        return ''
    if (safe_source_text(institution) and len(institution) <= 100
            and not any(ch in institution for ch in '\n\r\t') and institution not in name):
        return institution + ' ' + name
    return name


def qualify_fact(item, value):
    target = fact_target(item)
    if not target:
        return value
    return target + ' — ' + fact_label(item) + ': ' + value


def candidate_caveats(context):
    """Domain-specific, independent statuses from the native candidate."""
    policy = context.get('agent') == 'policy'
    result = []
    if context.get('eligibility', {}).get('status') != 'eligible':
        result.append('지원 자격 추가 확인 필요' if policy else '가입·신청 자격 추가 확인 필요')
    if context.get('availability') != 'active':
        result.append('신청·모집 상태 확인 필요' if policy else '판매·모집 상태 확인 필요')
    return result


# Only standalone particles and a few unambiguous contracted endings. Never
# rewrite arbitrary syllables at the beginning of an unrelated Korean word.
_PARTICLE = re.compile(r'(?:은|는|이|가|을|를|과|와|으로|로)(?=$|[\s.,!?;:·()\]"\'。！？])')
_PARTICLE_PAIRS = {'은': ('은', '는'), '는': ('은', '는'), '이': ('이', '가'), '가': ('이', '가'),
                   '을': ('을', '를'), '를': ('을', '를'), '과': ('과', '와'), '와': ('과', '와'),
                   '으로': ('으로', '로'), '로': ('으로', '로')}


def particle_for(value, particle):
    if particle not in _PARTICLE_PAIRS:
        return particle
    # Trailing status notes are parentheticals, not the lexical referent.
    text = re.sub(r'\s*\([^()]*\)\s*$', '', value).rstrip(' .,:;!?')
    if not text:
        return particle
    last = text[-1]
    if '가' <= last <= '힣':
        jong = (ord(last) - ord('가')) % 28
    elif last.isascii() and last.isdigit():
        jong = 8 if last in '178' else 21 if last in '036' else 0
    elif last == '%' or text.endswith('%p'):
        jong = 0
    else:
        return particle
    pair = _PARTICLE_PAIRS[particle]
    return pair[0] if jong and not (pair[0] == '으로' and jong == 8) else pair[1]


def render_reference_text(value, token_pattern, resolved, lookup, render, format_number, *, title=False):
    """Render validated tokens and immediately attached grammar in one pass.

    Matching explicit labels are kept once with their particle. The caller
    already checked the label identity, raw-number contract and declarations.
    No new text is accepted as a result value.
    """
    value = compact_adjacent_candidate_tokens(value)
    def regular(piece):
        return _render_reference_text(piece, token_pattern, resolved, lookup, render, format_number, title=title)
    return regular(value) if title else render_directional_sentences(value, resolved, lookup, format_number, regular)


def _render_reference_text(value, token_pattern, resolved, lookup, render, format_number, *, title=False):
    attached = {} if title else {m.start('token'): m for m in attached_metric_labels(value, resolved.items)}
    chunks, cursor = [], 0
    distribution_item = None
    previous_token_end = 0
    for match in token_pattern.finditer(value):
        if match.start() < cursor:
            continue
        key = match.group(1)
        item = lookup(resolved, key)
        label_match = attached.get(match.start()) if item['kind'] == 'M' else None
        if label_match is not None and label_match.start() >= cursor:
            label = metric_label(item)
            joiner = label_match.group('joiner') or ''
            joiner = joiner.strip()
            if joiner in _PARTICLE_PAIRS:
                joiner = particle_for(label, joiner) + ' '
            elif joiner in (':', '：', '='):
                joiner = ': '
            else:
                joiner = ' '
            prefix = value[cursor:label_match.start()]
            local_prefix = re.split(r'[.!?。！？\n;,]', value[:label_match.start()])[-1]
            if goal_label(item) and not goal_named_in_prefix(item, local_prefix):
                label = goal_qualified_label(item, label)
            distribution = label_match.group('distribution') or ''
            replacement = label + joiner + distribution + render_metric(item, format_number, include_label=False)
            distribution_item = item if distribution and item['payload'].get('candidate_id') else None
        else:
            prefix = value[cursor:match.start()]
            replacement = render(match)
            if (distribution_item and item['kind'] == 'M' and item['payload'].get('candidate_id')
                    and re.fullmatch(r'\s*(?:와|과|,|및|그리고)\s*', value[previous_token_end:match.start()])
                    and metric_label(distribution_item) == metric_label(item)
                    and distribution_item['internal'].get('source_agent') == item['internal'].get('source_agent')
                    and all(distribution_item['payload'].get(k) == item['payload'].get(k)
                            for k in ('name', 'unit', 'scenario_id', 'amount_basis', 'rate_basis', 'value_kind'))):
                # Explicit distributive list: only the repeated label is
                # removed; each amount and its qualifiers remain intact.
                replacement = render_metric(item, format_number, include_label=False)
            else:
                distribution_item = None
            if item['kind'] == 'M' and goal_label(item):
                local_prefix = re.split(r'[.!?。！？\n;,]', value[:match.start()])[-1]
                target = goal_label(item) + ' '
                if replacement.startswith(target) and goal_named_in_prefix(item, local_prefix):
                    replacement = replacement[len(target):]
            if item['kind'] == 'C':
                prefix = deduplicate_candidate_prefix(prefix, item, replacement)
            if item['kind'] == 'I':
                from .input_conditions import collective_input_scope
                clause = re.split(r'[.!?。！？\n]', value[:match.start()])[-1]
                replacement = input_expression(item, clause, value[match.end():], compact=compact_requested(match),
                                               scenarios=resolved.scenarios,
                                               collective=collective_input_scope(resolved, clause, value[match.end():]))
                inline = inline_request_expression(resolved, item, clause, value[match.end():])
                if inline is not None:
                    phrase, mark_origin = inline
                    if mark_origin:
                        marked = request_prefix_with_origin(prefix, clause)
                        if marked is not None:
                            prefix, replacement = marked, phrase
                    else:
                        replacement = phrase
            elif item['kind'] == 'D':
                clause = re.split(r'[.!?。！？\n]', value[:match.start()])[-1]
                replacement = difference_expression(item, clause, format_number, replacement, compact=compact_requested(match))
            if item['kind'] == 'F' and 'rate_option' not in item['internal']:
                target = fact_target(item)
                label = fact_label(item)
                raw_prefix = re.split(r'[.!?。！？\n]', value[:match.start()])[-1].strip()
                name = item['context'].get('target_name')
                # Suppress only an explicitly repeated target/field in the same
                # clause. Keep a source identity for standalone recovery tokens.
                if target and isinstance(name, str) and name in raw_prefix and replacement.startswith(target + ' — '):
                    replacement = replacement[len(target + ' — '):]
                    if label in raw_prefix and replacement.startswith(label + ': '):
                        replacement = replacement[len(label + ': '):]
        end = match.end()
        particle = _PARTICLE.match(value, end)
        if particle:
            # A rendered parenthetical can follow a noun; agreement follows
            # the noun itself. Preserve all unrelated sentence text.
            replacement += particle_for(replacement, particle.group())
            end = particle.end()
        chunks.extend((prefix, replacement))
        cursor = end
        previous_token_end = match.end()
    chunks.append(value[cursor:])
    return ''.join(chunks)


_PURE_RESULT_LINE = re.compile(r'^\s*[-•]?\s*\[\[([MFD][0-9]{4})(?::v)?\]\]\s*[.]?\s*$')


def prune_duplicate_reference_lines(body, keys, seen):
    """Remove only bare duplicate result bullets; never delete explanations."""
    if not isinstance(body, str) or '\n' not in body:
        return body
    output, found = [], set(seen)
    for line in body.splitlines():
        match = _PURE_RESULT_LINE.fullmatch(line)
        if match and match.group(1) in keys:
            if match.group(1) in found:
                continue
            found.add(match.group(1))
        output.append(line)
    result = '\n'.join(output)
    return result if result.strip() else body


def candidate_comparison_warnings(groups):
    """Generate domain-specific comparison caveats from actual displayed rows."""
    warnings = []
    if any(group['agent'] == 'product' and any(row['name'] in ('base_rate', 'max_rate', 'min_rate', 'average_rate')
                                               for row in group['rows']) for group in groups):
        warnings.append('상품의 자료상 금리는 실제 개인별 적용금리와 다를 수 있습니다.')
    if any(group['agent'] == 'policy' for group in groups):
        warnings.append('정책별 지급 조건을 구분하며 서로 다른 혜택을 합산하지 않습니다.')
    return warnings


def candidate_comparison_body(comparison):
    if not comparison.get('groups'):
        return '동일 유형의 비교 후보가 부족합니다. 확인된 개별 조건을 안내합니다.'
    agents = {g['agent'] for g in comparison['groups']}
    if agents == {'policy'}:
        return '정책별 지원 조건과 자격을 나란히 확인합니다.'
    if agents == {'product'}:
        return '상품별 조건을 나란히 확인합니다. 확인되지 않은 순위는 부여하지 않습니다.'
    return '상품과 정책의 조건은 서로 다른 기준으로 확인합니다.'


def _compact_warning(value):
    # Exact normalized duplication only, not similarity or inferred semantics.
    return re.sub(r'\s+', '', value).strip(' -•.。;:!?')


def _model_warning_relevant(resolved, value):
    agents = {row.get('agent') for row in resolved.outcomes}
    tools = {i.get('internal', {}).get('tool') for i in resolved.items.values()}
    question = resolved.question or ''
    if 'product' not in agents and not re.search(r'상품|예금|적금|대출|금리', question):
        if re.search(r'공시\s*최고금리|최고금리|우대금리', value):
            return False
    if ('policy' not in agents and 'calculate_policy_benefit' not in tools
            and not re.search(r'정책|지원금|지원\s*혜택|수혜', question)):
        if re.search(r'정책\s*혜택|중복\s*수혜|정책별\s*지급', value):
            return False
    return True


def final_warnings(resolved, server, model, sections, summary):
    """Preserve upstream warnings, deduplicate exact content and scoped status.

    Only model-origin canned cross-domain caveats are dropped by relevance.
    Verified upstream limitations are not removed on semantic similarity.
    """
    prose = '\n'.join([summary, *(s['body'] for s in sections)])
    sentence_keys = {_compact_warning(x) for x in re.split(r'(?<=[.!?。！？])\s+|\n+', prose) if x.strip()}
    compact_prose = _compact_warning(prose)
    result, seen = [], set()
    for is_model, warnings in ((False, server), (True, model)):
        for warning in warnings:
            if not isinstance(warning, str):
                continue
            key = _compact_warning(warning)
            if not key or key in seen or key in sentence_keys:
                continue
            # Only omit the precise server-generated candidate-status line if
            # the same candidate's same status is already in its own caveat.
            for item in resolved.items.values():
                if item['kind'] != 'C':
                    continue
                c = item['context']
                caveats = candidate_caveats(c)
                displayed = _compact_warning(c['name'] + ' (' + ' · '.join(caveats) + ')')
                for caveat in caveats:
                    expected = c['name'] + ': ' + caveat
                    if key == _compact_warning(expected) and displayed in compact_prose:
                        break
                else:
                    continue
                break
            else:
                if not is_model or _model_warning_relevant(resolved, warning):
                    result.append(warning)
                    seen.add(key)
    return result


def evidence_body(resolved, keys):
    """Name the real structured data instead of a content-free boilerplate."""
    names = {'M': '계산 및 수치 내역', 'F': '조회 사실', 'T': '조건 원문',
             'S': '시계열', 'G': '목표별 계산 결과', 'A': '자산 구성', 'R': '실행 계획'}
    labels = list(dict.fromkeys(names[resolved.items[key]['kind']] for key in keys
                                if resolved.items[key]['kind'] in names))
    return '첨부 근거: ' + ', '.join(labels) if labels else '첨부 근거: 확인된 후보'
