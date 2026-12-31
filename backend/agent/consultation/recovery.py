"""Bounded recovery helpers; never change a DAG edge or authorize a profile write.

This module is deliberately independent of LangGraph, the LLM and the DB. Callers
still enforce the existing current-result, candidate and scenario contracts.
"""
from __future__ import annotations

from copy import deepcopy
import re

from .amounts import DURATION, MONTHLY, nonmonthly_amount, parse_months

# Only these exact scalar inputs can be shared by sibling copies of one template.
# Do not share term, rate, goal, horizon, private record IDs or arbitrary aliases.
SHARED_CANDIDATE_QUESTIONS = {
    # Keep already-issued questions valid across the display label change.
    'monthly_contribution_krw': ('월 납입액 정보를 확인해 주세요.', '월 저축 가능액 정보를 확인해 주세요.'),
    'deposit_principal_krw': ('예치 예정 금액 정보를 확인해 주세요.',),
}
SHARED_CANDIDATE_FIELDS = frozenset(SHARED_CANDIDATE_QUESTIONS)
MATURITY_TOOLS = {'calculate_savings_maturity': 'savings', 'calculate_deposit_maturity': 'deposit'}


def _dict(value):
    return value if isinstance(value, dict) else {}


def _rows(value):
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def task_index(state):
    return {t['task_id']: t for t in _rows(_dict(state.get('execution_plan')).get('tasks'))
            if isinstance(t.get('task_id'), str)}


def family_key(task):
    """Only actual server-expanded sibling tasks, same objective and execution."""
    scope = _dict(task.get('candidate_scope'))
    if (task.get('agent') != 'fund' or not scope or
            task.get('candidate_source_task_id') != scope.get('source_task_id')):
        return None
    keys = ('template_task_id', 'source_task_id', 'source_run_id', 'plan_revision')
    if any(not isinstance(scope.get(k), str) or not scope[k] for k in keys[:3]):
        return None
    if type(scope.get('plan_revision')) is not int or scope['plan_revision'] < 1:
        return None
    if not isinstance(task.get('objective'), str) or not task['objective']:
        return None
    return (*[scope[k] for k in keys], task.get('scenario_id'), task['objective'])


def shared_question_applies(question, task, tasks):
    """Preserve original question identity; allow a single shared scalar in a family.

    Questions with multiple fields or different scenarios must not be broadcast.
    The representative has to remain in the current plan; no cross-plan guessing.
    """
    if question.get('scenario_id') != task.get('scenario_id'):
        return False
    if question.get('target') == task.get('task_id'):
        return True
    fields = question.get('fields')
    if (not isinstance(fields, list) or len(fields) != 1 or fields[0] not in SHARED_CANDIDATE_FIELDS
            or question.get('question') not in SHARED_CANDIDATE_QUESTIONS[fields[0]]):
        return False
    parent = tasks.get(question.get('target'))
    current = family_key(task)
    return bool(parent and current is not None and family_key(parent) == current)


def resolved_answers(state, task):
    tasks = task_index(state)
    return {q['id']: deepcopy(q['answers']) for q in _rows(state.get('pending_input'))
            if q.get('status') == 'resolved' and shared_question_applies(q, task, tasks)
            and isinstance(q.get('id'), str) and isinstance(q.get('answers'), dict)
            and q['answers'] and (q.get('target') == task.get('task_id') or set(q['answers']) == set(q.get('fields') or []))}


