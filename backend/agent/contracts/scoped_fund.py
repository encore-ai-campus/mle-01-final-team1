"""Shared server-owned scoped Fund dispatch contract (v1 wire unchanged).

The Dispatcher authenticates the publication. This module only verifies integrity
and turns already validated inputs into registered Fund calls. No Supervisor or
Fund implementation imports; existing adapters continue to use the same keys.
"""
from copy import deepcopy
import hashlib
import json

KEY = 'supervisor_scoped_execution_v1'
MARKER = '[supervisor_scoped_v1:'
PREFIX = 'sv5_'
TOOLS = frozenset({'calculate_savings_principal', 'calculate_deposit_maturity',
                   'calculate_savings_maturity', 'calculate_early_termination',
                   'calculate_early_repayment', 'solve_loan_capacity', 'project_future_assets',
                   'calculate_goal_amount', 'calculate_scoped_housing_cost',
                   'calculate_scoped_reallocation', 'calculate_scoped_goal_debt',
                   'calculate_scoped_goal_funding'})


def digest(body):
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=True, allow_nan=False,
                                    separators=(',', ':')).encode()).hexdigest()


def reserved(task):
    return str(task.get('task_id', '')).startswith(PREFIX) or str(task.get('objective', '')).startswith(MARKER)


def fund_calls(request):
    """Actual Fund runner invokes its existing schema/provenance engine.

    Constants come only from compiled jobs; numeric values use verified refs.
    A reserved marker without the matching job fails instead of invoking a model.
    """
    marker = (request.get('consultation_inputs') or {}).get(KEY)
    if not reserved(request):
        if marker is not None:
            raise ValueError('SCOPED_UNEXPECTED_MANIFEST')
        return None
    if not isinstance(marker, dict) or set(marker) != {'body', 'refs'}:
        raise ValueError('SCOPED_MISSING_MANIFEST')
    body, refs = marker['body'], marker['refs']
    required = {'consultation_id','turn_id','template_id','leaf','branch','tool','fields','constants','facts'}
    if (not isinstance(body, dict) or set(body) != required or not isinstance(refs, dict)
            or not all(isinstance(body[k], dict) for k in ('fields','constants','facts'))
            or not all(isinstance(k, str) and isinstance(v, str) and v for k,v in refs.items())):
        raise ValueError('SCOPED_FUND_CONTRACT')
    sig = digest(body)
    if (request.get('task_id') != PREFIX + sig[:24] or not request['objective'].startswith(MARKER + sig + '] ')
            or request.get('scenario_id') != body['branch'] or body['tool'] not in TOOLS
            or set(refs) != set(body['fields']) or set(refs) & set(body['constants'])):
        raise ValueError('SCOPED_FUND_CONTRACT')
    # This digest is an integrity check, not authentication. Only the trusted
    # Dispatcher can inject these fields into AgentInput on the production path.
    for arg, key in refs.items():
        if request['consultation_inputs'].get(key) != body['facts'][body['fields'][arg]]:
            raise ValueError('SCOPED_FUND_FACT_MISMATCH')
    args = {arg: {'ref': f'consultation.{key}.value'} for arg, key in refs.items()}
    args.update(deepcopy(body['constants']))
    return [{'name': body['tool'], 'alias': 'scoped_result', 'arguments': args}]

