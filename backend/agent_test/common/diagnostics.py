"""Safe error and timing observation; never serialize raw provider exceptions."""
import re


def error_details(exc):
    kind = type(exc).__name__
    result = {'error_type': kind}
    if kind in {'ContractError', 'SupervisorContractError', 'LegacyRouteRequired'}:
        message = str(exc)
        if re.fullmatch(r'[A-Z][A-Z0-9_]*(?::[A-Za-z0-9_]+){0,4}', message) and len(message) <= 200:
            result['contract_code'] = message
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
