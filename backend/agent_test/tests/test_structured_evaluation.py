"""v7.5 preserves independent gold and cannot hide another selection as extraction."""
from copy import deepcopy

from agent_test.supervisor.strict_observation import grade_template_calls, call_observations
from agent_test.supervisor.structured_evaluation import extraction_expectation, raw_ids_match, reuse_expectations


BASE = 'housing_cost_comparison'
LEFT = 'policy_search@rent'
RIGHT = 'product_facts_lookup@jeonse'
KEYS = [BASE, LEFT, RIGHT]
IDS = [k.split('@')[0] for k in KEYS]


def row(key):
    tid, _, branch = key.partition('@')
    return {'template_id': tid, **({'scenario_branch': branch} if branch else {})}


def fixture():
    expected = {'decision_oracle': {'routes': ['template'], 'selection_sets': [KEYS], 'scenario': BASE},
                'call_oracle': {'decision_api_attempts': 2, 'primary_decision_calls': 1, 'additional_decision_calls': 1, 'planner_calls': 0}}
    actual = {'decision_stages': [
        {'name': 'supervisor_primary', 'status': 'returned', 'api_attempted': True, 'response': {'route': 'template', 'selections': [row(k) for k in IDS]}},
        {'name': 'supervisor_extraction', 'status': 'returned', 'api_attempted': True, 'extraction_slot_ids': IDS}],
        'semantic_reuse': {'primary_keys': KEYS, 'pruned_ids': [], 'route': 'template', 'additional_required': False,
                           'scope_ranges': {k: [i, i] for i, k in enumerate(IDS)}, 'inclusion_proofs': []},
        'information_extraction': {'requested_ids': IDS, 'skipped': {}, 'control_required': True, 'skip_reason': '',
                                   'additional_required': False, 'slots_validated': True},
        'decisions': [{'kind': 'template', 'selections': [row(k) for k in KEYS]}]}
    return expected, actual


def grade(expected, actual):
    _, calls = call_observations(None, actual['decision_stages'], [True], None, 0)
    checks, metrics = grade_template_calls(expected, actual, calls, structured_selection=True)
    return {c['name']: c for c in checks}, metrics, calls


def test_all_primary_ids_and_one_extraction_pass():
    expected, actual = fixture()
    checks, metrics, calls = grade(expected, actual)
    assert calls['decision_api_attempts'] == 2 and calls['semantic_selection_calls'] == 1
    assert calls['additional_decision_calls'] == 0
    for key in ('extraction_contract_match', 'decision_api_attempts_exact_match', 'additional_decision_calls_exact_match', 'primary_decision_exact_match', 'decision_observed_exact_match'):
        assert metrics[key] == 1
    assert checks['calls.no_additional_selector']['score'] == 1


def test_missing_id_not_excused_by_later_result():
    expected, actual = fixture()
    actual['decision_stages'][0]['response']['selections'].pop()
    _, metrics, _ = grade(expected, actual)
    assert metrics['primary_decision_exact_match'] == 0
    assert not raw_ids_match([KEYS], IDS[:-1])


def test_combined_or_second_selector_is_forbidden():
    expected, actual = fixture()
    actual['decision_stages'][1]['name'] = 'supervisor_extraction_additions'
    checks, metrics, _ = grade(expected, actual)
    assert checks['calls.no_additional_selector']['score'] == 0
    assert checks['calls.stage_order']['score'] == 0
    assert metrics['additional_decision_calls_exact_match'] == 0


def test_invalid_extraction_receipt_not_credited():
    expected, actual = fixture()
    actual['information_extraction']['slots_validated'] = False
    _, metrics, _ = grade(expected, actual)
    assert metrics['extraction_contract_match'] == 0
    bad = deepcopy(actual['information_extraction'])
    bad['requested_ids'] = []
    bad['skipped'] = {k: 'exact_native_parser' for k in IDS}
    bad['control_required'] = False
    bad['skip_reason'] = 'exact_native_parser'
    assert extraction_expectation(IDS, bad) is None


def test_pruning_does_not_inflate_classifier_accuracy():
    owner, child = 'loan_repayment', 'loan_prepayment_calculation'
    receipt = {'primary_keys': [owner], 'pruned_ids': [child], 'additional_required': False,
               'scope_ranges': {owner: [0, 8], child: [0, 8]},
               'inclusion_proofs': [{'owner': owner, 'child': child, 'reason': 'registered_same_scope'}]}
    assert reuse_expectations([[owner]], [owner, child], receipt) is not None
    assert not raw_ids_match([[owner]], [owner, child])
    receipt['scope_ranges'][child] = [1, 8]
    assert reuse_expectations([[owner]], [owner, child], receipt) is None


def test_correct_primary_independent_of_extraction_failure():
    expected, actual = fixture()
    actual['semantic_reuse'] = None
    actual['information_extraction']['slots_validated'] = False
    actual['decisions'] = []
    _, metrics, _ = grade(expected, actual)
    assert metrics['primary_decision_exact_match'] == 1
    assert metrics['extraction_contract_match'] == 0
    assert metrics['decision_observed_exact_match'] == 0
