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


def _merge_section_refs(section, additions):
    for field, payloads in additions.items():
        existing = section.setdefault(field, [])
        for payload in payloads:
            if payload not in existing:
                existing.append(payload)


def is_rate_option_payload(payload):
    """An individually source-bound rate option, not a whole task result."""
    return isinstance(payload, dict) and 'rate_option_id' in payload and 'rate_evidence_refs' in payload


def _single_scope_target(resolved, sections, scope):
    """Merge only plain single-stage scopes. Preserve explicit child/scenario groups."""
    branches = resolved.advice_hierarchy['branches']
    # Preserve explicitly bound child-template sections. Other
    # branches may merge only into a section with the same source scope.
    if any(e.get('binding') == 'explicit' for branch in branches
           for e in branch.get('evaluations', [])) and (len(branches) > 1
           or len(branches[0].get('evaluations', [])) > 1):
        return None
    for section in sections:
        if ('comparison' in section or section['title'].startswith(('조회 후보 목록', '검증 후보 목록', '시나리오별 지표 비교 요약'))):
            continue
        # Keep the exact option/evidence selection of a displayed rate section.
        if any(is_rate_option_payload(p) for p in section.get('fact_refs', [])):
            continue
        tids = {p.get('source_task_id') for kind, field in SECTION_FIELDS.items()
                if kind != 'D' for p in section.get(field, [])}
        if tids and tids <= scope:
            return section
    return None


def append_verified_evidence_sections(resolved, sections, section_refs, resolve_token,
                                      *, insert_at=None, visible_keys=()):
    """Retain all approved scoped references; narrate only missing core metrics.

    Lookup keeps its query-aware selection. For analysis, structured evidence
    remains complete, including display-only refs. Narrative is not a second
    exhaustive report. Never merge across explicit child or scenario scopes.
    """
    if resolved.general or resolved.info_template or not getattr(resolved, 'advice_hierarchy', None):
        return
    from .safe_fallback import _rate_option_filter
    from .metric_display import primary_metric_keys
    from .text_display import evidence_body

    rate_matches = None
    present = _present_payloads(sections)
    by_task = defaultdict(list)
    for key, item in resolved.items.items():
        kind, payload = item['kind'], item['payload']
        if kind not in SECTION_FIELDS or kind in ('C', 'D') or payload in present[kind]:
            continue
        if kind == 'F' and 'rate_option' in item['internal']:
            if rate_matches is None:
                rate_matches = _rate_option_filter(resolved.question)
            if not rate_matches(item['internal']['rate_option']):
                continue
        by_task[payload.get('source_task_id')].append(key)

    additions = []
    retained = set()
    narrated = set(visible_keys)
    for title, scope in _answer_groups(resolved):
        scoped_keys = {key for tid in scope for key in by_task.get(tid, ())}
        keys = [key for key in resolved.items if key in scoped_keys and key not in retained]
        if not keys:
            continue
        # Only narrate a missing explicitly requested metric. If the model has
        # not narrated any result in this scope, supply a small core result.
        has_metric = any(key in resolved.items and resolved.items[key]['kind'] == 'M'
                         and not resolved.items[key]['payload'].get('candidate_id')
                         and resolved.items[key]['payload'].get('source_task_id') in scope
                         for key in narrated)
        core = primary_metric_keys(resolved.items, keys, resolved.question, limit=2,
                                   explicit_only=has_metric)
        core = set(core) - narrated
        target = _single_scope_target(resolved, sections, scope)
        regular = [key for key in keys if not is_rate_option_payload(resolved.items[key]['payload'])]
        options = [key for key in keys if is_rate_option_payload(resolved.items[key]['payload'])]
        groups = (regular, options) if target is not None and regular and options else (keys,)
        for batch in (group[start:start + MAX_SECTION_REFS] for group in groups
                      for start in range(0, len(group), MAX_SECTION_REFS)):
            lines = ['- ' + resolve_token(resolved.items[key]) for key in batch if key in core]
            refs = section_refs(resolved, batch)
            # Existing output schema is unchanged. Bounded same-scope merge
            # avoids an extra generic section for routine single-task answers.
            if (target is not None
                    and not any(is_rate_option_payload(resolved.items[key]['payload']) for key in batch)
                    and sum(len(target.get(field, [])) for field in SECTION_FIELDS.values()) + len(batch) <= 80
                    and len(target['body']) + len('\n'.join(lines)) + 1 <= 24000):
                _merge_section_refs(target, refs)
                if lines:
                    target['body'] += '\n' + '\n'.join(lines)
            else:
                body = '\n'.join(lines) if lines else evidence_body(resolved, batch)
                additions.append({'title': title, 'body': body, **refs})
            retained.update(batch)
            narrated.update(key for key in batch if key in core)
    from .section_presentation import distinguish_headings
    distinguish_headings(additions)
    if insert_at is None:
        sections.extend(additions)
    else:
        sections[insert_at:insert_at] = additions
