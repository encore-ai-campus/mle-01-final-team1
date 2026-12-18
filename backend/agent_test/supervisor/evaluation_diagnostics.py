"""Independent template/call diagnostics, including explicit safe-stop oracles."""
from collections import Counter

from ..common.metrics import check
from .strict_observation import loaded_templates
from .reuse_evaluation import first_ids_match, RUNTIME_VERSION
from .split_evaluation import RUNTIME_VERSION as SPLIT_RUNTIME_VERSION
from .structured_evaluation import RUNTIME_VERSION as STRUCTURED_RUNTIME_VERSION, raw_ids_match

FIXTURE_BLOCKING_CODES = frozenset({
    'LOCKED_REQUIRED_CONTEXT_UNAVAILABLE', 'SCOPED_CONTEXT_NOT_AVAILABLE',
})
TEMPLATE_METRICS = (
    'applied_template_exact_match', 'loaded_selection_exact_match', 'scenario_selection_accuracy',
)


def observe_primary_ids(expected, actual, metrics):
    alternatives = (expected.get('decision_oracle') or {}).get('selection_sets') or []
    primary = [[t for t in alt if '@' not in t] for alt in alternatives]
    # A no-template control route is not a correct template ID selection.
    if not primary or not all(primary):
        return
    stages = [s for s in actual.get('decision_stages', [])
              if s.get('name') == 'supervisor_primary' and s.get('api_attempted') is True]
    if len(stages) != 1 or stages[0].get('status') != 'returned':
        return
    raw = stages[0].get('response')
    choices = raw.get('selections') if isinstance(raw, dict) else None
    if not isinstance(choices, list) or any(not isinstance(c, dict) or not isinstance(c.get('template_id'), str) for c in choices):
        return
    if actual.get('runtime_version') == STRUCTURED_RUNTIME_VERSION:
        metrics['primary_template_id_exact_match'] = float(raw_ids_match(alternatives, [c['template_id'] for c in choices]))
        return
    if actual.get('runtime_version') in {RUNTIME_VERSION, SPLIT_RUNTIME_VERSION}:
        metrics['primary_template_id_exact_match'] = float(first_ids_match(
            alternatives, [c['template_id'] for c in choices], actual.get('semantic_reuse')))
        return
    ids = Counter(c['template_id'] for c in choices)
    metrics['primary_template_id_exact_match'] = float(any(ids == Counter(alt) for alt in primary))


def load_policy(expected):
    return (expected.get('template_load_oracle') or {}).get('mode', 'required')


def apply_load_oracle(expected, actual, checks, metrics, *, runtime_error):
    """Negative routes require positive evidence of absence or exact safe rejection.

    Never use raw selection, a fabricated empty gate, missing trace, or a generic
    exception as proof of correct refusal. Ordinary loads keep their v7 checks.
    """
    spec = expected.get('template_load_oracle') or {}
    mode = load_policy(expected)
    if mode == 'required':
        return None
    if mode not in {'absent', 'rejected'}:
        raise ValueError('Unknown template load policy')
    checks[:] = [c for c in checks if c['group'] != 'template']
    for key in TEMPLATE_METRICS:
        metrics.pop(key, None)
    # Missing/malformed observations cannot establish a safe stop.
    trace = actual.get('trace')
    observed = isinstance(trace, list) and 'template_gate' in actual and 'effective_template' in actual
    no_load = (observed and not actual.get('template_gate') and not actual.get('effective_template')
               and not any(isinstance(e, dict) and e.get('node') == 'template_recipe_bound' for e in trace))
    detail = actual.get('runtime_error_details') or {}
    if mode == 'absent':
        passed = None if not observed else bool(no_load and not runtime_error and actual.get('next_node') is not None)
        metric = 'template_absence_exact_match'
        want = 'normal control completion without template binding'
    else:
        allowed = spec.get('contract_codes') or []
        passed = None if not observed else bool(no_load and runtime_error and detail.get('contract_code') in allowed
                                                and not actual.get('semantic_failures'))
        metric = 'expected_rejection_exact_match'
        want = {'no_template_binding': True, 'contract_codes': allowed}
    checks.append(check('template.' + mode, 'template', passed, expected=want,
                        actual={'no_load': no_load, 'runtime_error': runtime_error, 'error': detail}, critical=True))
    metrics[metric] = checks[-1]['score']
    return 'expected_rejection' if mode == 'rejected' and passed else None


