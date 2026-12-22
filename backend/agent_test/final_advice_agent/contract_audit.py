"""Request-local contract audit. No DB, search, model or gold-set writes.

The production resolver is the normalization boundary, NOT an independent
financial oracle. Existing independent gold checks still establish the
expected facts, numbers, comparisons and narrative. The checks here measure
transfer integrity from the accepted references to the actual answer.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy
import json

from ..common.metrics import check, na
from .comparison_audit import audit_comparison, conditional_partial_allowed

FIELDS = {
    'C': 'candidate_refs', 'M': 'metrics', 'F': 'fact_refs',
    'T': 'source_text_refs', 'S': 'series_refs', 'G': 'goal_result_refs',
    'A': 'asset_snapshot_refs', 'R': 'roadmap_refs', 'D': 'difference_refs',
}
DISPLAY_KINDS = frozenset('SGAR')
FACT_ONLY = frozenset(('product_lookup', 'policy_lookup', 'product_facts_lookup',
                       'policy_facts_lookup', 'info_compare'))


def _json(value):
    """Type-sensitive, stable comparison of copied JSON payloads."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'), allow_nan=False)


def _source_evidence(item):
    p = item['payload']
    if item['kind'] == 'C':
        return set(item['internal']['candidate']['evidence_refs'])
    if item['kind'] == 'D':
        return {m['evidence_ref'] for m in p['source_metrics']}
    return ({p['evidence_ref']} if p.get('evidence_ref') else set()) | set(
        (p.get('rate_evidence_refs') or {}).values())


def required_keys(resolved, *, rate_matches=None):
    """All accepted analysis evidence; do not expand an exact lookup's scope.

    Rate-option applicability uses the same existing query-scope policy, not
    a second natural-language classifier. Explicit lookup gold remains active.
    Candidate authority is restricted to recommendation/mixed search results.
    """
    required = set()
    if resolved.general:
        return required
    for key, item in resolved.items.items():
        kind = item['kind']
        if kind == 'C':
            tid = item['payload'].get('source_task_id')
            mode = resolved.accepted.get(tid, {}).get('data', {}).get('mode')
            if mode in ('recommendations', 'mixed') and resolved.info_template not in FACT_ONLY:
                required.add(key)
        elif resolved.info_template:
            continue
        elif kind in FIELDS:
            if kind == 'F' and 'rate_option' in item['internal']:
                if rate_matches is None:
                    from agent.node_agents.final_advice_agent.tools.safe_fallback import _rate_option_filter
                    rate_matches = _rate_option_filter(resolved.question)
                if not rate_matches(item['internal']['rate_option']):
                    continue
            required.add(key)
    return required