def selected_option_period(task, state, *, current_result, candidate_issue):
    """Check selected public option against current completed search and its evidence.

    Used only to classify missing input, never to generate a financial metric.
    """
    scope = _dict(task.get('candidate_scope'))
    plan = _dict(state.get('execution_plan'))
    if family_key(task) is None or scope.get('plan_revision') != plan.get('revision'):
        return None
    parent = task_index(state).get(scope.get('source_task_id'))
    if (not parent or parent.get('task_id') not in (task.get('depends_on') or []) or
            parent.get('agent') != 'product' or parent.get('scenario_id') != task.get('scenario_id') or
            parent.get('status') != 'completed'):
        return None
    out = _dict(state.get('agent_results')).get(parent['task_id'])
    if (not current_result(out, parent, plan['revision']) or out.get('status') != 'completed' or
            out.get('run_id') != scope.get('source_run_id') or candidate_issue(parent, out) is not None):
        return None
    rows = [c for c in _rows(_dict(out.get('data')).get('candidates')) if c.get('candidate_id') == scope.get('candidate_id')]
    if len(rows) != 1:
        return None
    c = rows[0]
    if c.get('product_type') not in ('deposit', 'saving', 'savings', 'installment_savings'):
        return None
    chosen = scope.get('rate_option_id')
    if not isinstance(chosen, str) or not chosen or c.get('selected_rate_option_id') != chosen:
        return None
    options = _rows(_dict(c.get('key_attributes')).get('rate_options'))
    if len(options) != 1 or options[0].get('rate_option_id') != chosen:
        return None
    option = options[0]
    if not c.get('disclosure_id') or c['disclosure_id'] != option.get('disclosure_id'):
        return None
    if c.get('availability') in ('expired', 'upcoming') or _dict(c.get('key_attributes')).get('disclosure_status') in ('expired', 'upcoming'):
        return None
    term = _dict(option.get('term_months'))
    ref = term.get('evidence_ref')
    refs = c.get('evidence_refs') or []
    if (not isinstance(ref, str) or not ref or ref not in refs or ref not in out.get('evidence_refs', []) or
            term.get('unit') != 'month' or type(term.get('value')) not in (int, float)):
        return None
    value = term['value']
    if not 1 <= value <= 600 or value != int(value):
        return None
    return int(value)


def catalog_period_not_user_input(field, output, task, state, *, current_result, candidate_issue):
    # Only exact term of the actual maturity tool. A horizon/goal or unrelated term
    # must not be silently replaced by the rate option.
    if field != 'term_months':
        return False
    issues = [i for i in _rows(_dict(output.get('data')).get('missing_requirements')) if i.get('field') == field]
    if not issues or any(i.get('tool') not in MATURITY_TOOLS for i in issues):
        return False
    return selected_option_period(task, state, current_result=current_result, candidate_issue=candidate_issue) is not None


def blocked_fund_tasks(state):
    """Suggest ONE bounded replan when public-fact failure blocks independent work.

    This is not an optional edge and not permission to retry the failed lookup.
    The planner has to split the work; existing DAG validation stays authoritative.
    """
    tasks = task_index(state)
    found = []
    for task in tasks.values():
        if task.get('agent') != 'fund' or task.get('status') != 'skipped':
            continue
        blockers = [tasks[d] for d in task.get('depends_on', []) if d in tasks and tasks[d].get('status') in ('failed', 'skipped')]
        if not blockers:
            continue
        # A missing recommendation is never a reason to invent a candidate.
        if any(p.get('agent') not in ('product', 'policy') or _dict(p.get('search_spec')).get('mode') != 'facts' for p in blockers):
            continue
        public = True
        for parent in blockers:
            targets = _dict(parent.get('search_spec')).get('targets') or []
            if not targets or any(not isinstance(t, dict) or t.get('kind') not in ('product_id', 'product_name', 'policy_id', 'policy_name') for t in targets):
                public = False
                break
        if public:
            found.append({'task_id': task['task_id'], 'scenario_id': task.get('scenario_id'),
                          'failed_public_facts': [p['task_id'] for p in blockers]})
    return found


# The assigned option is the evidence for these; a model copy is redundant.
OPTION_FIELDS = frozenset({'annual_rate_pct', 'interest_type'})
IDENTITY_FIELDS = frozenset({'candidate_ref', 'rate_option_id', 'kind', 'rate_basis'})



def _candidate_source_texts(request):
    texts = request.get('source_quotes')
    return texts if texts is not None else (request.get('objective', ''), request.get('user_query', ''))


def _candidate_rate_bases(request):
    texts = _candidate_source_texts(request)
    hints = set()
    if any(re.search(r'최(?:고|대)\s*금리', text) for text in texts):
        hints.add('max_rate')
    if any(re.search(r'기본\s*금리|우대\s*(?:없이|빼고|제외)', text) for text in texts):
        hints.add('base_rate')
    return hints



