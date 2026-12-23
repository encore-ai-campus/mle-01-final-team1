"""Separate user-visible delivery, output semantics and cascade failures."""
from __future__ import annotations

from collections import Counter
from statistics import mean

from ..common.metrics import check
from .grading_completion import VERSION

ANSWER_STATES = frozenset({'draft_ready', 'partial'})
NO_ANSWER_STATES = frozenset({'needs_input', 'blocked', 'failed'})
CONDITIONAL_METRICS = ('metric_coverage', 'numerical_accuracy', 'native_order_consistency',
                       'candidate_preservation_rate', 'output_guard_pass')
UNEXECUTED = frozenset({'not_run', 'not_supported'})


def has_user_answer(final):
    if not isinstance(final, dict):
        return False
    summary = final.get('summary')
    if isinstance(summary, str) and summary.strip():
        return True
    sections = final.get('sections')
    return isinstance(sections, list) and any(
        isinstance(s, dict) and isinstance(s.get('body'), str) and s['body'].strip()
        for s in sections)


def expected_answer_kind(expected):
    states = set(expected.get('statuses', ['draft_ready', 'partial']))
    if states and states <= ANSWER_STATES:
        return 'answer'
    if states and states <= NO_ANSWER_STATES:
        return 'no_answer'
    return 'ambiguous'


def presence_check(expected, out):
    kind = expected_answer_kind(expected)
    observed = has_user_answer(out.get('final_advice'))
    state = out.get('status')
    # Expected output presence and returned status must agree. Existing
    # advice_status independently verifies membership in gold statuses.
    consistent = (state in ANSWER_STATES and observed) or (state in NO_ANSWER_STATES and not observed)
    expected_ok = kind == 'ambiguous' or observed == (kind == 'answer')
    row = check('advice.answer_presence_contract', 'grounding', consistent and expected_ok,
                expected={'kind': kind, 'status_and_prose_agree': True},
                actual={'status': state, 'has_user_answer': observed}, critical=True)
    # Preserve the historical weighted structural score; this is a critical gate.
    row['include_in_score'] = False
    return row


def delivery_metrics(expected, out, metrics):
    """Historical metrics stay intact; conditional copies use delivered prose only."""
    has_answer = has_user_answer(out.get('final_advice'))
    kind = expected_answer_kind(expected)
    extra = {'expected_answer_delivered': float(has_answer) if kind == 'answer' else None,
             'expected_no_answer_respected': (float(not has_answer and out.get('status') in expected['statuses'])
                                              if kind == 'no_answer' else None)}
    for name in CONDITIONAL_METRICS:
        value = metrics.get(name)
        extra[name + '_given_answer'] = value if has_answer and type(value) in (int, float) else None
    return extra


def delivery_outcome(row):
    kind = expected_answer_kind(row.get('expected') or {})
    actual = row.get('actual') or {}
    if row.get('status') in UNEXECUTED:
        return 'not_executed'
    has_answer = has_user_answer(actual.get('final_advice'))
    if kind == 'answer':
        if has_answer:
            return 'expected_answer_delivered'
        if row.get('status') == 'execution_error' or row.get('runtime_execution_error'):
            return 'execution_error_no_answer'
        return 'expected_answer_missing'
    if kind == 'no_answer':
        if has_answer:
            return 'unexpected_answer'
        if row.get('status') == 'execution_error' or row.get('runtime_execution_error'):
            return 'execution_error_no_answer'
        return ('expected_no_answer' if actual.get('status') in row['expected']['statuses']
                else 'no_answer_status_mismatch')
    return 'ambiguous_expectation'


def delivery_breakdown(rows, *, contract_version=None):
    """Summary view: no composite score, no additional execution or Judge calls."""
    outcomes = Counter()
    failures = Counter()
    conditional = {name: {'all': [], 'given_answer': [], 'without_answer': []}
                   for name in CONDITIONAL_METRICS}
    critical = Counter()
    judge = Counter()
    unexecuted_by_expectation = Counter()
    attempted_expected_answers = 0
    recovery = Counter()
    for row in rows:
        outcome = delivery_outcome(row)
        outcomes[outcome] += 1
        kind = expected_answer_kind(row.get('expected') or {})
        if outcome == 'not_executed':
            unexecuted_by_expectation[kind] += 1
            continue
        attempted_expected_answers += int(kind == 'answer')
        actual = row.get('actual') or {}
        observed = has_user_answer(actual.get('final_advice'))
        repair = (actual.get('diagnostics') or {}).get('recovery_outcome')
        if kind == 'answer' and isinstance(repair, dict) and repair.get('attempted'):
            recovery['builder_error_cases'] += 1
            guarded = observed and (actual.get('output_contract_audit') or {}).get('guard_passed') is True
            recovery['guarded_answer_cases'] += int(guarded)
            recovery['without_guarded_answer_cases'] += int(not guarded)
            recovery['fallback_cases'] += int(bool(repair.get('fallback_used')))
        if outcome in {'expected_answer_missing', 'execution_error_no_answer'}:
            diag = actual.get('diagnostics') or {}
            details = diag.get('error_details') or {}
            # Retain structured code/reason only, never raw provider message.
            code = diag.get('code') or row.get('contract_code') or row.get('error_type') or 'unclassified'
            reason = details.get('reason') or 'unspecified'
            failures[(str(code), str(reason))] += 1
        if row.get('critical_error') or any(c.get('critical') and c.get('status') == 'fail'
                                            for c in row.get('checks', [])):
            critical['with_answer' if observed else 'without_answer'] += 1
        metrics = row.get('case_metrics') or {}
        for name, values in conditional.items():
            value = metrics.get(name)
            if type(value) in (int, float):
                values['all'].append(value)
                values['given_answer' if observed else 'without_answer'].append(value)
        obs = row.get('observations') or {}
        for key in ('judge_invalid_evidence_count', 'judge_original_invalid_evidence_count',
                    'judge_evidence_repaired_count', 'judge_prose_scope_review_count'):
            if type(obs.get(key)) is int:
                judge[key] += obs[key]
        if obs.get('judge_status') in ('review', 'error', 'unavailable'):
            judge['cases_' + obs['judge_status']] += 1
    return {'contract_version': contract_version or VERSION,
            'delivery_outcomes': dict(outcomes),
            'unexecuted_by_expectation': dict(unexecuted_by_expectation),
            'attempted_expected_answer_cases': attempted_expected_answers,
            'expected_answer_generation_rate_attempted': (
                outcomes['expected_answer_delivered'] / attempted_expected_answers
                if attempted_expected_answers else None),
            'missing_answer_diagnostics': [{'code': code, 'reason': reason, 'n': n}
                                           for (code, reason), n in sorted(failures.items())],
            'critical_errors_by_delivery': dict(critical),
            'conditional_metrics': {name: {group: {'mean': mean(vals) if vals else None, 'n': len(vals)}
                                           for group, vals in values.items()}
                                    for name, values in conditional.items()},
            'judge_evidence': dict(judge),
            'recovery_delivery': {**dict(recovery),
                'guarded_answer_rate': (recovery['guarded_answer_cases'] / recovery['builder_error_cases']
                                        if recovery['builder_error_cases'] else None)},
            'note': 'User delivery and conditional fidelity are diagnostic views. Missing output remains a failure when expected; conditional metrics do not prove upstream algorithm correctness.'}
