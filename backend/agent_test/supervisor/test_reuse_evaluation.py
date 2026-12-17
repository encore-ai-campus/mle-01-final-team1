"""The new call oracle permits reuse, not arbitrary one-or-two-call results."""
from copy import deepcopy

from .reuse_evaluation import reuse_expectations, first_ids_match
from .strict_observation import grade_template_calls


BASE = 'housing_cost_comparison'
LEFT = 'policy_facts_lookup@rent'
RIGHT = 'product_facts_lookup@jeonse'
GOLD = [[BASE, LEFT, RIGHT]]
EXPECTED = {'decision_oracle': {'routes': ['template'], 'selection_sets': GOLD, 'scenario': BASE},
            'call_oracle': {'decision_api_attempts': 2, 'primary_decision_calls': 1,
                            'additional_decision_calls': 1, 'planner_calls': 0}}


def observation(keys, needed):
    return {'primary_keys': keys, 'route': 'template', 'additional_required': needed, 'pruned_ids': []}


def row(key):
    tid, _, branch = key.partition('@')
    return {'template_id': tid, **({'scenario_branch': branch} if branch else {})}


def evaluate(keys, second, *, claimed_needed=None):
    raw_ids = [key.split('@')[0] for key in keys]
    need = len(keys) < 3 if claimed_needed is None else claimed_needed
    stages = [{'name': 'supervisor_primary', 'status': 'returned', 'api_attempted': True,
               'response': {'route': 'template', 'selections': [row(k) for k in raw_ids]}}]
    if second is not None:
        stages.append({'name': 'supervisor_additions', 'status': 'returned', 'api_attempted': True,
                       'response': {'selections': [row(k) for k in second]}})
    actual = {'decision_stages': stages, 'semantic_reuse': observation(keys, need),
              'decisions': [{'kind': 'template', 'selections': [row(k) for k in keys + (second or [])]}]}
    calls = {'decision_api_attempts': len(stages), 'primary_decision_calls': 1,
             'additional_decision_calls': int(second is not None), 'planner_calls': 0}
    checks, metrics = grade_template_calls(EXPECTED, actual, calls, semantic_reuse=True)
    return {c['name']: c for c in checks}, metrics, actual, calls


def test_complete_first_requires_one_call_and_preserves_old_oracle():
    checks, metrics, actual, calls = evaluate([BASE, LEFT, RIGHT], None)
    assert metrics['primary_decision_exact_match'] == metrics['decision_api_attempts_exact_match'] == 1
    assert metrics['second_stage_necessity_accuracy'] == metrics['decision_observed_exact_match'] == 1
    assert checks['calls.exact.additional_decision_calls']['score'] == 1
    _, legacy = grade_template_calls(EXPECTED, actual, calls)
    assert legacy['decision_api_attempts_exact_match'] == 0
    assert EXPECTED['call_oracle']['decision_api_attempts'] == 2


def test_partial_first_requires_only_remaining_purpose():
    _, metrics, _, _ = evaluate([BASE, LEFT], [RIGHT])
    assert all(metrics[k] == 1 for k in ('decision_api_attempts_exact_match', 'second_stage_necessity_accuracy',
                                        'additional_decision_exact_match', 'decision_observed_exact_match'))
    _, missing, _, _ = evaluate([BASE, LEFT], None, claimed_needed=False)
    assert missing['decision_api_attempts_exact_match'] == missing['second_stage_necessity_accuracy'] == 0
    _, redundant, _, _ = evaluate([BASE, LEFT, RIGHT], [RIGHT])
    assert redundant['decision_api_attempts_exact_match'] == redundant['second_stage_necessity_accuracy'] == 0


def test_receipt_cannot_hide_wrong_raw_or_wrong_branch():
    obs = observation([BASE, LEFT, RIGHT], False)
    assert reuse_expectations(GOLD, [BASE, 'policy_facts_lookup', 'product_facts_lookup'], obs)['needs_additional'] is False
    assert reuse_expectations(GOLD, [BASE, 'policy_search', 'product_facts_lookup'], obs) is None
    bad = deepcopy(obs)
    bad['primary_keys'][1] = 'policy_facts_lookup@jeonse'
    assert reuse_expectations(GOLD, [BASE, 'policy_facts_lookup', 'product_facts_lookup'], bad) is None
    assert first_ids_match(GOLD, [BASE, 'policy_facts_lookup'], None)
    assert not first_ids_match(GOLD, [BASE, 'general'], None)
