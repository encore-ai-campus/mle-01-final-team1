"""Deterministic presentation of approved references; no numerical inference."""
from __future__ import annotations

import re

from .metric_display import attached_metric_labels, metric_label, render_metric
from .source_text import LABELS, safe_source_text
from .goal_targets import goal_label, goal_qualified_label, goal_named_in_prefix
from .reference_forms import TOKEN, compact_requested, input_expression, difference_expression
from .reference_semantics import normalize_input_surface, shared_candidate_term
from .presentation_refinements import (deduplicate_candidate_prefix, render_directional_sentences,
                                       compact_adjacent_candidate_tokens, inline_request_expression,
                                       request_prefix_with_origin)

_FACT_LABELS = {
    **LABELS,
    'eligible_member': '가입 대상', 'special_condition': '우대 및 특별 조건',
    'additional_note': '추가 유의사항', 'join_method': '가입 방법',
    'annual_rate_pct': '연 금리', 'term_months': '기간',
    'application_status': '신청 상태', 'policy_name': '정책명', 'product_name': '상품명',
    'application_period': '신청 기간', 'application_method': '신청 방법',
    'policy_description': '정책 설명', 'support_amount_krw': '지원액',
    'base_rate': '기본금리', 'max_rate': '최고금리', 'min_rate': '최저금리',
    'average_rate': '평균금리',
}


def fact_label(item):
    return _FACT_LABELS.get(item['payload'].get('field'), '조회 항목')


def includes_institution(name, institution):
    short = institution.removeprefix('주식회사 ').strip()
    return bool(short) and (name == short or name.startswith(short + ' '))


def fact_target(item):
    c = item.get('context', {})
    name, institution = c.get('target_name'), c.get('institution_name')
    if not safe_source_text(name) or len(name) > 200 or any(ch in name for ch in '\n\r\t'):
        return ''
    if (safe_source_text(institution) and len(institution) <= 100
            and not any(ch in institution for ch in '\n\r\t') and institution not in name):
        if includes_institution(name, institution):
            return name
        return institution + ' ' + name
    return name


def qualify_fact(item, value):
    target = fact_target(item)
    if not target:
        return value
    if value == item.get('context',{}).get('target_name'):
        return target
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


def _explicit_candidate_owners(resolved, text):
    """Find actual native C mentions, not guessed subject or shared amounts."""
    owners = {key for key in TOKEN.findall(text)
              if key in resolved.items and resolved.items[key]['kind'] == 'C'}
    for key, candidate in resolved.items.items():
        if candidate['kind'] != 'C':
            continue
        name = candidate['context'].get('name')
        if not name:
            continue
        # Whole name or a name with an immediately attached Korean particle.
        if re.search(r'(?<!\w)' + re.escape(name)
                     + r'(?=$|[^\w]|(?:은|는|이|가|을|를|의|과|와|도|만)(?=$|[^\w]))', text):
            owners.add(key)
    return owners


def candidate_metric_expression(resolved, item, prefix, replacement, *, owner_title=''):
    """Multi-candidate values need an unambiguous owner in their own clause."""
    owner = item.get('internal', {}).get('candidate_key')
    candidate = resolved.items.get(owner)
    if not candidate or candidate['kind'] != 'C' or not item['payload'].get('candidate_id'):
        return replacement
    if sum(row['kind'] == 'C' for row in resolved.items.values()) < 2:
        return replacement
    if shared_candidate_term(resolved, item, prefix):
        return replacement
    name = candidate['context']['name']
    local = _explicit_candidate_owners(resolved, prefix)
    owned = local == {owner} or (not local and _explicit_candidate_owners(resolved, owner_title) == {owner})
    native_prefix = name + '의 '
    if owned:
        return replacement[len(native_prefix):] if replacement.startswith(native_prefix) else replacement
    if replacement.startswith(native_prefix) or replacement.startswith(name + ' — '):
        return replacement
    return native_prefix + replacement


