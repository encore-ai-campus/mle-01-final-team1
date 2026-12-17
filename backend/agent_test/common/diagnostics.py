"""Safe error and timing observation; never serialize raw provider exceptions."""
import re


def error_details(exc):
    kind = type(exc).__name__
    result = {'error_type': kind}
    if kind in {'ContractError', 'SupervisorContractError', 'LegacyRouteRequired'}:
        message = str(exc)
        if re.fullmatch(r'[A-Z][A-Z0-9_]*(?::[A-Za-z0-9_]+){0,4}', message) and len(message) <= 200:
            result['contract_code'] = message
    # Only allow bounded server-authored labels, never raw input or exception text.
    context = getattr(exc, 'diagnostic_context', None)
    if isinstance(context, dict):
        safe = {k: v for k, v in context.items() if k in {'stage', 'field', 'template_id'}
                and isinstance(v, str) and re.fullmatch(r'[a-zA-Z0-9_.]{1,96}', v)}
        if safe:
            result['diagnostic_context'] = safe
    # Observe safe internal cause codes without changing the existing grading code.
    cause = getattr(exc, '__cause__', None)
    inner = str(cause) if isinstance(cause, (ValueError, TypeError, KeyError)) else ''
    if inner in {'TEMPLATE_EXECUTION_NOT_AUTHORIZED', 'REQUIRED_SCENARIO_WORK_EXCLUDED',
                 'FOLLOWUP_TARGET_REFERENCE_REQUIRED', 'FOLLOWUP_TARGET_MISMATCH',
                 'FOLLOWUP_EVIDENCE_TASK_REQUIRED', 'FOLLOWUP_EVIDENCE_DEPENDENCY_REQUIRED',
                 'FOLLOWUP_PRODUCT_DEPENDENCY_REQUIRED', 'FOLLOWUP_TARGET_DEPENDENCY_MISSING'}:
        result['cause_code'] = inner
    code = result.get('contract_code', '')
    if code.startswith('LOCKED_'):
        result['failure_category'] = 'execution_contract'
    elif code == 'STRICT_PROFILE_CHANGE_NOT_AUTHORIZED':
        result['failure_category'] = 'write_authorization'
    elif 'UNSUPPORTED_USER_QUOTE' in code or code.startswith(('STAGE_ONE_', 'STAGE_TWO_', 'DECISION_SELECTION_REJECTED')):
        result['failure_category'] = 'selection_or_provenance_contract'
    elif code == 'STRICT_REQUEST_UNSUPPORTED':
        result['failure_category'] = 'unsupported_or_unroutable_request'
    return result


def diagnostic_status(row, config):
    if row.get('status') in {'execution_error', 'not_run', 'not_supported'}:
        return row['status']
    checks = row.get('checks', [])
    failed = [c for c in checks if c['status'] == 'fail']
    if any(c.get('critical') or c['name'] in config.get('must_pass', []) for c in failed):
        return 'failed'
    score = row.get('score')
    if score is not None and score < config['pass_threshold']:
        return 'failed'
    if any(c['status'] == 'review' for c in checks) or row.get('review_note') or score is None:
        return 'review_required'
    return 'passed'
