"""Bounded repairs of presentation metadata and exact requested public facts.

No new reference authority: use the approved native inventory and requested
fact blocks. Never infer a reference from a numeric match or a scenario name
alone. The caller always rebuilds the draft through the ordinary validator.
"""
from __future__ import annotations

from collections import defaultdict
import re

from .reference_forms import TOKEN
from .source_text import safe_source_text


_FACT_LOOKUPS = frozenset(('product_facts_lookup', 'policy_facts_lookup', 'info_compare'))
# Same sentence boundary as draft_recovery. Decimal points are not split.
_SENTENCES = re.compile(r'(?<=[.!?。！？])(?=\s|$)|\n+')


def _unique(values):
    return list(dict.fromkeys(values))


def _catalog(resolved):
    return getattr(resolved, 'input_conditions', {})


def _scenario_ids(item):
    if item is None:
        return set()
    p, c = item['payload'], item['context']
    if item['kind'] == 'I':
        if c.get('source') == 'calculation_input':
            sid = c.get('scenario_id')
            return {sid} if sid else set()
        return set()
    if item['kind'] == 'D':
        return {s for s in (p.get('from_scenario_id'), p.get('to_scenario_id')) if s}
    sid = p.get('scenario_id', c.get('scenario_id'))
    return {sid} if sid else set()


def _scenario_label(resolved, key):
    item = _catalog(resolved).get(key, {})
    c = item.get('context', {})
    if (item.get('kind') != 'I' or c.get('source') != 'scenario'
            or c.get('role') != 'scenario_label'):
        return None
    sid = c.get('scenario_id')
    rows = [s for s in resolved.scenarios if s.get('id') == sid and s.get('label') == c.get('literal')]
    if len(rows) != 1 or not sid:
        return None
    return sid


def _neutral_difference_sentence(sentence, labels, outputs):
    """D refs own the sign and direction. Do not authorize a new directional claim."""
    if len(labels) != 2 or len(outputs) != 1:
        return False
    # The existing D renderer states both endpoints. A closed neutral frame
    # can name them, but 'A is better than B' is not a declaration repair.
    plain = TOKEN.sub(lambda m: '전략' if m.group(1).startswith('I') else '차이값', sentence)
    return bool(re.fullmatch(
        r'\s*(?:[-•]\s*)?전략\s*(?:와|과|및|,|·)\s*전략(?:의|은|는)?\s*'
        r'(?:결과의\s*)?(?:차이|차액)(?:은|는|이|가|:)?\s*차이값\s*(?:입니다)?[.。]?\s*', plain))