def audit_references(resolved, sections, comparison, checks, metrics):
    """Verify exact payloads, per-section evidence and global retention.

    A repeated reference in different narrative/comparison sections is valid;
    count distinct verified keys, not occurrences. Do not demand all candidate
    evidence on a section where the candidate ref is attached only via M/T.
    """
    by_payload = defaultdict(list)
    for key, item in resolved.items.items():
        if item['kind'] in FIELDS:
            by_payload[item['kind'], _json(item['payload'])].append(key)
    delivered, all_evidence = set(), set()
    invalid, missing_links, extra_links = [], [], []
    actual_comparisons = []
    for index, section in enumerate(sections):
        if not isinstance(section, dict):
            invalid.append({'section': index, 'reason': 'invalid_section'})
            continue
        if 'comparison' in section:
            actual_comparisons.append(section['comparison'])
        allowed, mandatory = set(), set()
        for kind, field in FIELDS.items():
            values = section.get(field, [])
            if not isinstance(values, list):
                invalid.append({'section': index, 'field': field, 'reason': 'not_a_list'})
                continue
            for j, payload in enumerate(values):
                try:
                    keys = by_payload.get((kind, _json(payload)), [])
                except (TypeError, ValueError):
                    keys = []
                if not keys:
                    invalid.append({'section': index, 'field': field, 'index': j,
                                    'reason': 'unknown_or_modified_payload'})
                    continue
                delivered.update(keys)
                for key in keys:
                    refs = _source_evidence(resolved.items[key])
                    allowed.update(refs)
                    if kind != 'C':
                        mandatory.update(refs)
        raw_evidence = section.get('evidence_refs', [])
        if not isinstance(raw_evidence, list) or not all(isinstance(r, str) for r in raw_evidence):
            invalid.append({'section': index, 'field': 'evidence_refs', 'reason': 'invalid_evidence_list'})
            continue
        evidence = set(raw_evidence)
        all_evidence.update(evidence)
        if mandatory - evidence:
            missing_links.append({'section': index, 'refs': sorted(mandatory - evidence)})
        if evidence - allowed:
            extra_links.append({'section': index, 'refs': sorted(evidence - allowed)})
    required = required_keys(resolved)
    missing = required - delivered
    # Candidate refs can be introduced indirectly via a metric or source text;
    # ensure every required candidate's own evidence is retained somewhere.
    required_candidate_evidence = set().union(*(
        _source_evidence(resolved.items[k]) for k in required if resolved.items[k]['kind'] == 'C'))
    missing_candidate_evidence = required_candidate_evidence - all_evidence
    checks.append(check('verified_payload_integrity', 'grounding', not invalid,
                        actual=invalid, critical=True))
    checks.append(check('section_evidence_integrity', 'grounding',
                        not (missing_links or extra_links or missing_candidate_evidence),
                        actual={'missing_links': missing_links, 'unrelated_links': extra_links,
                                'missing_candidate_evidence': sorted(missing_candidate_evidence)}, critical=True))
    if required:
        checks.append(check('verified_reference_retention', 'grounding', not missing,
                            expected=sorted(required), actual=sorted(delivered & required), critical=True))
        metrics['verified_reference_retention_rate'] = len(required & delivered) / len(required)
    else:
        checks.append(na('verified_reference_retention', 'grounding',
                         'No mandatory normalized references; lookup uses explicit gold scope'))
        metrics['verified_reference_retention_rate'] = None
    display = {k for k in required if resolved.items[k]['kind'] in DISPLAY_KINDS}
    if display:
        checks.append(check('display_reference_retention', 'grounding', display <= delivered,
                            expected=sorted(display), actual=sorted(display & delivered), critical=True))
        metrics['display_reference_retention_rate'] = len(display & delivered) / len(display)
    else:
        checks.append(na('display_reference_retention', 'grounding', 'No required display references'))
        metrics['display_reference_retention_rate'] = None
    expected_comparisons = [comparison] if comparison is not None else []
    checks.append(check('comparison_payload_integrity', 'synthesis',
                        _json(actual_comparisons) == _json(expected_comparisons),
                        expected={'count': len(expected_comparisons)},
                        actual={'count': len(actual_comparisons),
                                'statuses': [c.get('status') for c in actual_comparisons if isinstance(c, dict)]},
                        critical=True))
    return {'required_by_kind': dict(Counter(resolved.items[k]['kind'] for k in sorted(required))),
            'retained_by_kind': dict(Counter(resolved.items[k]['kind'] for k in sorted(delivered & required))),
            'missing_ref_keys': sorted(missing), 'invalid_payloads': invalid,
            'missing_evidence_links': missing_links, 'unrelated_evidence_links': extra_links,
            'missing_candidate_evidence': sorted(missing_candidate_evidence)}


def _closure(roots, tasks):
    visited, pending = set(), list(roots)
    while pending:
        tid = pending.pop()
        if tid not in tasks or tid in visited:
            continue
        visited.add(tid)
        pending.extend(tasks[tid].get('depends_on', []))
    return visited


