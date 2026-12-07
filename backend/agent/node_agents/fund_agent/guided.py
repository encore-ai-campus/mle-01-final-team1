"""Guided Fund: one candidate, one independent task, no extra LLM call."""
from agent.graph.execution_policy import current_budget
from .runtime.agent import run_calculations, _envelope_error
from .runtime.tool_manager import ToolManager
from .runtime.core import Blocked
from .inputs.search_adapter import normalize_product
from .inputs.adapters import DEFAULT_COMPOUNDS_PER_YEAR, DEFAULT_CONTRIBUTION_TIMING


def _ref(key):
    return {'ref': f'consultation.{key}.value'}


def _base(savings):
    if savings:
        return {'name': 'calculate_savings_principal', 'arguments': {
            'monthly_contribution_krw': _ref('monthly_contribution_krw'),
            'term_months': _ref('term_months')}, 'alias': 'principal'}
    return {'name': 'calculate_deposit_allocation', 'arguments': {
        'deposit_total_krw': _ref('deposit_total_krw'),
        'emergency_reserve_krw': _ref('emergency_reserve_krw')}, 'alias': 'allocation'}


def _candidate_call(ref, entry, savings):
    c = entry.get('candidate') or {}
    option = c.get('selected_rate_option_id')
    if not option:
        raise Blocked(['rate_option_id'], '선택된 금리 옵션이 확인되지 않았습니다.', source='product')
    normalized = normalize_product(entry, option, 'base_rate') if entry.get('current_search') else entry
    row = normalized['candidate']
    options = row.get('rate_options') or (row.get('key_attributes') or {}).get('rate_options') or []
    selected = [o for o in options if o.get('rate_option_id') == option]
    if len(selected) != 1:
        raise Blocked(['rate_option_id'], '금리 옵션을 확인할 수 없습니다.', source='product')
    opt = selected[0]
    terms = {'candidate_ref': ref, 'kind': 'savings' if savings else 'deposit',
             'rate_option_id': option, 'rate_basis': 'base_rate'}
    # Preserve v36's documented assumptions only when the source is missing.
    if opt.get('rate_type', opt.get('rate_type_code')) in ('복리', 'M', 'compound') and opt.get('compounds_per_year') is None:
        terms['compounds_per_year'] = DEFAULT_COMPOUNDS_PER_YEAR
    terms['tax_rate_pct'] = 15.4
    if savings:
        terms.update(monthly_contribution_krw=_ref('monthly_contribution_krw'), contribution_timing=DEFAULT_CONTRIBUTION_TIMING)
    else:
        terms['principal_krw'] = {'ref': 'result.allocation.principal_krw'}
    return {'name': 'calculate_savings_maturity' if savings else 'calculate_deposit_maturity',
            'arguments': {'candidate_terms': terms}, 'alias': 'interest'}


def run_guided(request, savings):
    base = _base(savings)
    if request['task_id'] == 'guided_principal':
        return run_calculations(request, [base])
    # Dispatcher has already selected exactly one candidate. Never loop over
    # or choose among multiple alternatives here, including on retries.
    scope = request.get('candidate_scope') or {}
    try:
        manager = ToolManager(request)
        ref = f"{scope['source_task_id']}/{scope['source_run_id']}/{scope['candidate_id']}"
        if (scope.get('template_task_id') != 'guided_interest' or scope.get('plan_revision') != request['plan_revision']
                or len(manager.candidates) != 1 or ref not in manager.candidates
                or manager.candidates[ref]['candidate'].get('selected_rate_option_id') != scope.get('rate_option_id')):
            raise ValueError('CANDIDATE_SCOPE_MISMATCH')
        call = _candidate_call(ref, manager.candidates[ref], savings)
        # Only two documented constants above are trusted. Product terms still
        # resolve through validated references; all results replay independently.
        out = run_calculations(request, [call] if savings else [base, call], trusted=True)
        if out.get('status') != 'completed':
            # These candidate-specific product-data failures are not a user
            # clarification and must not block siblings or trigger a global retry.
            # Keep original error envelope/data for debugging, but no adoption.
            out['status'] = 'failed'
            out['needed_fields'] = []
            out['warnings'] = list(dict.fromkeys([*out.get('warnings', []), '배정된 후보의 계산 조건을 확인하지 못했습니다. 다른 후보의 독립 결과는 유지됩니다.']))
        return out
    except (Blocked, ValueError, TypeError, KeyError):
        return _envelope_error(request, 'failed', '배정된 후보의 금리 옵션 또는 계산 조건을 확인하지 못했습니다.')


def wrap_guided(original):
    def invoke(request, config):
        budget = current_budget(); route = budget.route if budget else ''
        if route not in ('guided_savings', 'guided_deposit') or request.get('scenario_id') is not None:
            return original(request, config)
        tid = request.get('task_id')
        scope = request.get('candidate_scope') or {}
        if tid == 'guided_principal' or scope.get('template_task_id') == 'guided_interest':
            return run_guided(request, route == 'guided_savings')
        if tid == 'guided_interest':
            # A template must never reach a worker as a multi-candidate task.
            return _envelope_error(request, 'failed', '후보별 분석 작업이 아직 분리되지 않았습니다.')
        return original(request, config)
    return invoke