def _stated_maturity_options(request, kind):
    texts = _candidate_source_texts(request)
    options = {}
    if request.get('scenario_id') is None:
        periods = {parse_months(quote) for text in texts for quote in re.findall(DURATION, text)} - {None}
        stated_terms = [match[0] for text in texts for match in re.finditer(
            rf'{DURATION}(?=\s*(?:동안\s*)?(?:넣|예치|맡기|가입|만기|상품|저축|납입|짜리))', text
        )]
        if len(periods) == 1 and stated_terms and parse_months(stated_terms[0]) in periods:
            options['term_months'] = {'quote': stated_terms[0]}
    tax = re.compile(r'(?:이자소득세|세율)(?:은|는|이|가|:)?\s*(\d+(?:\.\d+)?\s*%)(?!\s*(?:또는|혹은|부터|~))')
    quotes = {match[1] for text in texts for match in tax.finditer(text)}
    if len(quotes) == 1 and not any(re.search(r'비과세|면세', text) for text in texts):
        options['tax_rate_pct'] = {'quote': next(iter(quotes))}
    if kind == 'savings':
        from agent.node_agents.fund_agent.runtime.selection import payment_timing_quotes
        # Same reading as a quoted timing, incl. a first payment on the opening day.
        timing = {moment for text in texts for moment in payment_timing_quotes(text)}
        if len(timing) == 1:
            options['contribution_timing'] = next(iter(timing))
    return options


def bind_maturity_candidate(request, candidates, tool_name, arguments):
    """Build the assigned candidate's maturity call from evidence.

    The model decides *that* the assigned candidate's maturity is computed; the
    server supplies what the evidence already fixes: the candidate's selected
    option (rate, term, simple/compound) and this consultation's stated amount.
    Flat arguments are wrapped into candidate_terms when they only restate that
    evidence: identity keys must match the scope, rate/interest copies are dropped
    (the option governs), a restated term is checked by the adapter, and an
    omitted savings payment timing uses the documented month-end assumption.
    Never selects another candidate or invents an amount the user did not state.
    """
    kind = MATURITY_TOOLS.get(tool_name)
    scope = _dict(request.get('candidate_scope'))
    if not kind or not scope or not isinstance(arguments, dict) or not isinstance(candidates, dict) or len(candidates) != 1:
        return arguments, False
    if scope.get('plan_revision') != request.get('plan_revision'):
        return arguments, False
    if not all(isinstance(scope.get(k), str) and scope[k] for k in ('source_task_id', 'source_run_id', 'candidate_id', 'rate_option_id')):
        return arguments, False
    ref = '/'.join(scope[k] for k in ('source_task_id', 'source_run_id', 'candidate_id'))
    entry = _dict(candidates.get(ref))
    c = _dict(entry.get('candidate'))
    if (not entry or entry.get('issue') or entry.get('current_search') is not True or
            entry.get('source_task_id') != scope['source_task_id'] or entry.get('source_run_id') != scope['source_run_id'] or
            c.get('candidate_id') != scope['candidate_id'] or c.get('selected_rate_option_id') != scope['rate_option_id']):
        return arguments, False
    expected_types = {'deposit': {'deposit'}, 'savings': {'saving', 'savings', 'installment_savings'}}
    if c.get('product_type') not in expected_types[kind]:
        return arguments, False
    amount = 'principal_krw' if kind == 'deposit' else 'monthly_contribution_krw'
    allowed = {amount, 'tax_rate_pct', 'compounds_per_year', 'term_months'} | ({'contribution_timing'} if kind == 'savings' else set())
    args = {k: v for k, v in arguments.items() if v is not None}
    canonical = set(args) == {'candidate_terms'}
    selectors = []
    if 'candidate_terms' in args:
        nested = args.pop('candidate_terms')
        if not isinstance(nested, dict):
            return arguments, False
        selectors.append(nested)
    for key in OPTION_FIELDS | {'term_months'}:
        value = args.get(key)
        if isinstance(value, dict) and set(value) == {'candidate_terms'}:
            if not isinstance(value['candidate_terms'], dict):
                return arguments, False
            selectors.append(value['candidate_terms'])
            del args[key]
    # A plan may repeat the same selector under several fields. Bind it once;
    # conflicting selections and inputs must still fail validation.
    for selector in selectors:
        if set(selector) - (IDENTITY_FIELDS | allowed):
            return arguments, False
        for key, value in selector.items():
            if value is None:
                continue
            if key in args and args[key] != value:
                return arguments, False
            args[key] = value
    identity = {k: args.pop(k) for k in list(args) if k in IDENTITY_FIELDS}
    if (identity.get('candidate_ref', ref) != ref or identity.get('rate_option_id', scope['rate_option_id']) != scope['rate_option_id']
            or identity.get('kind', kind) != kind or identity.get('rate_basis', 'base_rate') not in ('base_rate', 'max_rate')):
        return arguments, False
    for k in OPTION_FIELDS:
        args.pop(k, None)
    if set(args) - allowed:
        return arguments, False
    requested_bases = _candidate_rate_bases(request)
    requested_basis = next(iter(requested_bases)) if len(requested_bases) == 1 else None
    rate_basis = requested_basis or identity.get('rate_basis', 'base_rate')
    explicit_options = _stated_maturity_options(request, kind)
    # A canonical selector already goes through the ordinary adapter. Repair
    # it only when the request adds or contradicts one of its conditions.
    if (canonical and rate_basis == identity.get('rate_basis', 'base_rate')
            and all(args.get(key) == value for key, value in explicit_options.items())):
        return arguments, False
    args.update(explicit_options)
    if amount not in args:
        from agent.consultation.clarification import valid_fact
        from agent.node_agents.fund_agent.runtime.core import stated_key
        from agent.node_agents.fund_agent.tools.deposits import DepositInput, SavingsInput
        # The amount the user stated under the field's declared meaning (deposit: 예치 예정 금액).
        source = stated_key(DepositInput if kind == 'deposit' else SavingsInput, amount)
        known = _dict(request.get('consultation_inputs'))
        # A goal candidate's derived tranche is accepted here only for savings.
        if not valid_fact(source, known.get(source), known, goal_allocation=kind == 'savings'):
            return arguments, False
        args[amount] = {'ref': f'consultation.{source}.value'}
    if kind == 'savings' and args.get('contribution_timing', 'end') not in ('beginning', 'end'):
        return arguments, False
    return {'candidate_terms': {'candidate_ref': ref, 'kind': kind, 'rate_option_id': scope['rate_option_id'],
                                'rate_basis': rate_basis, **deepcopy(args)}}, True


