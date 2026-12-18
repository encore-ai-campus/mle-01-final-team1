"""Keep original semantic oracle, distinguish extraction and physical calls."""
from copy import deepcopy

from agent_test.supervisor.strict_observation import grade_template_calls, call_observations
from agent_test.supervisor.split_evaluation import extraction_expectation

BASE = 'housing_cost_comparison'
LEFT = 'policy_search@rent'
RIGHT = 'product_facts_lookup@jeonse'


def row(key):
    tid, _, branch = key.partition('@')
    return {'template_id': tid, **({'scenario_branch': branch} if branch else {})}


def grade(keys, second, *, extract=False, requested=None, skipped=None, validated=True, slot_ids=None):
    raw_ids = [k.split('@')[0] for k in keys]
    expected = {'decision_oracle': {'routes': ['template'], 'selection_sets': [[BASE, LEFT, RIGHT]], 'scenario': BASE},
                'call_oracle': {'decision_api_attempts': 2, 'primary_decision_calls': 1,
                                'additional_decision_calls': 1, 'planner_calls': 0}}
    requested = ['policy_search'] if requested is None else requested
    skipped = {BASE: 'numeric_contract', **({'product_facts_lookup': 'exact_lookup'} if RIGHT in keys else {})} if skipped is None else skipped
    stages = [{'name': 'supervisor_primary', 'status': 'returned', 'api_attempted': True,
               'response': {'route': 'template', 'selections': [row(k) for k in raw_ids]}}]
    if extract or second is not None:
        name = 'supervisor_extraction_additions' if extract and second is not None else 'supervisor_extraction' if extract else 'supervisor_additions'
        stages.append({'name': name, 'status': 'returned', 'api_attempted': True,
                       'response': {'selections': [row(k) for k in (second or [])]},
                       **({'extraction_slot_ids': requested if slot_ids is None else slot_ids} if extract else {})})
    actual = {'decision_stages': stages,
              'semantic_reuse': {'primary_keys': keys, 'route': 'template', 'additional_required': RIGHT not in keys, 'pruned_ids': []},
              'information_extraction': {'requested_ids': requested, 'skipped': skipped,
                                         'additional_required': RIGHT not in keys, 'slots_validated': validated},
              'decisions': [{'kind': 'template', 'selections': [row(k) for k in keys + (second or [])]}]}
    _, calls = call_observations(None, stages, [True], None, 0)
    checks, metrics = grade_template_calls(expected, actual, calls, semantic_reuse=True, split_extraction=True)
    return {c['name']: c for c in checks}, metrics, calls, actual


def test_combined_one_physical_request_two_roles():
    checks, metrics, calls, _ = grade([BASE, LEFT], [RIGHT], extract=True)
    assert calls['decision_api_attempts'] == 2
    assert calls['semantic_selection_calls'] == 2
    assert calls['additional_decision_calls'] == calls['information_extraction_calls'] == calls['combined_extraction_additions_calls'] == 1
    assert all(metrics[k] == 1 for k in ('extraction_contract_match', 'decision_api_attempts_exact_match',
                                        'additional_decision_calls_exact_match', 'additional_decision_exact_match',
                                        'second_stage_necessity_accuracy', 'decision_observed_exact_match'))
    assert checks['calls.bounded_decision']['score'] == checks['calls.stage_order']['score'] == 1


def test_extraction_only_is_not_unnecessary_additional_decision():
    _, metrics, calls, _ = grade([BASE, LEFT, RIGHT], None, extract=True)
    assert calls['decision_api_attempts'] == 2 and calls['semantic_selection_calls'] == 1
    assert calls['additional_decision_calls'] == 0
    assert metrics['extraction_contract_match'] == metrics['decision_api_attempts_exact_match'] == metrics['second_stage_necessity_accuracy'] == 1


def test_missing_or_invalid_extraction_is_not_credited():
    _, metrics, _, actual = grade([BASE, LEFT, RIGHT], None, extract=False)
    assert metrics['extraction_contract_match'] == metrics['decision_api_attempts_exact_match'] == 0
    _, metrics, _, _ = grade([BASE, LEFT, RIGHT], None, extract=True, validated=False)
    assert metrics['extraction_contract_match'] == 0
    _, metrics, _, _ = grade([BASE, LEFT, RIGHT], None, extract=True, slot_ids=['other'])
    assert metrics['extraction_contract_match'] == 0
    receipt = deepcopy(actual['information_extraction'])
    receipt['skipped']['policy_search'] = 'numeric_contract'
    receipt['requested_ids'] = []
    assert extraction_expectation([BASE, 'policy_search', 'product_facts_lookup'], receipt) is None


def test_extra_decision_cannot_be_hidden_as_extraction():
    _, metrics, _, _ = grade([BASE, LEFT, RIGHT], [RIGHT], extract=True)
    assert metrics['second_stage_necessity_accuracy'] == 0
    assert metrics['additional_decision_calls_exact_match'] == 0