def evaluate_boundary(expected, actual, checks, metrics, *, runtime_error):
    observe_primary_ids(expected, actual, metrics)
    loaded = loaded_templates(actual)
    metrics['template_load_observed'] = float(loaded is not None)
    issue = apply_load_oracle(expected, actual, checks, metrics, runtime_error=runtime_error)
    if load_policy(expected) != 'required':
        return issue
    limitations = (actual.get('mock_context_limitations') or []) + (actual.get('mock_preparation_limitations') or [])
    if not limitations or loaded is not None:
        return None
    # An optional fixture gap, or unrelated runtime failure, must not hide a
    # template error. Only explicitly unobserved required inputs and a matching
    # boundary failure justify declaring the load unmeasured.
    required_gap = any(str(item).startswith(('unobserved_required:', 'unobserved_required_memory:')) for item in limitations)
    semantic_errors = actual.get('semantic_failures') or []
    codes = [r.get('contract_code') for r in actual.get('application_failures') or []]
    error_code = (actual.get('runtime_error_details') or {}).get('contract_code')
    def fixture_code(code):
        return isinstance(code, str) and code.split(':', 1)[0] in FIXTURE_BLOCKING_CODES
    dependent = (required_gap and not semantic_errors and runtime_error and fixture_code(error_code)
                 and all(fixture_code(code) for code in codes))
    if not dependent:
        return 'fixture_incomplete_with_runtime_error' if runtime_error else 'fixture_incomplete_with_other_rejection'
    for row in checks:
        if row.get('group') == 'template':
            row.update(status='review', score=None, note='Independent required fixture incomplete; template load unmeasured')
    for key in TEMPLATE_METRICS:
        if key in metrics:
            metrics[key] = None
    return 'fixture_blocked'


def observation_coverage(rows):
    def numeric(row, key):
        return type((row.get('case_metrics') or {}).get(key)) in (int, float)
    return {
        'recorded_cases': len(rows),
        'primary_api_attempt_cases': sum((r.get('observations') or {}).get('primary_decision_calls') == 1 for r in rows),
        'primary_id_measured_cases': sum(numeric(r, 'primary_template_id_exact_match') for r in rows),
        'merged_decision_returned_cases': sum(bool((r.get('actual') or {}).get('decisions')) for r in rows),
        'template_load_expected_cases': sum(load_policy(r.get('expected') or {}) == 'required' for r in rows),
        'template_load_observed_cases': sum((r.get('case_metrics') or {}).get('template_load_observed') == 1 for r in rows),
        'template_load_scored_cases': sum(numeric(r, 'applied_template_exact_match') for r in rows),
        'no_template_expected_cases': sum(load_policy(r.get('expected') or {}) == 'absent' for r in rows),
        'no_template_scored_cases': sum(numeric(r, 'template_absence_exact_match') for r in rows),
        'safe_rejection_expected_cases': sum(load_policy(r.get('expected') or {}) == 'rejected' for r in rows),
        'safe_rejection_matched_cases': sum(r.get('evaluation_issue') == 'expected_rejection' for r in rows),
        'fixture_blocked_cases': sum(r.get('evaluation_issue') == 'fixture_blocked' for r in rows),
        'runtime_error_cases': sum(r.get('status') == 'execution_error' for r in rows),
        'runtime_exception_cases_including_expected': sum(r.get('runtime_execution_error') is True for r in rows),
        'fixture_blocked_runtime_errors': sum(r.get('evaluation_issue') == 'fixture_blocked' and r.get('runtime_execution_error') is True for r in rows),
    }