SAVINGS_TYPES = frozenset({'saving', 'savings', 'installment_savings'})


def candidate_maturity_call(request, candidates):
    """The whole input of a savings/deposit candidate task is evidence: the
    assigned disclosure option (rate, term, interest type) and the amount the
    user stated. The server builds that one call itself; no model choice is
    needed. Returns None when the evidence is not complete (e.g. a loan, or no
    stated amount), so the caller keeps its model-driven path.
    """
    if not request.get('candidate_scope') or not isinstance(candidates, dict) or len(candidates) != 1:
        return None
    ptype = _dict(_dict(next(iter(candidates.values()))).get('candidate')).get('product_type')
    tool = ('calculate_savings_maturity' if ptype in SAVINGS_TYPES else
            'calculate_deposit_maturity' if ptype == 'deposit' else None)
    if tool is None:
        return None
    texts = _candidate_source_texts(request)
    # Defer when the question requests choices or tax/period conditions that
    # the evidence alone may not be sufficient to encode.
    if len(_candidate_rate_bases(request)) > 1 or any(
            re.search(r'세후|세율|이자소득세|비과세|(?:매달|매월|월)\s*(?:초|말|첫날|마지막)|분기복리|반기복리|연복리', text)
            for text in texts):
        return None
    from agent.consultation.clarification import valid_fact
    known = _dict(request.get('consultation_inputs'))
    # The stated term is checked against the option (a mismatch is a disclosure gap).
    args = {'term_months': {'ref': 'consultation.term_months.value'}} if valid_fact('term_months', known.get('term_months'), known) else {}
    call, bound = bind_maturity_candidate(request, candidates, tool, args)
    if not bound:
        return None
    calls = [{'name': tool, 'alias': 'maturity', 'arguments': call}]
    if not _candidate_rate_bases(request) and _ranked_by_max_rate(request, candidates):
        # 최고금리 순으로 고른 후보는 기본금리 기준과 우대조건을 모두 채웠을 때의
        # 만기액을 함께 계산한다. 두 금리가 같으면 같은 계산이라 한 번만 한다.
        maximum = deepcopy(call)
        maximum['candidate_terms']['rate_basis'] = 'max_rate'
        calls.append({'name': tool, 'alias': 'maturity_max_rate', 'arguments': maximum})
    return calls