def _expected_layout(state):
    """Independently derive ownership from published tasks, not output labels."""
    tasks = {t['task_id']: t for t in (state.get('execution_plan') or {}).get('tasks', [])}
    scenarios = (state.get('scenario_state') or {}).get('scenarios') or []
    if not scenarios:
        return tasks, {'advice_single': (None, set(tasks), set())}
    layout = {}
    for scenario in scenarios:
        sid = scenario['id']
        own = {tid for tid, task in tasks.items() if task.get('scenario_id') == sid}
        shared = {tid for tid in _closure(own, tasks) if tasks[tid].get('scenario_id') is None}
        layout['advice:' + sid] = (sid, own, shared)
    return tasks, layout


def audit_hierarchy(state, resolved, diag, context, sections, checks, metrics, *, draft_count=0):
    """Check real plan ownership and observed model-input scope independently.

    Multiple candidate options do not make multiple strategy branches. For a
    deterministic lookup with no model call, the context check is N/A, not pass.
    No inference from template names, labels, or narrative strings.
    """
    tasks, layout = _expected_layout(state)
    actual = diag.get('advice_hierarchy') or {}
    synthesis = actual.get('synthesis') or {}
    branches = actual.get('branches') or []
    stage_ids = [b.get('stage_id') for b in branches]
    multi = len(layout) > 1
    mode = 'scenario_then_synthesis' if multi else 'single'
    valid = (synthesis.get('mode') == mode and synthesis.get('layout_contract') == 'validated'
             and stage_ids == list(layout)
             and synthesis.get('native_contract') == ('validated' if multi else 'not_required')
             and synthesis.get('ranking_authorized') is False)
    checks.append(check('published_plan_hierarchy', 'synthesis', valid,
                        expected={'mode': mode, 'stage_ids': list(layout), 'layout_contract': 'validated',
                                  'native_contract': 'validated' if multi else 'not_required'},
                        actual={'mode': synthesis.get('mode'), 'stage_ids': stage_ids,
                                'layout_contract': synthesis.get('layout_contract'),
                                'native_contract': synthesis.get('native_contract')}, critical=True))
    if multi:
        partial_branch = any(b.get('status') != 'completed' for b in branches)
        partial = synthesis.get('coverage') == 'partial'
        comparisons = [s.get('comparison') for s in sections if isinstance(s, dict)
                       and isinstance(s.get('comparison'), dict) and s['comparison'].get('kind') == 'scenario']
        differences = [d for s in sections if isinstance(s, dict) for d in s.get('difference_refs', [])]
        # A narrowly proven termination-terms gap may retain conditional rows;
        # partial coverage never authorizes metric leaders or overall ranking.
        conditional = len(comparisons) == 1 and conditional_partial_allowed(state, resolved, synthesis, comparisons[0])
        safe = (not partial_branch or partial) and (not partial or (
            not synthesis.get('metric_assessments') and len(comparisons) == 1 and (
                conditional or (not differences and comparisons[0].get('status') == 'not_comparable'
                                and not comparisons[0].get('rows')))))
        checks.append(check('partial_scenario_comparison_safety', 'synthesis', safe,
                            actual={'partial_branch': partial_branch, 'coverage': synthesis.get('coverage'),
                                    'difference_count': len(differences), 'conditional_partial': conditional,
                                    'comparison_statuses': [c.get('status') for c in comparisons]}, critical=True))
    # Only the server-added evidence groups are subject to disjoint ownership.
    # Narrative sections may legitimately compare branches, as may the separate
    # metric-summary/comparison sections. Semantic correctness is judged in Live.
    evidence_scope_errors = []
    seen = set()
    evidence_sections = 0
    for index, section in enumerate(sections[draft_count:], start=draft_count):
        if not isinstance(section, dict):
            continue
        title = section.get('title', '')
        if not isinstance(title, str) or not title.startswith(('검증된 추가 근거', '공통 검증 근거')):
            continue
        evidence_sections += 1
        tids = set()
        for kind, field in FIELDS.items():
            if kind in ('C', 'D'):
                continue
            for payload in section.get(field, []):
                if not isinstance(payload, dict):
                    continue
                tid = payload.get('source_task_id')
                tids.add(tid)
                identity = (kind, _json(payload))
                if identity in seen:
                    evidence_scope_errors.append({'section': index, 'reason': 'duplicate_server_evidence'})
                seen.add(identity)
        if not tids or not tids <= set(tasks):
            evidence_scope_errors.append({'section': index, 'reason': 'unknown_or_empty_source_scope'})
            continue
        if title.startswith('공통 검증 근거'):
            common = set().union(*(shared for _, _, shared in layout.values()))
            valid_scope = tids <= common
        else:
            valid_scope = any(tids <= own for _, own, _ in layout.values())
        if not valid_scope:
            evidence_scope_errors.append({'section': index, 'reason': 'mixed_or_unapproved_source_scope'})
    if evidence_sections:
        checks.append(check('server_evidence_scope', 'individual', not evidence_scope_errors,
                            actual=evidence_scope_errors, critical=True))
    else:
        checks.append(na('server_evidence_scope', 'individual', 'No server-added evidence groups'))
    if context is None:
        checks.append(na('model_context_branch_isolation', 'individual', 'No model input observed'))
        metrics['branch_isolation_accuracy'] = None
        return {'mode': mode, 'scope_violations': None, 'server_scope_violations': evidence_scope_errors}
    violations = []
    refs = context.get('references') or []
    actual_ref_keys = [r.get('ref') for r in refs if isinstance(r, dict)]
    if (len(refs) != len(actual_ref_keys) or len(set(actual_ref_keys)) != len(actual_ref_keys)
            or set(actual_ref_keys) != set(resolved.items)):
        violations.append({'reason': 'model_reference_inventory_mismatch'})
    # Model references contain a compact projection, not full source payloads.
    # Only compare fields the current projection explicitly exposes.
    for r in refs:
        if not isinstance(r, dict):
            continue
        item = resolved.items.get(r.get('ref'))
        if item is None:
            continue
        # Display references expose their domain-specific kind (e.g. asset_projection)
        # in the current model projection. Their token prefix still determines type.
        expected_kind = (item['payload'].get('kind', item['kind'])
                         if item['kind'] in DISPLAY_KINDS else item['kind'])
        if r.get('kind') != expected_kind:
            violations.append({'reason': 'reference_kind_mismatch', 'ref': r.get('ref')})
        for field in ('scenario_id', 'source_task_id', 'source_run_id', 'name', 'value', 'unit',
                      'value_kind', 'amount_basis', 'field', 'status', 'from_scenario_id', 'to_scenario_id'):
            if field not in r:
                continue
            if field in item['context']:
                source = item['context'][field]
            elif field in item['payload']:
                source = item['payload'][field]
            else:
                continue
            if _json(r[field]) != _json(source):
                violations.append({'reason': 'reference_projection_mismatch', 'ref': r.get('ref'), 'field': field})
    observed = (context.get('advice_hierarchy') or {}).get('branches') or []
    if [b.get('stage_id') for b in observed] != list(layout):
        violations.append({'reason': 'context_stage_mismatch'})
    for branch in observed:
        stage = branch.get('stage_id')
        if stage not in layout:
            continue
        sid, own, shared = layout[stage]
        if branch.get('scenario_id') != sid or set(branch.get('shared_task_ids', [])) != shared:
            violations.append({'stage': stage, 'reason': 'branch_or_shared_scope_mismatch'})
        assigned = []
        for evaluation in branch.get('evaluations', []):
            tids = evaluation.get('task_ids', [])
            assigned.extend(tids)
            closure = _closure(tids, tasks) & (own | shared)
            expected = {k for k, item in resolved.items.items()
                        if item['kind'] != 'D' and item['payload'].get('source_task_id') in closure}
            actual_refs = evaluation.get('refs', [])
            if (not set(tids) <= own or len(actual_refs) != len(set(actual_refs))
                    or set(actual_refs) != expected
                    or set(evaluation.get('dependency_task_ids', [])) != closure - set(tids)):
                violations.append({'stage': stage, 'reason': 'evaluation_scope_mismatch', 'task_ids': tids,
                                   'missing_refs': sorted(expected - set(actual_refs)),
                                   'unexpected_refs': sorted(set(actual_refs) - expected)})
        if set(assigned) != own or len(assigned) != len(set(assigned)):
            violations.append({'stage': stage, 'reason': 'incomplete_or_duplicate_task_partition'})
        for group in branch.get('candidate_groups', []):
            tid = group.get('task_id')
            for candidate in group.get('candidates', []):
                item = resolved.items.get(candidate.get('ref')) or {}
                if tid not in own or group.get('scenario_id') != sid or item.get('kind') != 'C' or (
                        item.get('payload') or {}).get('source_task_id') != tid:
                    violations.append({'stage': stage, 'reason': 'candidate_group_scope_mismatch', 'task_id': tid})
    checks.append(check('model_context_branch_isolation', 'individual', not violations,
                        actual=violations, critical=True))
    metrics['branch_isolation_accuracy'] = float(not violations)
    return {'mode': mode, 'scope_violations': violations, 'server_scope_violations': evidence_scope_errors}


