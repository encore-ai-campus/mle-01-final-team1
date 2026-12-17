"""Bind model-selected purposes to server-owned scenario branches.

Only literal, independently identifiable conditional clauses are auto-bound.
The vocabulary describes branch roles, not financial template classification.
No model, DB, task construction, or new execution authority lives here.
"""
from copy import deepcopy
import re

from agent.supervisor.engine.semantic_contracts import ContractError
from agent.supervisor.planning.scenarios.registry import scenario_recipe
from .selection_support import core_covers_extra, core_candidate_kinds, contract_error


# Natural-language aliases for existing branch roles. The canonical IDs and
# labels, existence and allowed template pairs still come from the registry.
_ROLE_TERMS = {
    'rent': ('월세',), 'jeonse': ('전세',),
    'keep': ('유지', '계속 유지', '그대로'),
    'switch': ('해지', '전환', '교체', '갈아타'),
    'saving_first': ('저축 우선',), 'balanced': ('저축·추가상환 병행', '저축과 상환 병행'),
    'repay_first': ('상환 우선', '추가상환 우선'),
    'self_funded': ('자기자금', '대출 없이'), 'loan_gap': ('부족분 대출', '부족분 조달'),
}
_CONDITION = re.compile(
    r'^\s*(?P<condition>[^.!?;\n]{1,100}?)(?:경우|때|한다면|라면|하면|할\s*경우|\s+시)'
    r'(?:에)?(?:만|는|에는)?(?=\s|[,，:]|$)')
_NEGATED = re.compile(r'아닌|아니라|제외|말고|하지\s*않|않는|않을|안\s*하|하지\s*말')
_SEPARATOR = re.compile(r'[\s,.!?;:。！？·]*')


def _compact(text):
    return re.sub(r'\s+', '', text)


def branch_candidates(scenario, quote):
    """Recognize a leading, positive explicit condition, not an incidental noun.

    Exact branch labels and conservative role aliases are used only to map
    an already selected additional intent. Never choose a branch from the
    fact that a template happens to be available in only one branch.
    """
    if not isinstance(quote, str):
        return frozenset()
    m = _CONDITION.match(quote)
    if not m or _NEGATED.search(m['condition']):
        return frozenset()
    condition = _compact(m['condition'])
    # A combined quote with a second conditional clause is not a single scope.
    tail = quote[m.end():]
    if re.search(r'(?:[.!?;,]\s*|그리고\s+|반면\s+|또\s+)[^.!?;\n]{1,100}?(?:경우|때|하면|라면)(?:에)?(?:만|는)?\s', tail):
        return frozenset()
    hits = set()
    branches = scenario_recipe(scenario).branches
    # Housing nouns also occur in policy and product names. A subsidy or loan
    # condition is not itself a choice of housing alternative.
    housing = {b.id: _ROLE_TERMS[b.id][0] for b in branches if b.id in {'rent', 'jeonse'}}
    mentioned = {bid for bid, term in housing.items() if term in condition}
    if len(mentioned) > 1:
        return frozenset(mentioned)
    for branch in branches:
        if branch.id in housing:
            term = re.escape(housing[branch.id])
            action = r'(?:계속|그대로|유지|전환|선택|거주|살|사는|옮|이사|바꾸|계약|가는|갈)'
            if re.fullmatch(rf'(?:현재|기존|지금)?{term}(?:로|를|을|에|인)?', condition) or re.match(
                    rf'^(?:현재|기존|지금)?{term}(?:로|를|을|에)?{action}', condition):
                hits.add(branch.id)
            continue
        label = _compact(branch.label)
        if label and label in condition:
            hits.add(branch.id)
            continue
        for term in _ROLE_TERMS.get(branch.id, ()):
            # Do not confuse a fee, rate, eligibility or lookup about a branch
            # with the user's express choice to take that branch.
            if re.search(re.escape(_compact(term)) + r'(?!조건|수수료|비용|금리|한도|자격|승인|신청|조회|검색|확인|지원|정책|상품)', condition):
                hits.add(branch.id)
                break
    return frozenset(hits)


def complete_condition_quote(scenario, quote, question):
    """Extend a uniquely located quote by an immediately preceding literal condition.

    This is source-span recovery only, never a new clause or guessed condition.
    A repeated phrase, intervening text, or multi-branch condition is not safe.
    """
    if branch_candidates(scenario, quote) or not quote or question.count(quote) != 1:
        return quote
    pos = question.index(quote)
    start = max((question.rfind(mark, 0, pos) for mark in '.!?;。！？\n'), default=-1) + 1
    prefix = question[start:pos]
    condition = _CONDITION.match(prefix)
    if not condition or prefix[condition.end():].strip(' ,，:'):
        return quote
    extended = question[start:pos + len(quote)].lstrip()
    return extended if len(branch_candidates(scenario, extended)) == 1 else quote