def _rate_value(option, field):
    value = _dict(option.get(field)).get('value') if isinstance(option.get(field), dict) else option.get(field)
    return value if type(value) in (int, float) else None


def _ranked_by_max_rate(request, candidates):
    """The candidate was chosen by a requested max-rate order and its selected
    option has a different (higher) disclosed max rate than its base rate."""
    from agent.contracts.search_spec import requested_rate_sort
    ref, entry = next(iter(candidates.items()))
    upstream = _dict(request.get('upstream_results')).get(str(ref).split('/', 1)[0])
    if requested_rate_sort(_dict(_dict(upstream).get('data'))) != {'field': 'max_rate', 'direction': 'desc'}:
        return False
    candidate = _dict(_dict(entry).get('candidate'))
    option = next((o for o in _rows(_dict(candidate.get('key_attributes')).get('rate_options'))
                   if isinstance(o, dict) and o.get('rate_option_id') == candidate.get('selected_rate_option_id')), None)
    base, top = (_rate_value(option, f) for f in ('base_rate', 'max_rate')) if option else (None, None)
    return base is not None and top is not None and top != base


_PRODUCT_CALCULATION_TASK = re.compile(r'((?:[a-z0-9_]+__)?)product_calculation_(\d{1,2})')
_PRODUCT_CALCULATION_OBJECTIVE = '계산 대상 금액 '
# Conditions the disclosed option alone cannot settle: tax, another compounding
# period, a preferential/maximum rate, a comparison or an existing contract.
_FACT_MATURITY_DEFER = re.compile(
    r'세후|세율|세금|이자소득세|비과세|분기복리|반기복리|연복리|최(?:고|대)\s*금리|우대\s*(?:금리|조건|적용|받)'
    r'|비교|각각|갈아타|해지|중도|가입했|가입한|가입\s*중')
_STATED_RATE = re.compile(r'(?<![\d.])(\d{1,2}(?:\.\d{1,3})?)\s*%')


def _reported(row, parser):
    """A value the user stated in this consultation: its own quote parses to it."""
    row = _dict(row)
    return (row.get('source') == 'user_reported' and bool(row.get('source_turn_id'))
            and isinstance(row.get('quote'), str) and bool(row['quote']) and type(row.get('value')) is int
            and parser(row['quote']) == row['value'])