def recover_scenario_declarations(resolved, section, *, part):
    """Repair only omitted I scenario labels with independent declared evidence.

    For a local result sentence, require the exact branch. A label-only
    heading may inherit a single section branch. For a comparison sentence,
    existing verified D refs may establish both endpoints only when both
    labels are already explicitly mentioned. The normal comparison and input
    validators still run after this metadata repair.
    """
    if (resolved.general or not resolved.accepted or len(resolved.scenarios) < 2
            or part not in ('title', 'body') or not isinstance(section, dict)
            or set(section) != {'title', 'body', 'refs'}):
        return None
    raw = section['refs']
    value = section[part]
    if (not isinstance(raw, list) or len(raw) > 80 or not isinstance(value, str)
            or not all(isinstance(k, str) and (k in resolved.items or k in _catalog(resolved)) for k in raw)):
        return None
    declared = _unique(raw)
    visible = TOKEN.findall(value)
    missing = [k for k in _unique(visible) if k not in declared]
    if not missing or len(declared) + len(missing) > 80:
        return None
    if any(_scenario_label(resolved, k) is None for k in missing):
        return None
    # Result refs, not the proposed labels or user quotations, establish scope.
    output = [resolved.items[k] for k in declared if k in resolved.items]
    scopes = set().union(*(_scenario_ids(i) for i in output)) if output else set()
    if not scopes or any(_scenario_label(resolved, k) not in scopes for k in missing):
        return None
    sentences = _SENTENCES.split(value)
    for sentence_index, sentence in enumerate(sentences):
        tokens = list(TOKEN.finditer(sentence))
        labels = [(t, _scenario_label(resolved, t.group(1))) for t in tokens]
        labels = [(t, sid) for t, sid in labels if sid is not None]
        if not any(t.group(1) in missing for t, _ in labels):
            continue
        # If a D is present, a pure comparison can mention both endpoints.
        # Never use a D to authorize a branch-local metric attribution.
        local_output = [resolved.items[t.group(1)] for t in tokens if t.group(1) in resolved.items]
        local_scope = set().union(*(_scenario_ids(i) for i in local_output)) if local_output else set()
        if (local_output and all(i['kind'] == 'D' for i in local_output)
                and {sid for _, sid in labels} == local_scope and local_scope <= scopes
                and all(t.group(1) in declared or t.group(1) in missing for t in tokens)
                and _neutral_difference_sentence(sentence, labels, local_output)):
            continue
        for index, (match, sid) in enumerate(labels):
            if match.group(1) not in missing:
                continue
            end = labels[index + 1][0].start() if index + 1 < len(labels) else len(sentence)
            # For one label the preceding prose can also name a result.
            start = 0 if len(labels) == 1 else match.start()
            local_keys = TOKEN.findall(sentence[start:end])
            local = [resolved.items[k] for k in local_keys if k in resolved.items]
            local += [_catalog(resolved)[k] for k in local_keys if k in _catalog(resolved)
                      and _scenario_label(resolved, k) is None]
            local_ids = set().union(*(_scenario_ids(i) for i in local)) if local else set()
            if any(i['kind'] == 'D' for i in local):
                return None
            if not local_ids and len(labels) == 1 and re.fullmatch(
                    r'\s*(?:[-•]\s*)?\[\[I[0-9]{4}(?::v)?\]\](?:\s*(?:전략|시나리오|결과))?\s*[:：]?\s*', sentence):
                following = []
                for next_sentence in sentences[sentence_index + 1:]:
                    next_keys = TOKEN.findall(next_sentence)
                    if any(_scenario_label(resolved, k) is not None for k in next_keys):
                        break
                    following.extend(resolved.items[k] for k in next_keys if k in resolved.items)
                if following and not any(i['kind'] == 'D' for i in following):
                    local_ids = set().union(*(_scenario_ids(i) for i in following))
            if local_ids != {sid} and not (not local_ids and scopes == {sid} and len(labels) == 1):
                return None
    # Do not authorize an unrelated error in the sibling title/body by adding
    # a shared refs entry. It must independently use the same proved branch.
    other = section['body' if part == 'title' else 'title']
    if not isinstance(other, str) or any(k in missing for k in TOKEN.findall(other)):
        return None
    return _unique([*declared, *missing])


def verified_fact_keys(resolved):
    """Only scalar, requested F rows activated by the native exact lookup plan."""
    if (resolved.general or not resolved.accepted or resolved.scenarios
            or resolved.info_template not in _FACT_LOOKUPS):
        return ()
    contract = getattr(resolved, 'semantic_contract', None)
    authorized = {k for block in getattr(contract, 'blocks', ()) if block.tool == 'exact_lookup'
                  for clause in block.clauses for k in clause.result_refs}
    result = []
    for key, item in resolved.items.items():
        if key not in authorized or item['kind'] != 'F':
            continue
        p, c, internal = item['payload'], item['context'], item['internal']
        value, target = internal.get('value'), c.get('target_name')
        if (p.get('status') != 'verified' or not p.get('source_kind') or 'rate_option' in internal
                or not p.get('field') or not p.get('evidence_ref') or not p.get('entity_ref')
                or not safe_source_text(target) or len(target) > 200 or any(ch in target for ch in '\n\r\t')
                or not (type(value) in (int, float, bool)
                        or (safe_source_text(value) and len(value) <= 1200))):
            continue
        source = resolved.accepted.get(p.get('source_task_id'), {})
        if (source.get('run_id') != p.get('source_run_id')
                or source.get('scenario_id') != p.get('scenario_id')
                or p['evidence_ref'] not in source.get('evidence_refs', [])):
            continue
        # Verify the full native fact identity, not a string or numeric match.
        fields = ('fact_id', 'field', 'status', 'source_kind', 'entity_ref', 'evidence_ref', 'as_of', 'unit')
        native = [f for f in (source.get('data') or {}).get('facts', []) if isinstance(f, dict)
                  and all(f.get(name) == p.get(name) for name in fields)
                  and f.get('target_name') == target and type(f.get('value')) is type(value)
                  and f.get('value') == value]
        if len(native) == 1:
            result.append(key)
    return tuple(result)


