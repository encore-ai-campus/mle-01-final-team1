"""Conservative shared monthly-budget consistency check over accepted references.

This is not a financial planner. Only a literal, unambiguous shared budget and
simultaneously requested, individually supported recurring amounts are compared.
Unrecognized phrasing, alternative branches and insufficient proof abstain.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
import re
import unicodedata

from .context import obj, rows
from .contracts import MAX_FINDINGS, MAX_REFS_PER_FINDING, validate_review

# Do not turn arbitrary amounts or existing balances into monthly commitments.
_NUMBER = r'(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]{1,12})(?:\.[0-9]{1,4})?'
_MONEY = rf'(?P<number>{_NUMBER})\s*(?P<scale>억|만|천)?\s*원'
_MONTH = r'(?:매월|매달|월)\s*'
_CAP_LABEL = rf'{_MONTH}(?:총\s*)?(?:가용\s*(?:예산|자금)|저축\s*(?:여력|가능\s*금액)|여유\s*(?:자금|예산)|예산)'
_CAP = re.compile(
    rf'{_CAP_LABEL}\s*(?:은|는|이|가|:|=)\s*{_MONEY}'
    r'\s*(?:이야|이에요|예요|입니다|이다|임)?')
_AMOUNT = re.compile(_MONEY)
_TYPED_CAP = re.compile(rf'(?P<number>{_NUMBER})\s*KRW/month')
_SCOPE_CONFLICT = re.compile(r'비교|대안|대신|별도|별개|따로|시나리오|먼저|나중|이후|이전|부터|기존|이미|의무')
_MONTHLY_AMOUNT = re.compile(rf'(?<![\w]){_MONTH}{_MONEY}')
_SENTENCE = re.compile(r'\.(?![0-9])|[!?。！？;\n]')
_CLAUSE = re.compile(r'(?<![0-9]),|,(?![0-9])|\s+(?:그리고|및)\s+|(?:하고|하며)\s+')
_SIMULTANEOUS = re.compile(r'(?:동시에|같은\s*달에|함께)\s*(?:넣|납입|저축|적립|배분|상환|실행|진행)')
# Once a simultaneous action is identified, require a direct request for its
# feasibility. Reject unparsed qualifications or instructions after the verb.
_FEASIBILITY = re.compile(
    r'(?:동시에|같은\s*달에|함께)\s*'
    r'(?:넣(?:는|을)|(?:납입|저축|적립|배분|상환|실행|진행)(?:하는|할))\s*'
    r'(?:(?:계획|방안)(?:이|은|는|도)?\s*)?'
    r'(?:가능(?:할까(?:요)?|한가(?:요)?|한지|해(?:요)?|합니까|한지\s*알려줘)|'
    r'수\s*있(?:을까(?:요)?|는가(?:요)?|나요|는지|는지\s*알려줘))')
_DESTINATION = re.compile(r'.{2,80}(?:에는|에게|으로|에|로)')
# Missing scope is not proof of common scope. Defer to the usual semantic review
# on alternatives, separate budgets, timing, income changes or conditional plans.
_AMBIGUOUS = re.compile(
    r'비교|대안|대신|또는|혹은|아니면|둘\s*중|각각의\s*경우|시나리오|'
    r'별도|별개|따로|먼저|나중|이후|이전|부터|개월|[0-9]\s*년|'
    r'기존|이미|의무|고정\s*지출|추가\s*수입|보너스|지원금|'
    r'일시|일회|연간|연말|월말|월초|이상|이하|미만|초과|'
    r'않|아니|없|제외|말고|줄이|낮추|일부|절반|정도|대략|최대|최소|~|～|[0-9]\s*[-–]\s*[0-9]')
_SAVING = re.compile(r'적금|저축|적립')
_DEBT = re.compile(r'상환')
_GENERIC_LABELS = {'적금', '저축', '적립', '상환', '대출상환', '원금상환', '대출원금상환'}
_SAVINGS_INPUT_TOOLS = {'calculate_savings_principal', 'calculate_savings_maturity'}


def _won(match):
    try:
        value = Decimal(match['number'].replace(',', '')) * {
            None: 1, '천': 1000, '만': 10000, '억': 100000000}[match['scale']]
    except (InvalidOperation, KeyError):
        return None
    return int(value) if 0 <= value <= 10**15 and value == value.to_integral_value() else None


def _integer(value):
    if type(value) not in (int, float):
        return None
    try:
        n = Decimal(str(value))
    except InvalidOperation:
        return None
    return int(n) if n.is_finite() and 0 <= n <= 10**15 and n == n.to_integral_value() else None


def _kind(value):
    saving, debt = bool(_SAVING.search(value)), bool(_DEBT.search(value))
    return 'saving' if saving and not debt else 'debt' if debt and not saving else None


def _label(value):
    value = unicodedata.normalize('NFKC', value).strip()
    value = re.sub(r'(?:으로|에게|에는|에|로|은|는|을|를|이|가)$', '', value).strip()
    return re.sub(r'\s+', '', value).casefold()


def _request(question):
    """Two explicit clauses: shared cap, then one enumerated concurrent plan.

    No linguistic inference from missing information, or arbitrary numeral
    extraction. This intentionally abstains on free-form/ambiguous requests.
    """
    if not isinstance(question, str) or len(question) > 16000 or _AMBIGUOUS.search(question):
        return None
    statements = [s.strip() for s in _SENTENCE.split(question) if s.strip()]
    if len(statements) != 2:
        return None
    cap = _CAP.fullmatch(statements[0])
    if cap is None:
        return None
    budget = _won(cap)
    if budget is None:
        return None
    plan = statements[1]
    signals = list(_SIMULTANEOUS.finditer(plan))
    if len(signals) != 1 or not 6 <= len(plan) <= 240:
        return None
    # No unbound amounts following the concurrency phrase.
    signal = signals[0]
    if not _FEASIBILITY.fullmatch(plan[signal.start():].strip()):
        return None
    clauses = [c.strip() for c in _CLAUSE.split(plan[:signal.start()]) if c.strip()]
    if not 2 <= len(clauses) <= MAX_REFS_PER_FINDING:
        return None
    allocations = []
    for clause in clauses:
        amounts = list(_MONTHLY_AMOUNT.finditer(clause))
        if len(amounts) != 1 or len(list(_AMOUNT.finditer(clause))) != 1:
            return None
        match = amounts[0]
        amount = _won(match)
        # The label must identify a spending purpose, not an interest rate,
        # required amount, account balance, or unbound numeric comparison.
        before, after = clause[:match.start()].strip(), clause[match.end():].strip()
        if before and _DESTINATION.fullmatch(before) and after in ('', '을', '를'):
            label = before
        elif not before and (m := re.fullmatch(r'(?:을|를)\s*(.+)', after)) and _DESTINATION.fullmatch(m[1]):
            label = m[1]
        else:
            return None
        kind = _kind(label)
        if kind is None or amount is None or amount <= 0:
            return None
        allocations.append((kind, amount, _label(label)))
    if len({(kind, label) for kind, _, label in allocations}) != len(allocations):
        return None
    # Same-kind requests must have independently identified targets, not two
    # phrasings of the same generic contribution.
    for kind, _, label in allocations:
        if sum(a[0] == kind for a in allocations) > 1:
            if label in _GENERIC_LABELS or any(
                    other != label and (other in label or label in other)
                    for k, _, other in allocations if k == kind):
                return None
    return budget, allocations, plan


def _allocation_refs(state, resolved, task, references):
    """Return one supported recurring amount per independent accepted task.

    Use native M output fields or a single verified savings calculation's
    already-bound input. Never use first/last-month loan payments, required or
    maximum contributions, existing profile expenses, or raw schedules as if
    they were recurring new commitments.
    """
    tid = task['task_id']
    accepted = obj(resolved.accepted.get(tid))
    review = obj(obj(state.get('review_results')).get(tid))
    run = task.get('run_id')
    if (not isinstance(run, str) or not run or accepted.get('task_id') != tid
            or review.get('target_run_id') != run or obj(review.get('acceptance')).get('status') != 'passed'
            or accepted.get('run_id') != run or accepted.get('scenario_id') is not None
            or accepted.get('plan_revision') != state['execution_plan']['revision']
            or accepted.get('status') != 'completed'):
        return None
    candidates, aliases = [], set()
    for ref in references:
        if ref['task_id'] != tid or ref['kind'] != 'M':
            continue
        item = obj(resolved.items.get(ref['ref']))
        payload, internal = obj(item.get('payload')), obj(item.get('internal'))
        if (payload.get('source_task_id') != tid or payload.get('source_run_id') != task.get('run_id')
                or payload.get('plan_revision') != accepted['plan_revision']
                or payload.get('scenario_id') is not None):
            return None
        if any(k in payload and payload[k] != ref.get(k)
               for k in ('name', 'value', 'unit', 'value_kind')):
            return None
        if (ref.get('candidate_key') or ref.get('calculation_candidate_keys')
                or payload.get('candidate_id') or payload.get('candidate_ref') or payload.get('candidate_refs')):
            return None
        alias = internal.get('alias') or payload.get('calculation_alias')
        if alias:
            aliases.add(alias)
        if ref.get('value_kind') not in ('planned', 'estimated') or ref.get('feasible') is False:
            continue
        name, kind, value = ref.get('name'), None, None
        if ref.get('unit') == 'KRW/month':
            if name == 'monthly_contribution_krw':
                kind, value = 'saving', _integer(ref.get('value'))
            elif name == 'monthly_debt_payment_krw' and ref.get('value_kind') == 'planned':
                kind, value = 'debt', _integer(ref.get('value'))
        if kind is None and internal.get('tool') in _SAVINGS_INPUT_TOOLS and alias:
            # Resolver already binds these inputs to a surviving verified M.
            kind, value = 'saving', _integer(obj(internal.get('inputs')).get('monthly_contribution_krw'))
        if kind is not None:
            if value is None:
                return None
            candidates.append((kind, value, ref['ref'], name == 'monthly_contribution_krw'))
    if len(aliases) > 1 or not candidates or len({(k, v) for k, v, _, _ in candidates}) != 1:
        return None
    # Prefer the direct recurring metric rather than a derived maturity amount.
    kind, value, key, _ = next((c for c in candidates if c[3]), candidates[0])
    return kind, value, key


def budget_finding(state, resolved, projection):
    """One validated advisory if independently supported concurrent sums exceed cap."""
    question = projection.get('question')
    if (projection.get('original_question', question) != question or projection.get('scenarios')
            or projection.get('comparison_status') != 'not_requested'
            or projection.get('scope_signals') or projection.get('coverage') != 'covered'
            or obj(projection.get('intent')).get('operation') == 'compare'):
        return None
    request = _request(question)
    if request is None:
        return None
    cap, allocations, quote = request
    tasks = rows(obj(state.get('execution_plan')).get('tasks'))
    projected_tasks = projection['tasks']
    if (len(tasks) != len(allocations) or len(projected_tasks) != len(tasks)
            or any(t.get('agent') != 'fund' or t.get('status') != 'completed' or t.get('depends_on')
                   or t.get('scenario_id') is not None or t.get('candidate_scope') for t in tasks)
            or any(t['coverage'] != 'covered' or t['logical_task_id'] != t['task_id'] for t in projected_tasks)):
        return None
    # Never infer a budget from a profile or from one calculation's own limit.
    # The literal user cap is the only budget authority in this lane. If an
    # explicitly labelled user-reported cap is also present, it must agree.
    for condition in projection.get('input_conditions', []):
        if condition.get('source') not in ('user_question', 'user_reported'):
            continue
        label, value_text = condition.get('label'), condition.get('value_text')
        if not isinstance(label, str) or not re.fullmatch(_CAP_LABEL, label):
            continue
        if not isinstance(value_text, str):
            return None
        if match := _AMOUNT.fullmatch(value_text.strip()):
            known_cap = _won(match)
        elif match := _TYPED_CAP.fullmatch(value_text.strip()):
            # Match only the explicit monthly won unit, not an annual or
            # aggregate amount. No conversion from other periods.
            known_cap = Decimal(match['number'].replace(',', ''))
        else:
            return None
        if known_cap != cap:
            return None
    values = {}
    for task in tasks:
        found = _allocation_refs(state, resolved, task, projection['references'])
        if found is None:
            return None
        values[task['task_id']] = found
    selected = []
    for kind, amount, label in allocations:
        repeated_kind = sum(a[0] == kind for a in allocations) > 1
        matches = [t['task_id'] for t in tasks
                   if values[t['task_id']][:2] == (kind, amount)
                   and _kind(t.get('objective') or '') == kind
                   and not _SCOPE_CONFLICT.search(t.get('objective') or '')
                   and ((not repeated_kind and label in _GENERIC_LABELS)
                        or label in _label(t.get('objective') or ''))]
        if len(matches) != 1 or matches[0] in selected:
            return None
        selected.append(matches[0])
    if sum(values[tid][1] for tid in selected) <= cap:
        return None
    raw = {'assessment': 'possible_issue', 'findings': [{
        'type': 'combination_uncertain', 'question_quote': quote,
        'task_refs': selected, 'evidence_refs': [values[tid][2] for tid in selected]}]}
    _, findings, _ = validate_review(raw, projection)
    return findings[0] if findings else None


def merge_findings(finding, model_findings):
    """Prefer the independent proof; avoid repeating the same scoped combination.

    Other model issues stay intact. Only a finding on the same task set with
    the same evidence (or a subset of that evidence) is deduplicated; additional
    independent evidence may signal a different unresolved constraint.
    """
    if finding is None:
        return model_findings, 0, 0, False
    tasks = set(finding['task_refs'])
    others = [f for f in model_findings if not (
        f['type'] == 'combination_uncertain' and set(f['task_refs']) == tasks
        and set(f['evidence_refs']) <= set(finding['evidence_refs']))]
    duplicates = len(model_findings) - len(others)
    combined = [finding, *others][:MAX_FINDINGS]
    dropped = 1 + len(others) - len(combined)
    return combined, duplicates, dropped, duplicates == 0
