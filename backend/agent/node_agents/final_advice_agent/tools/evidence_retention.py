"""Retain approved answer evidence without asking the model to list it all.

Only Resolved.items is authoritative. Scope is the actual advice hierarchy,
never an inferred template, task-name pattern or draft plan. Output uses the
existing section reference fields, so the Output Guard can rebuild it exactly.
"""
from __future__ import annotations

from collections import defaultdict

from .source_text import safe_source_text


SECTION_FIELDS = {
    'C': 'candidate_refs', 'M': 'metrics', 'F': 'fact_refs',
    'T': 'source_text_refs', 'S': 'series_refs', 'G': 'goal_result_refs',
    'A': 'asset_snapshot_refs', 'R': 'roadmap_refs', 'D': 'difference_refs',
}
MAX_SECTION_REFS = 64
MAX_BODY_METRICS = 4


def _present_payloads(sections):
    delivered = defaultdict(list)
    for section in sections:
        for kind, field in SECTION_FIELDS.items():
            delivered[kind].extend(section.get(field, ()))
    return delivered


def _branch_label(resolved, sid, index):
    label = next((s['label'] for s in resolved.scenarios if s['id'] == sid), None)
    if (safe_source_text(label) and len(label) <= 120
            and not any(ch in label for ch in '\n\r\t')):
        return label
    return ('첫 번째', '두 번째', '세 번째')[index] + ' 시나리오'


def _template_label(template_id):
    # Use the exact registered title, not a guessed mapping from task names.
    from agent.supervisor.planning.tasks.registry import REGISTRY
    template = REGISTRY.get(template_id)
    label = getattr(template, 'title', None)
    return (label if safe_source_text(label) and len(label) <= 100
            and not any(ch in label for ch in '\n\r\t') else '개별 업무')


def _answer_groups(resolved):
    """Emit disjoint explicit-template/own-task scopes and shared facts once."""
    hierarchy = resolved.advice_hierarchy
    shared = set()
    for index, branch in enumerate(hierarchy['branches']):
        sid = branch['scenario_id']
        title = '검증된 추가 근거'
        if hierarchy['synthesis']['mode'] == 'scenario_then_synthesis':
            title += ' · ' + _branch_label(resolved, sid, index)
        elif sid is not None:
            title += ' · ' + _branch_label(resolved, sid, index)
        shared.update(branch['shared_task_ids'])
        # The evaluations have already been checked against the published plan.
        # The own-task list is the authority even when bindings are unavailable.
        own = set(branch['task_ids'])
        evaluations = branch.get('evaluations', [])
        explicit = [e for e in evaluations if e.get('binding') == 'explicit']
        groups = [set(e['task_ids']) for e in explicit]
        # The evaluator requires a complete authoritative mapping. Check the
        # partition again at the output boundary; never infer a child template.
        if (groups and set().union(*groups) == own
                and sum(map(len, groups)) == len(own)):
            for evaluation, group in zip(explicit, groups):
                yield title + ' · ' + _template_label(evaluation['template_id']), group
        elif own:
            yield title, own
    if shared:
        yield '공통 검증 근거', shared


def append_verified_evidence_sections(resolved, sections, section_refs, resolve_token,
                                      *, insert_at=None):
    """Attach missing approved analysis references, once and in source order.

    Exact/public lookup intentionally retains its existing query-aware selection;
    blindly adding unselected disclosure options would change the answer scope.
    For analysis, keep all approved references except rate options excluded by the
    existing query filter. Candidate delivery/order remains candidate_authority's
    responsibility; D references belong to the separate comparison section.
    """
    if resolved.general or resolved.info_template or not getattr(resolved, 'advice_hierarchy', None):
        return
    # Import lazily: safe_fallback imports response_builder, which imports us.
    from .safe_fallback import METRIC_LABELS, _rate_option_filter

    rate_matches = None
    present = _present_payloads(sections)
    by_task = defaultdict(list)
    for key, item in resolved.items.items():
        kind, payload = item['kind'], item['payload']
        if kind not in SECTION_FIELDS or kind in ('C', 'D'):
            continue
        if payload in present[kind]:
            continue
        if kind == 'F' and 'rate_option' in item['internal']:
            if rate_matches is None:
                rate_matches = _rate_option_filter(resolved.question)
            if not rate_matches(item['internal']['rate_option']):
                continue
        by_task[payload.get('source_task_id')].append(key)

    additions = []
    # Stable reference order independent of set order or repeated dependencies.
    for title, scope in _answer_groups(resolved):
        scoped_keys = {key for tid in scope for key in by_task.get(tid, ())}
        keys = [key for key in resolved.items if key in scoped_keys]
        for start in range(0, len(keys), MAX_SECTION_REFS):
            batch = keys[start:start + MAX_SECTION_REFS]
            body = ['답변에 생략된 검증 원본과 계산 근거를 함께 제공합니다.']
            count = 0
            for key in batch:
                item = resolved.items[key]
                if item['kind'] != 'M' or item['payload'].get('candidate_id'):
                    continue  # catalog figures and long conditions remain structured
                name = item['payload'].get('name')
                label = ('손익분기 금리' if name == 'break_even_rate_pct'
                         else METRIC_LABELS.get(name))
                if label and count < MAX_BODY_METRICS:
                    body.append('- ' + label + ': ' + resolve_token(item))
                    count += 1
            additions.append({'title': title, 'body': '\n'.join(body),
                              **section_refs(resolved, batch)})
    if insert_at is None:
        sections.extend(additions)
    else:
        sections[insert_at:insert_at] = additions