def primary_option_branch(scenario, row, allowed):
    candidates = branch_candidates(scenario, row['quote'])
    if len(candidates) != 1:
        return None
    branch = next(iter(candidates))
    if row['template_id'] not in allowed.get(branch, ()):
        raise contract_error('STAGE_ONE_OPTION_NOT_ALLOWED', stage='primary', field='selection.template_id')
    return branch


def duplicate_core_selection(scenario, row):
    """Remove only a proven duplicate of existing replacement-candidate work."""
    info = row.get('info') or {}
    return (row['template_id'] == 'product_search'
            and not row.get('constraints') and not row.get('reference')
            and row.get('memory_policy') in ('', 'none')
            and not any(info.get(key) for key in ('targets', 'institution_name', 'aspects', 'requested_limit'))
            and set(info.get('product_types') or ()) <= core_candidate_kinds(scenario)
            and core_covers_extra(scenario, row['quote']))


def residual_quote(extra, selected_quotes, question):
    """Subtract only provably overlapping literal source spans.

    Keep at most one contiguous unresolved purpose for the existing secondary
    wire. Never concatenate fragments into a fabricated quote or reclassify a
    request whose identity is already known.
    """
    if not extra:
        return ''
    if not selected_quotes:
        return extra
    extra_positions = [m.start() for m in re.finditer(re.escape(extra), question)]
    if len(extra_positions) != 1:
        raise ContractError('STAGE_ONE_EXTRA_OVERLAP_UNRESOLVED')
    start = extra_positions[0]
    end = start + len(extra)
    covered = [False] * len(extra)
    for quote in selected_quotes:
        spans = [(m.start(), m.end()) for m in re.finditer(re.escape(quote), question)]
        overlap = [(max(start, a), min(end, b)) for a, b in spans if a < end and b > start]
        if not overlap:
            continue
        if len(spans) != 1:
            raise ContractError('STAGE_ONE_EXTRA_OVERLAP_UNRESOLVED')
        a, b = overlap[0]
        covered[a-start:b-start] = [True] * (b-a)
    if not any(covered):
        return extra
    # Each uncovered piece is still an exact source substring. Punctuation-only
    # separators between known requests are not independent semantic purposes.
    pieces = []
    i = 0
    while i < len(extra):
        if covered[i]:
            i += 1
            continue
        j = i + 1
        while j < len(extra) and not covered[j]:
            j += 1
        piece = extra[i:j].strip()
        if not _SEPARATOR.fullmatch(piece):
            pieces.append(piece)
        i = j
    if not pieces:
        return ''
    if len(pieces) == 1:
        return pieces[0]
    raise ContractError('STAGE_ONE_EXTRA_OVERLAP_UNRESOLVED')


def bind_primary(first, scenario, extra, allowed, question):
    """Return internal selections and an unresolved *semantic* request, if any.

    Input rows never have branch IDs; output rows do. Only server code writes
    those IDs. An ambiguous preselected purpose needs clarification, not a
    second model call to repeat selection of the very same template.
    """
    selected, accounted = [], []
    for row in first['selections']:
        if row['template_id'] == scenario:
            selected.insert(0, row)
            continue
        if duplicate_core_selection(scenario, row):
            accounted.append(row['quote'])
            continue
        row = {**row, 'quote': complete_condition_quote(scenario, row['quote'], question)}
        branch = primary_option_branch(scenario, row, allowed)
        if branch is None:
            raise contract_error('STAGE_ONE_OPTION_BRANCH_UNRESOLVED', stage='primary', field='selection.quote')
        selected.append({**row, 'scenario_branch': branch})
        accounted.append(row['quote'])
    unresolved = residual_quote(extra, accounted, question)
    if unresolved and core_covers_extra(scenario, unresolved):
        unresolved = ''
    result = deepcopy(first)
    result['selections'] = selected
    ids = {r['template_id'] for r in selected}
    remaining = {b: [tid for tid in tids if tid not in ids] for b, tids in allowed.items()}
    return result, unresolved, {b: ids for b, ids in remaining.items() if ids} if unresolved else {}


def receipt(first, extra, raw):
    """Value-free observation for the versioned evaluator, not routing input."""
    ids = {row['template_id'] for row in first['selections']}
    return {'pruned_ids': [row['template_id'] for row in raw['selections'] if row['template_id'] not in ids],
            'primary_keys': [row['template_id'] + ('@' + row['scenario_branch'] if row.get('scenario_branch') else '')
                             for row in first['selections']],
            'route': first['route'], 'additional_required': bool(extra),
            'reason': 'unresolved_literal_purpose' if extra else 'primary_complete'}
