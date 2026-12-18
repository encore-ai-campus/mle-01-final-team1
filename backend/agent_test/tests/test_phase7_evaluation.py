"""Independent ID scoring, source-backed skip and inclusion receipt."""
from copy import deepcopy

from agent_test.supervisor.structured_evaluation import extraction_expectation, raw_ids_match, reuse_expectations


def test_exact_history_skip_requires_the_real_question():
    tid = 'product_lookup'
    obs = {'requested_ids': [], 'skipped': {tid: 'exact_historical_lookup'},
           'control_required': False, 'skip_reason': 'exact_historical_lookup',
           'additional_required': False, 'slots_validated': True}
    assert extraction_expectation([tid], obs, question='지난번 추천한 적금의 가입조건을 다시 알려줘.') == 0
    assert extraction_expectation([tid], obs) is None
    assert extraction_expectation([tid], obs, question='내가 가입 가능한지 확인해줘.') is None
    assert extraction_expectation([tid], obs, question='지난번 추천한 정책의 신청방법 알려줘.') is None


def test_dependent_scope_proof_never_credits_raw_overselection():
    owner, child = 'savings_capacity_planning', 'saving_recommendation'
    gold, raw = [[owner]], [owner, child]
    receipt = {'primary_keys': [owner], 'pruned_ids': [child], 'additional_required': False,
               'scope_ranges': {owner: [0, 5], child: [5, 8]},
               'inclusion_proofs': [{'owner': owner, 'child': child, 'reason': 'registered_dependent_scope', 'merged_scope': [0, 8]}]}
    assert reuse_expectations(gold, raw, receipt) is not None
    assert not raw_ids_match(gold, raw)
    bad = deepcopy(receipt); bad['scope_ranges'][child] = [7, 8]
    assert reuse_expectations(gold, raw, bad) is None
    bad = deepcopy(receipt); bad['inclusion_proofs'][0]['merged_scope'] = [1, 8]
    assert reuse_expectations(gold, raw, bad) is None