def bind_exact_fact_sentence(resolved, sentence, declared):
    """Replace a complete, exact source assertion, not an isolated age/value.

    The grammar accepts a target followed by its native field label or exact
    source value. Paraphrases with different conditions are not guessed; a
    verified-facts fallback can instead discard the damaged field.
    """
    if not isinstance(sentence, str) or TOKEN.search(sentence):
        return sentence, []
    from .text_display import fact_label
    available = set(verified_fact_keys(resolved)) & set(declared)
    choices = []
    for key in available:
        item = resolved.items[key]
        value, target = item['internal']['value'], item['context']['target_name']
        if not isinstance(value, str):
            continue
        label = fact_label(item)
        target_pattern = re.escape(target) + r'\s*(?:은|는|의|:|：)\s*'
        field_pattern = r'(?:' + re.escape(label) + r'\s*(?:은|는|이|가|:|：)\s*)?'
        grammar = r'\s*(?:[-•]\s*)?' + target_pattern + field_pattern + re.escape(value) + r'\s*(?:입니다)?[.。]?\s*'
        if re.fullmatch(grammar, sentence):
            choices.append(key)
    if len(choices) != 1:
        return sentence, []
    key = choices[0]
    return '[[' + key + ']]', [key]


def fact_field_replacement(resolved, section):
    """Reconstruct a damaged exact-lookup body from its declared native facts.

    This is a replacement of rejected prose, not acceptance of a raw number.
    Preserve the original declaration order. Unknown refs, other field types,
    unsupported facts and scenario scopes cannot enter this route.
    """
    allowed = set(verified_fact_keys(resolved))
    raw = section.get('refs') if isinstance(section, dict) else None
    value = section.get('body') if isinstance(section, dict) else None
    if (not isinstance(raw, list) or not raw or len(raw) > 80 or not isinstance(value, str)
            or not all(isinstance(k, str) and k in allowed for k in raw)
            or any(k not in raw for k in TOKEN.findall(value))):
        return None
    keys = _unique(raw)
    return '\n'.join('[[' + k + ']]' for k in keys), keys


def fact_fallback_draft(resolved, original):
    """Last resort for a completely verified, requested fact-only lookup.

    Do not broaden this to arbitrary Fund/model errors. Require the original
    draft to have declared verified facts and contain no unknown tokens,
    unsupported refs or unsafe markup. A separate caller checks error class.
    """
    keys = verified_fact_keys(resolved)
    if (not keys or set(keys) != set(resolved.items) or resolved.blocked or resolved.omissions
            or not isinstance(original, dict) or set(original) not in (
                {'summary', 'sections', 'warnings'}, {'summary', 'summary_refs', 'sections', 'warnings'})):
        return None
    sections = original.get('sections')
    warnings = original.get('warnings')
    if not isinstance(sections, list) or not 1 <= len(sections) <= 12 or not isinstance(warnings, list):
        return None
    allowed = set(keys)
    declared = []
    for section in sections:
        if (not isinstance(section, dict) or set(section) != {'title', 'body', 'refs'}
                or not isinstance(section['refs'], list) or len(section['refs']) > 80
                or not all(isinstance(k, str) and k in allowed for k in section['refs'])):
            return None
        if any(not isinstance(section[part], str) or any(k not in section['refs']
               for k in TOKEN.findall(section[part])) for part in ('title', 'body')):
            return None
        declared.extend(section['refs'])
    if 'summary_refs' in original and (not isinstance(original['summary_refs'], list)
            or len(original['summary_refs']) > 8
            or not all(isinstance(k, str) and k in allowed for k in original['summary_refs'])):
        return None
    # A valid summary declaration is also affirmative original lookup scope.
    # An arbitrary ungrounded draft with no declared facts must still fail.
    declared.extend(original.get('summary_refs', []))
    if not declared:
        return None
    from .source_text import RAW_LINK
    fields = [original['summary'], *warnings, *(s[p] for s in sections for p in ('title', 'body'))]
    if any(not isinstance(v, str) or RAW_LINK.search(v) or '<' in v or '>' in v
           or '[[' in TOKEN.sub('', v) or ']]' in TOKEN.sub('', v)
           or any(k not in allowed for k in TOKEN.findall(v)) for v in fields):
        return None
    grouped = defaultdict(list)
    for key in keys:
        item = resolved.items[key]
        p = item['payload']
        grouped[(p['source_task_id'], p['source_run_id'], item['context']['target_name'])].append(key)
    if len(grouped) > 12 or any(len(group) > 80 for group in grouped.values()):
        return None
    return {'summary': '조회 자료에서 확인한 조건을 항목별로 안내합니다. 실제 적용 여부는 별도 확인이 필요합니다.',
            'summary_refs': [], 'sections': [
                {'title': '조회한 조건', 'body': '\n'.join('[[' + key + ']]' for key in group), 'refs': group}
                for group in grouped.values()], 'warnings': []}