def attached_source_expression(resolved, item, prefix, replacement, *, clause=''):
    """Keep the native target and field once, only at an exact adjacent role."""
    if item['kind'] == 'F' and 'rate_option' not in item['internal']:
        target, label = fact_target(item), fact_label(item)
    elif item['kind'] == 'T':
        target, label = item['payload'].get('candidate_name'), item['payload'].get('label')
    else:
        return prefix, replacement
    if not target or not label or not replacement.startswith(target + ' — ' + label + ': '):
        return prefix, replacement
    target_pattern = r'(?<!\w)' + re.escape(target)
    label_pattern = re.escape(label) + r'\s*(?:은|는|이|가|[:：=])?\s*$'
    if item['kind'] == 'T':
        owner = item['internal'].get('candidate_key')
        native = resolved.items.get(owner, {})
        if native.get('kind') == 'C' and native['context'].get('name') == target:
            owner_pattern = r'\[\[' + re.escape(owner) + r'(?::v)?\]\]'
            if re.search(owner_pattern + r'\s*(?:의\s*)?' + label_pattern, clause):
                return prefix, replacement[len(target + ' — ' + label + ': '):]
            if re.search(owner_pattern + r'\s*(?:의\s*)?$', clause):
                return prefix, replacement[len(target + ' — '):]
    if re.search(target_pattern + r'\s*(?:의\s*)?' + label_pattern, prefix):
        return prefix, replacement[len(target + ' — ' + label + ': '):]
    from .delivery_policy import exact_role_tail
    if exact_role_tail(prefix, (target,)):
        return prefix, replacement[len(target + ' — '):]
    # A bare field label at the start of a clause has no other subject.
    # Insert the exact owner before that label, rather than deleting provenance.
    bare = re.fullmatch(r'(?P<indent>\s*(?:[-•]\s*)?)' + label_pattern, prefix)
    if bare:
        return (bare['indent'] + target + '의 ' + prefix[len(bare['indent']):],
                replacement[len(target + ' — ' + label + ': '):])
    return prefix, replacement


def repeated_unit_end(value, end, item, replacement, format_number):
    """Consume only the exact unit already rendered from the native payload."""
    p = item.get('payload', {})
    if item['kind'] not in ('M', 'D') or not p.get('unit'):
        return end
    number = format_number(p['value'], p['unit'])
    if number not in replacement:
        return end
    zero = format_number(0, p['unit'])
    unit = zero[1:] if zero.startswith('0') else ''
    if not unit:
        return end
    # A longer unit (e.g. 원/월), a different unit, or an unrelated word
    # (원금, 원리금) must not be consumed. Keep immediately following grammar.
    match = re.match(r'[ \t]*' + re.escape(unit)
                     + r'(?=$|[\s.,!?;:·()\]"\'。！？]|(?:은|는|이|가|을|를|과|와|으로|로|의|도|만|입니다|이에요|예요|이며|이고)(?=$|[^\w]))',
                     value[end:])
    return end + match.end() if match else end


def _reference_boundary(prefix, item, replacement, value, end):
    """Only consume grammar adjacent to an already rendered, matching label."""
    if item['kind'] == 'I':
        context = item['context']
        if context.get('source') != 'calculation_input':
            return prefix, end
        label = context.get('label')
        if label == '계산 기간' and replacement.startswith(label + ' '):
            tail = re.match(r'[ \t]+기간(?=으로(?:\s|[,.]|$))', value[end:])
            if tail:
                end += tail.end()
        if label == '월 납입액' and replacement.startswith(label + ' '):
            prefix = re.sub(r'(?<!\w)월[ \t]*$', '', prefix)
            # A standalone noun, never a verb or the start of "납입 방식".
            tail = re.match(r'[ \t]+납입(?=[,.;]|$)', value[end:])
            if tail:
                end += tail.end()
        return prefix, end

    payload = item['payload']
    label = metric_label(item)
    # Only remove a standalone prefix repeated by the approved metric itself.
    if replacement.startswith(label + ' '):
        for marker in ('월', '자료상'):
            if label.startswith(marker + ' '):
                prefix = re.sub(r'(?<!\w)' + marker + r'[ \t]*$', '', prefix)
                break
    if payload['name'] == 'emergency_reserve_krw' and replacement.startswith(label + ' '):
        prefix = re.sub(r'(?<!\w)' + re.escape(label) + r'(?:으로|로)[ \t]*$', '', prefix)
    if (payload.get('candidate_id') and payload['name'] in ('monthly_limit_krw', 'term_months')
            and (replacement.startswith(label + ' ') or '의 ' + label + ' ' in replacement)):
        # Preserve the native source label, amount, unit and qualifiers.
        role = label.removeprefix('자료상 ')
        if payload['name'] == 'term_months':
            role = '기간'
        tail = re.match(r'[ \t]+' + re.escape(role)
                        + r'(?=(?:은|는|이|가|을|를|의)(?:\s|[.,!?]|$))', value[end:])
        if tail:
            end += tail.end()
    return prefix, end


def render_reference_text(value, token_pattern, resolved, lookup, render, format_number, *, title=False, owner_title=''):
    """Render validated tokens and immediately attached grammar in one pass.

    Matching explicit labels are kept once with their particle. The caller
    already checked the label identity, raw-number contract and declarations.
    No new text is accepted as a result value.
    """
    value = compact_adjacent_candidate_tokens(value)
    def regular(piece):
        return _render_reference_text(piece, token_pattern, resolved, lookup, render, format_number,
                                      title=title, owner_title=owner_title)
    return regular(value) if title else render_directional_sentences(value, resolved, lookup, format_number, regular)