def product_fact_maturity_call(request, facts):
    """The product_based_calculation Fund task over a facts lookup of one named product.

    Its whole input is evidence: the product's single disclosed option for the stated
    term (base rate, term, simple/compound) and the amount, term and payment timing the
    user stated. The server builds the one maturity call itself; numbers still go
    through ToolManager quotes and the option binding. Returns None whenever any
    condition is not unique or not verified, so the caller keeps its model path.
    """
    from decimal import Decimal, InvalidOperation
    from .amounts import parse_money
    if request.get('candidate_scope') or request.get('scenario_id') is not None or not isinstance(facts, dict):
        return None
    task = _PRODUCT_CALCULATION_TASK.fullmatch(str(request.get('task_id') or ''))
    if not task or not str(request.get('objective') or '').startswith(_PRODUCT_CALCULATION_OBJECTIVE):
        return None
    lookup_id = f'{task[1]}calculation_product_{task[2]}'
    upstream = _dict(request.get('upstream_results'))
    lookup = _dict(upstream.get(lookup_id))
    if (set(upstream) != {lookup_id} or lookup.get('task_id') != lookup_id or lookup.get('status') != 'completed'
            or lookup.get('plan_revision') != request.get('plan_revision') or not lookup.get('run_id')):
        return None
    entries = {ref: e for ref, e in facts.items() if _dict(e).get('source_task_id') == lookup_id}
    if len(entries) != len(facts) or any(e.get('source_run_id') != lookup['run_id'] for e in entries.values()):
        return None
    products = {(_dict(e['fact'].get('entity_ref')).get('kind'), _dict(e['fact'].get('entity_ref')).get('id'))
                for e in entries.values()}
    rate_facts = [(ref, e) for ref, e in entries.items() if e['fact'].get('field') == 'rate_options']
    if len(products) != 1 or len(rate_facts) != 1:
        return None
    fact_ref, entry = rate_facts[0]
    fact = entry['fact']
    product_kind, product_id = next(iter(products))
    kind = next((k for k, prefix in (('savings', 'fss:saving:'), ('deposit', 'fss:deposit:'))
                 if isinstance(product_id, str) and product_id.startswith(prefix)), None)
    if (product_kind != 'product_id' or kind is None or fact.get('status') != 'verified'
            or fact.get('source_kind') != 'catalog' or not isinstance(fact.get('value'), list)):
        return None

    texts = request.get('source_quotes') or (request.get('user_query') or '',)
    if not all(isinstance(text, str) for text in texts) or any(_FACT_MATURITY_DEFER.search(text) for text in texts):
        return None
    known = _dict(request.get('consultation_inputs'))
    if not _reported(known.get('term_months'), parse_months):
        return None
    term = known['term_months']
    own = 'monthly_contribution_krw' if kind == 'savings' else 'deposit_principal_krw'
    rows = {key: known[key] for key in (own, 'calculation_amount_krw') if key in known}
    if not rows or not all(_reported(row, parse_money) for row in rows.values()) or len({r['value'] for r in rows.values()}) != 1:
        return None
    amount = rows.get(own) or rows['calculation_amount_krw']
    if any(nonmonthly_amount(text, amount['quote']) for text in texts):
        return None
    quoted = re.escape(amount['quote'])
    monthly = any(re.search(rf'{MONTHLY}\s*{quoted}|{quoted}\s*(?:씩\s*)?(?:매월|매달|한\s*달에)', text) for text in texts)
    if not monthly and any(re.search(rf'{quoted}\s*씩', text) for text in texts) and own not in rows:
        return None
    if own not in rows and monthly != (kind == 'savings'):
        return None

    options = [o for o in fact['value'] if isinstance(o, dict)
               and _dict(o.get('term_months')).get('value') == term['value']]
    if len(options) != 1 or not isinstance(options[0].get('rate_option_id'), str):
        return None
    option = options[0]
    method = {'단리': 'simple', 'S': 'simple', '복리': 'compound', 'M': 'compound'}.get(
        option.get('rate_type', option.get('rate_type_code')))
    base = _dict(option.get('base_rate')).get('value')
    if method is None or type(base) not in (int, float):
        return None
    try:
        stated_rates = {Decimal(x) for text in texts for x in _STATED_RATE.findall(text)}
        disclosed = Decimal(str(base))
    except InvalidOperation:
        return None
    # A different stated rate is the user's own assumption, not this disclosure.
    if stated_rates - {disclosed}:
        return None
    from agent.node_agents.fund_agent.runtime.selection import payment_timing_quotes, stated_interest_methods
    if {m for text in texts for m in stated_interest_methods(text)} - {method}:
        return None
    terms = {'fact_ref': fact_ref, 'kind': kind, 'rate_option_id': option['rate_option_id'],
             ('monthly_contribution_krw' if kind == 'savings' else 'principal_krw'): {'quote': amount['quote']},
             'term_months': {'quote': term['quote']}}
    if kind == 'savings':
        timings = {moment: quote for text in texts for moment, quote in payment_timing_quotes(text).items()}
        if len(timings) > 1:
            return None
        if timings:
            terms['contribution_timing'] = {'quote': next(iter(timings.values()))}
    tool = 'calculate_savings_maturity' if kind == 'savings' else 'calculate_deposit_maturity'
    return [{'name': tool, 'alias': 'product_maturity', 'arguments': {'fact_option_terms': terms}}]


# Narrow machine-token validation for dev-only diagnostics. Never export free text,
# input values, queries, raw exception messages, profile records or credentials.
_CODE = re.compile(r'^[A-Z][A-Z_]{2,63}$')
_FIELD = re.compile(r'^[a-z][a-z_]{0,63}(?:\.[a-z][a-z_]{0,63}){0,3}$')
_TASK_ID = re.compile(r'^[A-Za-z0-9_:-]{1,80}$')
_EXCEPTION = re.compile(r'^[A-Za-z]{1,60}(?:Error|Exception|Exceeded)$')
_REASONS = frozenset({'missing_or_duplicate_current_result', 'candidate_contract_violation', 'adapter_prepare_failed',
                      'agent_execution_failed', 'dependency_unavailable', 'agent_not_registered', 'dependency_not_ready',
                      'no_callable_task_in_wave', 'stage_not_implemented', 'execution_blocked', 'review_rejected', 'no_draft'})