def summary_attachment_index(resolved, sections, section_keys, key, evidence_body):
    """Consolidate exact evidence-only sections within the same calculation.

    No candidate, goal, difference, fact-option or scenario crossing. These
    bodies carry no metric assertion; every native payload remains attached.
    """
    from .semantic_delivery import scope_of

    def scope(ref):
        item = resolved.items.get(ref)
        if not item or item['kind'] != 'M':
            return None
        p = item['payload']
        identity = scope_of(item)
        if (p.get('candidate_id') or p.get('goal_ref') or not identity
                or not all(identity[:3])):
            return None
        return identity

    target_scope = scope(key)
    if target_scope is None:
        return None
    for index, (section, keys) in enumerate(zip(sections, section_keys, strict=True)):
        if (keys and len(keys) < 80 and 'comparison' not in section
                and section['title'] == '핵심 결론 근거'
                and section['body'] == evidence_body(resolved, keys) == evidence_body(resolved, [key])
                and all(scope(k) == target_scope for k in keys)):
            return index
    return None


def tied_allocation_guidance(resolved, comparison):
    """Explain a native allocation tradeoff without inferring a cashflow path."""
    if (not comparison or comparison.get('kind') != 'scenario'
            or comparison.get('status') != 'comparable_metrics' or len(resolved.scenarios) < 2):
        return ''
    from .tie_display import tied_rows
    from .semantic_contract import verified_inputs
    from .calculation_inputs import numeric
    scenario_ids = {scenario['id'] for scenario in resolved.scenarios}
    tied = {row['name'] for row in tied_rows(comparison)
            if {sid for d in row['differences'] for sid in (d.get('from_scenario_id'), d.get('to_scenario_id'))} == scenario_ids}
    if not {'projected_goal_amount_krw', 'remaining_debt_krw'} <= tied:
        return ''
    shares = []
    for scenario in resolved.scenarios:
        metrics = [item for item in resolved.items.values() if item['kind'] == 'M'
                   and item['payload'].get('scenario_id') == scenario['id']
                   and item['payload'].get('name') == 'projected_goal_amount_krw'
                   and item['internal'].get('tool') == 'calculate_scoped_goal_debt'
                   and item['payload'].get('feasible') is not False]
        if len(metrics) != 1:
            return ''
        inputs = verified_inputs(resolved, metrics[0])
        share = numeric(inputs.get('savings_share_pct')) if inputs else None
        if share is None or not 0 <= share <= 100:
            return ''
        shares.append(share)
    if len(set(shares)) < 2:
        return ''
    return ('같은 최종 목표 금액과 잔여부채만으로는 전략의 우위를 정할 수 없습니다. '
            '월 여유 예산의 저축·추가상환 배분은 다르므로 중간에 활용할 현금의 필요성과 '
            '부채를 줄이는 개인적 우선순위를 기준으로 선택해 보세요. 기간 중 현금흐름과 실제 상환 조건은 별도로 확인해야 합니다.')