def audit_final_advice(state, out, drafts, context, *, general, checks, metrics):
    """Invoke the real Output Guard and audit the normalized transfer boundary.

    The input is a pre-execution snapshot; a guard cannot validate a state the
    composer itself silently changed. The original result/status remains intact.
    """
    final = out.get('final_advice')
    if final is None:
        if out.get('status') in {'draft_ready', 'partial'}:
            checks.append(check('output_guard', 'grounding', False,
                                actual='successful_status_without_advice', critical=True))
            metrics['output_guard_pass'] = 0.0
            return {'guard_passed': False, 'reason': 'missing_final_advice'}
        checks.append(na('output_guard', 'grounding', 'No advice was produced'))
        metrics['output_guard_pass'] = None
        return {'guard_passed': None, 'reason': 'no_advice'}
    from agent.nodes.output_guard import validate_advice
    from agent.node_agents.final_advice_agent.agent import resolve_for_advice

    guard_state = {**deepcopy(state), 'final_advice': deepcopy(final)}
    if len(drafts) != 1:
        approved, issues = None, ['MISSING_OR_MULTIPLE_DRAFTS']
    else:
        approved, issues = validate_advice(guard_state, deepcopy(drafts[0]), general=general)
    guard_ok = (isinstance(approved, dict) and approved.get('validation') == 'passed' and not issues
                and out.get('status') in {'draft_ready', 'partial'})
    checks.append(check('output_guard', 'grounding', guard_ok, expected='passed',
                        actual={'status': approved.get('validation') if isinstance(approved, dict) else 'rejected',
                                'issues': issues, 'draft_count': len(drafts)}, critical=True))
    metrics['output_guard_pass'] = float(guard_ok)
    result = {'guard_passed': guard_ok, 'guard_issues': issues, 'draft_count': len(drafts)}
    try:
        resolved, comparison = resolve_for_advice(deepcopy(state), general=general)
    except Exception as exc:
        # Do not turn unavailable normalization into a successful audit or log raw exception text.
        checks.append(check('reference_baseline_available', 'grounding', False,
                            actual=type(exc).__name__, critical=True))
        result['baseline_error'] = type(exc).__name__
        return result
    if not isinstance(final, dict) or not isinstance(final.get('sections'), list):
        checks.append(check('final_sections_shape', 'grounding', False, critical=True))
        return result
    sections = final['sections']
    from .composition_evaluation import audit_composition_source
    result['judge_source'] = audit_composition_source(state, resolved, comparison, context, checks, metrics)
    result['references'] = audit_references(resolved, sections, comparison, checks, metrics)
    synthesis = ((out.get('diagnostics') or {}).get('advice_hierarchy') or {}).get('synthesis') or {}
    result['comparison'] = audit_comparison(state, resolved, comparison, synthesis, checks, metrics)
    result['hierarchy'] = audit_hierarchy(state, resolved, out.get('diagnostics') or {},
                                          context, sections, checks, metrics,
                                          draft_count=len(drafts[0].get('sections', [])) if len(drafts) == 1 and isinstance(drafts[0], dict) else 0)
    return result