def diagnostic_code(value):
    if not isinstance(value, str) or len(value) > 100:
        return None
    if value in _REASONS or _CODE.fullmatch(value) or _EXCEPTION.fullmatch(value):
        return value
    for prefix in ('ADAPTER_PREPARE_ERROR:', 'AGENT_ERROR:'):
        if value.startswith(prefix) and _EXCEPTION.fullmatch(value[len(prefix):]):
            return value
    return None


def diagnostic_field(value):
    return value if isinstance(value, str) and _FIELD.fullmatch(value) else None


def missing_diagnostics(output):
    return [{k: v for k, v in row.items() if v is not None} for item in _rows(_dict(output.get('data')).get('missing_requirements'))[:24]
            if (row := {'field': diagnostic_field(item.get('field')), 'source': item.get('source') if item.get('source') in ('input','profile','product','policy','supervisor') else None,
                        'tool': diagnostic_field(item.get('tool'))}) and any(v is not None for v in row.values())]


def task_diagnostics(output, record):
    warnings = output.get('warnings')
    fields = output.get('needed_fields')
    codes = [diagnostic_code(w) for w in warnings if isinstance(w, str)] if isinstance(warnings, list) else []
    out = {'reason_code': diagnostic_code(record.get('reason')), 'warning_codes': list(dict.fromkeys(c for c in codes if c))[:16],
           'needed_fields': list(dict.fromkeys(f for x in (fields if isinstance(fields, list) else []) if (f := diagnostic_field(x))))[:24],
           'missing_requirements': missing_diagnostics(output)}
    unbound = _dict(_dict(output.get('data')).get('call_diagnostics')).get('unbound_argument_keys')
    if isinstance(unbound, list):
        out['unbound_argument_keys'] = [f for x in unbound[:24] if (f := diagnostic_field(x))]
    marker = _dict(_dict(output.get('data')).get('partial_calculation'))
    if marker.get('scope') == 'terminal_display_only':
        out['partial_calculation'] = {'original_status': marker.get('original_status') if marker.get('original_status') in ('failed','needs_input') else 'unknown',
            'completed_count': min(32,len(marker.get('completed_aliases',[]))) if isinstance(marker.get('completed_aliases'),list) else 0,
            'omitted_count': min(32,len(_rows(marker.get('omitted_aliases'))))}
    return {k: v for k, v in out.items() if v not in (None, [], {})}


_TRANSITION = re.compile(r'^(?:[a-z_]+|None|new:[a-z_]+)(?:→[a-z_]+(?: \(rerun\))?)?$')
_REVIEW = re.compile(r'^[a-z_]+(?: \(\d{1,3} issues\))?$')


def delta_diagnostics(delta):
    """Re-validate a node's state delta (agent.graph.state_delta) token by token."""
    d = _dict(delta)
    _list = lambda v: v if isinstance(v, list) else []
    out = {}
    writes = [f for x in _list(d.get('writes')) if (f := diagnostic_field(x))]
    if writes:
        out['writes'] = writes[:24]
    for key in ('phase', 'plan_revision'):
        if isinstance(d.get(key), str) and re.fullmatch(r'^[A-Za-z0-9_]+→[A-Za-z0-9_]+$', d[key]):
            out[key] = d[key]
    tasks = {t: v for t, v in list(_dict(d.get('tasks')).items())[:24]
             if isinstance(t, str) and _TASK_ID.fullmatch(t) and isinstance(v, str) and _TRANSITION.fullmatch(v)}
    if tasks:
        out['tasks'] = tasks
    results = {}
    for t, r in list(_dict(d.get('results')).items())[:24]:
        r = _dict(r)
        if isinstance(t, str) and _TASK_ID.fullmatch(t) and diagnostic_field(r.get('status')):
            row = {'status': r['status'], 'codes': [c for x in _list(r.get('codes')) if (c := diagnostic_code(x))],
                   'needed_fields': [f for x in _list(r.get('needed_fields')) if (f := diagnostic_field(x))],
                   'missing_sources': [f for x in _list(r.get('missing_sources')) if (f := diagnostic_field(x))]}
            results[t] = {k: v for k, v in row.items() if v}
    if results:
        out['results'] = results
    reviews = {t: {k: v for k, v in _dict(r).items() if k in ('acceptance',) and isinstance(v, str) and _REVIEW.fullmatch(v)}
               for t, r in list(_dict(d.get('reviews')).items())[:24] if isinstance(t, str) and _TASK_ID.fullmatch(t)}
    if any(reviews.values()):
        out['reviews'] = {t: v for t, v in reviews.items() if v}
    pending = _dict(d.get('pending_input'))
    if 'count' in pending and type(pending['count']) is int:
        out['pending_input'] = {'count': min(pending['count'], 32), 'fields': [f for x in _list(pending.get('fields')) if (f := diagnostic_field(x))][:24]}
    return out


