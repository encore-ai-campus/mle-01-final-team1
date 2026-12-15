"""Deterministic advice for parent Collector. No retries or state mutations here."""
from dataclasses import dataclass
from agent.supervisor.engine.semantic_contracts import AGENTS

@dataclass(frozen=True)
class Action:
    kind: str
    reason: str
    task_id: str
    fields: tuple[str,...]=()

IDENTITY=('task_id','run_id','plan_revision','scenario_id')
CATALOG_SOURCES={'product','policy','catalog','public_evidence'}
USER_SOURCES={'user','input','profile','consultation'}
TRANSIENT_CODES={'TRANSIENT_FAILURE','TIMEOUT','CONNECTION_TIMEOUT','DB_TIMEOUT','HTTP_429','HTTP_503'}
BIND_CODES={'INVALID_SEARCH_INPUT','INVALID_PROFILE_VIEW','INPUT_BINDING_ERROR'}
TERMINAL_CODES={'ACCESS_DENIED','AUTH_FAILURE','BUDGET_EXCEEDED','DEADLINE_EXCEEDED','WORK_BUDGET_RESERVED','AGENT_NOT_REGISTERED'}


# Explicit allowlist: arbitrary exception strings must not become retry permissions.
_NATIVE_CODES={
    'AGENT_ERROR:TimeoutError':'TIMEOUT',
    'AGENT_ERROR:ConnectionError':'TRANSIENT_FAILURE',
    'AGENT_ERROR:BudgetExceeded':'BUDGET_EXCEEDED',
    'AGENT_ERROR:PermissionError':'ACCESS_DENIED',
    'INVALID_AGENT_OUTPUT':'CANDIDATE_CONTRACT_VIOLATION',
}

def normalize_codes(warnings):
    return { _NATIVE_CODES.get(w,w) for w in warnings }


def classify(task,output,*,plan_revision,accepted=False,requested_fields=(),available_fields=(),delivered_fields=(),
             attempts=0,can_work=True,read_only=False):
    """Task/output and delivery manifests must be server-owned; accepted is native Acceptance.

    An action is a policy recommendation, not permission to publish or re-execute.
    Retry/repair/replan must additionally pass the parent's global budgets/validator.
    """
    tid=task.get('task_id','unknown')
    def act(kind,reason,fields=()):
        return Action(kind,reason,tid,tuple(fields))
    if not isinstance(output,dict) or not task.get('run_id') or task.get('agent') not in AGENTS:
        return act('discard','INVALID_RESULT')
    expected={'task_id':tid,'run_id':task.get('run_id'),'plan_revision':plan_revision,'scenario_id':task.get('scenario_id')}
    if any(k not in output or output[k]!=expected[k] for k in IDENTITY):
        return act('discard','STALE_OR_WRONG_RESULT')
    status=output.get('status')
    data=output.get('data')
    warnings=output.get('warnings')
    if status not in {'completed','needs_input','failed'} or not isinstance(data,dict) or not isinstance(warnings,list) or not all(isinstance(x,str) for x in warnings):
        return act('discard','INVALID_ENVELOPE')
    codes=normalize_codes(warnings)
    if status=='completed':
        if not accepted:
            return act('repair' if can_work and attempts<1 else 'finalize_partial','NATIVE_ACCEPTANCE_NOT_PASSED')
        if data.get('partial_calculation') or data.get('outcome')=='partial':
            return act('finalize_partial','PRESERVE_VERIFIED_PARTIAL')
        if data.get('outcome') in {'no_match','unsupported_scope'}:
            return act('finalize_available','NO_MATCH_OR_UNSUPPORTED_SCOPE')
        return act('continue','ACCEPTED_RESULT')
    if not can_work or codes & TERMINAL_CODES:
        return act('finalize_partial','TERMINAL_OR_BUDGET')
    if status=='needs_input':
        needed=output.get('needed_fields') or []
        issues=data.get('missing_requirements') or []
        if not isinstance(needed,list) or not all(isinstance(f,str) for f in needed) or not isinstance(issues,list):
            return act('discard','INVALID_MISSING_CONTRACT')
        sources={}
        for row in issues:
            if isinstance(row,dict) and isinstance(row.get('field'),str) and isinstance(row.get('source'),str):
                sources.setdefault(row['field'],set()).add(row['source'])
        user=[]
        bind=[]
        catalog=[]
        unknown=[]
        for f in dict.fromkeys(needed):
            src=sources.get(f,set())
            if src and src<=CATALOG_SOURCES:
                catalog.append(f)
            elif src and src<=USER_SOURCES and f in requested_fields:
                if f in available_fields or f in delivered_fields:
                    bind.append(f)
                else:
                    user.append(f)
            else:
                unknown.append(f)
        if bind:
            return act('rebind' if attempts<1 else 'finalize_partial','ALREADY_AVAILABLE_OR_DELIVERED',bind)
        if user:
            return act('resolve_context' if attempts<1 else 'finalize_partial','ACTUAL_USER_INPUT_MISSING',user)
        if catalog and not unknown:
            return act('finalize_partial','CATALOG_GAP_NOT_USER_INPUT',catalog)
        return act('replan' if attempts<1 and unknown else 'finalize_partial','UNCLASSIFIED_OR_UNRECOVERABLE_GAP',unknown)
    if codes & BIND_CODES:
        return act('rebind' if attempts<1 else 'finalize_partial','INPUT_BINDING_ERROR')
    if read_only and attempts<1 and codes & TRANSIENT_CODES:
        return act('retry','BOUNDED_TRANSIENT_READ')
    if 'CANDIDATE_CONTRACT_VIOLATION' in codes:
        return act('repair' if attempts<1 else 'finalize_partial','CANDIDATE_CONTRACT_VIOLATION')
    return act('finalize_partial','UNRECOVERABLE_EXECUTION_FAILURE')