_ORIGIN = '질문에서 제시한 '
_ORIGIN_SAID = re.compile(r'질문에서 제시한|요청하신|말씀하신')


def _origin_once(rendered, replacement):
    """One source marker per clause: "질문에서 제시한 매달 20만원씩 12개월"."""
    clause = re.split(r'[.!?。！？\n;](?!\d)', rendered)[-1]
    if replacement.startswith(_ORIGIN) and _ORIGIN_SAID.search(clause):
        return replacement[len(_ORIGIN):]
    return replacement


def _render_reference_text(value, token_pattern, resolved, lookup, render, format_number, *, title=False, owner_title=''):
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
                    if (item['payload'].get('name') == 'monthly_allocation_krw'
                            and re.search(r'(?<!\w)월\s*$', local_prefix)):
                        # The exact goal and cadence are already present.
                        # Retain basis, feasibility and all native qualifiers.
                        replacement = render_metric(item, format_number, include_label=False)
                        if item['payload'].get('unit') == 'KRW/month':
                            prefix = re.sub(r'(?<!\w)월\s*$', '', prefix)
            if item['kind'] == 'C':
                prefix = deduplicate_candidate_prefix(prefix, item, replacement)
            if item['kind'] == 'I':
                from .input_conditions import collective_input_scope
                from .delivery_policy import common_input_members
                clause = re.split(r'[.!?。！？\n;]', value[:match.start()])[-1]
                collective = collective_input_scope(resolved, clause, value[match.end():])
                replacement = input_expression(item, clause, value[match.end():], compact=compact_requested(match),
                                               scenarios=resolved.scenarios, collective=collective,
                                               common_members=common_input_members(resolved, key) if collective else ())
                inline = inline_request_expression(resolved, item, clause, value[match.end():])
                if inline is not None:
                    phrase, mark_origin = inline
                    if mark_origin:
                        marked = request_prefix_with_origin(prefix, clause)
                        if marked is not None:
                            prefix, replacement = marked, phrase
                    else:
                        replacement = phrase
                prefix, replacement = normalize_input_surface(item, prefix, replacement, value[match.end():])
                replacement = _origin_once(''.join(chunks) + prefix, replacement)
            elif item['kind'] == 'D':
                clause = re.split(r'[.!?。！？\n]', value[:match.start()])[-1]
                replacement = difference_expression(item, clause, format_number, replacement, compact=compact_requested(match))
            if item['kind'] in ('F', 'T'):
                clause = re.split(r'[.!?。！？\n;]', value[:match.start()])[-1]
                prefix, replacement = attached_source_expression(resolved, item, prefix, replacement,
                                                                 clause=clause)
        if item['kind'] == 'M' and not title:
            local_prefix = re.split(r'[.!?。！？\n;]', value[:match.start()])[-1]
            replacement = candidate_metric_expression(resolved, item, local_prefix, replacement,
                                                      owner_title=owner_title)
        end = match.end() if title else repeated_unit_end(value, match.end(), item, replacement, format_number)
        if not title and item['kind'] == 'I':
            from .reference_semantics import input_role_suffix_end
            end += input_role_suffix_end(item, value[end:], replacement)
        if not title and item['kind'] in ('I', 'M'):
            prefix, end = _reference_boundary(prefix, item, replacement, value, end)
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


_RANK_RATE_NAMES = {'base_rate': '기본금리', 'max_rate': '우대조건을 모두 채웠을 때의 최고금리',
                    'min_rate': '최저금리', 'average_rate': '평균금리'}


def candidate_rank_basis(resolved):
    """The single rate order every product candidate was ranked by, or None."""
    products = [i['context'] for i in resolved.items.values()
                if i['kind'] == 'C' and i['context'].get('agent') == 'product']
    bases = {tuple(sorted((c.get('rank_basis') or {}).items())) for c in products}
    if len(bases) != 1 or not products[0].get('rank_basis'):
        return None
    return dict(products[0]['rank_basis'])


def candidate_comparison_body(comparison, rank_basis=None):
    if not comparison.get('groups'):
        return '동일 유형의 비교 후보가 부족합니다. 확인된 개별 조건을 안내합니다.'
    agents = {g['agent'] for g in comparison['groups']}
    if agents == {'policy'}:
        return '정책별 지원 조건과 자격을 나란히 확인합니다.'
    if agents == {'product'}:
        name = _RANK_RATE_NAMES.get((rank_basis or {}).get('field'))
        order = {'desc': '높은', 'asc': '낮은'}.get((rank_basis or {}).get('direction'))
        if name and order:
            return f'상품별 조건을 나란히 확인합니다. 후보는 자료상 {name}가 {order} 순입니다.'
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