def execution_diagnostics(state):
    """Structured, bounded projection for evaluation logs only."""
    report = _dict(state.get('workflow_report'))
    result = {'plan_revision': _dict(state.get('execution_plan')).get('revision'), 'stages': []}
    stages = report.get('stages') if isinstance(report.get('stages'), list) else []
    deltas = {d.get('index'): d for d in _rows(report.get('stage_deltas')) if type(d.get('index')) is int}
    for i, stage in list(enumerate(stages))[-80:]:
        stage = _dict(stage)
        result['stages'].append({k: v for k, v in {'stage': diagnostic_field(stage.get('stage')),
            'status': diagnostic_field(stage.get('status')), 'reason_code': diagnostic_code(stage.get('reason')),
            'delta': delta_diagnostics(deltas.get(i))}.items() if v})
    coverage = _dict(report.get('objective_coverage'))
    if coverage.get('status') in ('covered','partial','not_applicable'):
        result['objective_coverage'] = {'status': coverage['status'], **{k: coverage[k] for k in ('verified_task_count','unresolved_task_count') if type(coverage.get(k)) is int and 0 <= coverage[k] <= 100}}
    # Why each replan happened: the triggering tasks as they were then (codes only).
    replans = []
    for r in _rows(report.get('replans'))[-4:]:
        tasks = {tid: {k: v for k, v in _dict(d).items() if k in ('status', 'reason_code', 'warning_codes', 'needed_fields', 'missing_requirements', 'unbound_argument_keys')}
                 for tid, d in list(_dict(r.get('diagnostics')).items())[:12] if isinstance(tid, str) and _TASK_ID.fullmatch(tid)}
        blocked = r.get('blocked_fund_tasks')
        replans.append({'reason_code': diagnostic_code(r.get('reason')), 'plan_revision': r.get('plan_revision') if type(r.get('plan_revision')) is int else None,
                        'tasks': tasks, 'blocked_fund_task_count': len(blocked) if isinstance(blocked, list) else 0})
    if replans:
        result['replans'] = replans
    for key in ('supervisor_error', 'supervisor_error_code'):
        code = diagnostic_code(report.get(key))
        if code:
            result[key] = code
    gate = _dict(report.get('template_gate'))
    if gate.get('decision') in ('direct', 'guided') and diagnostic_field(gate.get('template_id')):
        result['template_gate'] = {'template_id': gate['template_id'], 'decision': gate['decision'],
                                   **({'reason': code} if (code := diagnostic_code(gate.get('reason'))) else {})}
    intake = [s for s in _rows(_dict(report.get('contract_intake')).get('statuses'))[:4]
              if all(diagnostic_field(s.get(k)) for k in ('kind', 'profile', 'catalog'))]
    if intake:
        result['contract_intake'] = [{k: s[k] for k in ('kind', 'profile', 'catalog')} for s in intake]
    if isinstance(report.get('supervisor_error_detail'), str):
        result['supervisor_error_detail'] = report['supervisor_error_detail'][:200]
    for key in ('composition', 'fallback'):
        code = diagnostic_code(_dict(report.get(key)).get('code'))
        if code:
            result[key + '_code'] = code
    return result
