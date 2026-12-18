"""Conservative recipe-capability inclusion, independent of model ID accuracy.

A child is removed only when its actual work is covered at the same or a
provably dependent contiguous source scope. The child cannot authorize new
work, targets, memory access, or an independently specified monetary scope.
"""
import re

from agent.supervisor.planning.scenarios.composition import CORE
from agent.supervisor.planning.scenarios.registry import is_strategy

# Retain the original same-scope rules. A capacity recipe includes its optional
# Product recommendation only if recommend_savings is enabled.
INCLUDED = {
    'maintain_and_add': frozenset({'saving_recommendation'}),
    'loan_repayment': frozenset({'loan_prepayment_calculation'}),
    'savings_capacity_planning': frozenset({'saving_recommendation'}),
}
DEPENDENT_PAIRS = frozenset({('savings_capacity_planning', 'saving_recommendation')})

# Not a template router: this checks the specific existing recipe capability
# on a pair the classifier has already selected. Strict coupling and bounded
# suffix prevent a separately funded recommendation from being suppressed.
_CAPACITY = re.compile(
    r'(?:저축(?:가능)?(?:액|금액|여력|범위)|납입(?:가능)?(?:액|금액|범위))'
    r'(?:을|를)?(?:정하고|산정하고|계산하고|알려주고|확인하고|정한뒤|산정한뒤|계산한뒤|정해주고|정해줘[.!?。]|알려줘[.!?。])'
    r'[,.。]?(?:(?:그금액으로|그범위에서|그에맞는|그범위에맞는|이에맞는|이를바탕으로))?'
    r'적금(?:상품)?(?:도|을|를)?(?:추천해줘|추천해주세요|추천해줄래|추천해주면좋겠어|추천부탁해)[.!?。]*$'
)
_DISTINCT = re.compile(r'별도(?:로)?|따로|별개로|그\s*외에|또한|독립적|다른\s*사람')


def connected_range(left, right):
    """Exact union of two overlapping or adjacent source unit ranges."""
    if max(left[0], right[0]) > min(left[1], right[1]) + 1:
        return None
    return [min(left[0], right[0]), max(left[1], right[1])]


def _same_conditions(parent, child):
    return (parent['constraints'] == child['constraints']
            and parent['reference'] == child['reference']
            and parent['memory_policy'] == child['memory_policy'])


def _capacity_merge(parent, child, ranges, source, excluded_agents):
    if (parent['reference'] or child['reference'] or parent['memory_policy'] != 'none'
            or child['memory_policy'] != 'none' or any(child['info'].values())
            or any(e.get('agent') == 'product' for e in excluded_agents)):
        return None
    if any(v for k, v in parent['info'].items() if k != 'product_types'):
        return None
    if parent['info'].get('product_types') not in ([], ['savings']):
        return None
    union = connected_range(*ranges)
    if union is None:
        return None
    quote = source.span({'start': union[0], 'end': union[1]}, field='inclusion.scope')
    if _DISTINCT.search(quote) or not _CAPACITY.search(re.sub(r'\s+', '', quote)):
        return None
    # Keep every explicit constraint at the merged scope; never drop a child
    # condition or resolve contradictory strengths on its behalf. Restrict
    # to shared explicit constraints: a child-only constraint needs distinct
    # consumer validation and is not automatically equivalent.
    if parent['constraints'] != child['constraints']:
        return None
    if any(c['quote'] not in quote for c in parent['constraints']):
        return None
    return union, quote


def prune_included(first, scope_observation, source):
    rows = {r['template_id']: r for r in first['selections']}
    removed, proofs = set(), []
    for owner, children in INCLUDED.items():
        if owner not in rows or owner in removed:
            continue
        if is_strategy(owner) and owner not in CORE:
            continue
        parent = rows[owner]
        for child in children:
            if child not in rows or child in removed:
                continue
            row = rows[child]
            pair = (owner, child)
            if pair in DEPENDENT_PAIRS:
                merged = _capacity_merge(parent, row, (scope_observation[owner], scope_observation[child]),
                                         source, first['excluded_agents'])
                if merged is None:
                    continue
                union, quote = merged
                if any(tid not in pair and max(r[0], union[0]) <= min(r[1], union[1])
                       for tid, r in scope_observation.items()):
                    continue
                parent['quote'] = quote
                # Existing context_for_choice/blueprint_facts consume this flag;
                # the original capacity recipe's Fund -> Product is activated.
                parent['info']['product_types'] = ['savings']
                proof = {'owner': owner, 'child': child, 'reason': 'registered_dependent_scope',
                         'merged_scope': union}
            else:
                if (scope_observation[owner] != scope_observation[child]
                        or parent['quote'] != row['quote'] or not _same_conditions(parent, row)
                        or any(row['info'].values()) or _DISTINCT.search(row['quote'])):
                    continue
                proof = {'owner': owner, 'child': child, 'reason': 'registered_same_scope'}
            removed.add(child)
            proofs.append(proof)
    first['selections'] = [r for r in first['selections'] if r['template_id'] not in removed]
    return proofs
