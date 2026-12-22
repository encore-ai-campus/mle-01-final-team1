"""No external calls: exact prose compaction and accepted-input composition."""
from copy import deepcopy

import pytest

from agent.nodes.output_guard import validate_advice
from ..agent import run_final_advice
from ..composition_scope import composition_view
from ..tools.prose_compaction import compact_adjacent_prose
from .fixtures import ReplayModel, case


@pytest.mark.parametrize(('value', 'expected'), [
    ('같은 문장입니다. 같은 문장입니다. 다른 조건입니다.', '같은 문장입니다. 다른 조건입니다.'),
    ('- [[M0001]]\n- [[M0001]]\n- [[M0002]]', '- [[M0001]]\n- [[M0002]]'),
    ('[[M0001]]입니다. [[M0002]]입니다.', '[[M0001]]입니다. [[M0002]]입니다.'),
    ('[[M0001]]입니다. [[M0001:v]]입니다.', '[[M0001]]입니다. [[M0001:v]]입니다.'),
    ('세전입니다. 세후입니다. 확정하지 않습니다.', '세전입니다. 세후입니다. 확정하지 않습니다.'),
    ('같습니다.\n\n같습니다.', '같습니다.\n\n같습니다.'),
    ('3.5%입니다. 3.6%입니다.', '3.5%입니다. 3.6%입니다.'),
    ('- 동일\n  - 동일', '- 동일\n  - 동일'),
    ('결론입니다.\n결론입니다.\n다음입니다.', '결론입니다.\n다음입니다.'),
    ('', ''),
])
def test_exact_scope_local_compaction(value, expected):
    assert compact_adjacent_prose(value) == expected
    assert compact_adjacent_prose(expected) == expected


def test_composition_repairs_only_model_override_and_preserves_accepted_candidates():
    state = case('candidate')
    before = deepcopy(state)
    draft = {'summary': '확인된 후보의 조건을 안내합니다.', 'summary_refs': [],
             'sections': [{'title': '후보별 조건',
                           'body': '[[C0001]]을 최우선 추천합니다. [[C0002]]의 가입 조건도 확인하세요.',
                           'refs': ['C0001', 'C0002']}], 'warnings': []}
    captured = []
    model = ReplayModel(draft)
    result = run_final_advice(state, model=model, draft_sink=captured.append)
    assert result['status'] in ('draft_ready', 'partial'), result['diagnostics']
    assert model.calls == 1 and state == before and len(captured) == 1
    assert result['diagnostics']['draft_recovery'][0]['reason'] == 'unauthorized_candidate_or_strategy_decision'
    advice = result['final_advice']
    ids = {r['candidate_id'] for s in advice['sections'] for r in s.get('candidate_refs', [])}
    assert ids == {'product:fixture1', 'product:fixture2'}
    assert '최우선 추천합니다' not in str(advice)
    assert '가입 조건도 확인하세요' in str(advice)
    approved, issues = validate_advice({**state, 'final_advice': advice}, captured[0])
    assert not issues and approved['validation'] == 'passed'


def test_general_duplicate_prose_is_compacted_without_changing_draft_or_guard():
    state = case('general')
    before = deepcopy(state)
    draft = {'summary': '적금은 정기적으로 저축하는 상품입니다. 적금은 정기적으로 저축하는 상품입니다.',
             'summary_refs': [], 'sections': [{'title': '적금의 특징',
             'body': '약정 기간 동안 저축합니다. 약정 기간 동안 저축합니다.', 'refs': []}], 'warnings': []}
    captured = []
    model = ReplayModel(draft)
    result = run_final_advice(state, model=model, general=True, draft_sink=captured.append)
    assert result['status'] == 'draft_ready', result['diagnostics']
    assert state == before and model.calls == 1 and captured == [draft]
    advice = result['final_advice']
    assert advice['summary'].count('적금은 정기적으로 저축하는 상품입니다.') == 1
    assert advice['sections'][0]['body'].count('약정 기간 동안 저축합니다.') == 1
    approved, issues = validate_advice({**state, 'final_advice': advice}, captured[0], general=True)
    assert not issues and approved['validation'] == 'passed'


def test_raw_link_stays_rejected_even_with_authority_recovery():
    state = case('candidate')
    draft = {'summary': '확인된 후보입니다.', 'summary_refs': [],
             'sections': [{'title': '후보', 'body': '[[C0001]]을 최우선 추천합니다. https://example.invalid',
                           'refs': ['C0001']}], 'warnings': []}
    result = run_final_advice(state, model=ReplayModel(draft))
    assert result['status'] == 'failed' and result['final_advice'] is None


def test_composition_view_preserves_inventory_and_hides_technical_diagnosis():
    context = {
        'references': [{'ref': 'M0001', 'value': 13000000}],
        'blocked_tasks': {'policy': 'REVIEW_NOT_PASSED'},
        'omissions': [{'task_id': 'fund', 'code': 'FUND_METRIC_VALUE_MISMATCH'},
                      {'task_id': 'fund', 'code': 'ANOTHER_INTERNAL_ERROR'}],
        'objective_coverage': {'status': 'partial', 'tasks': [
            {'task_id': 'fund', 'status': 'partial', 'reference_count': 1,
             'reason_codes': ['FUND_METRIC_VALUE_MISMATCH', 'FUND_PARTIAL_CALCULATION']}]},
        'warnings': ['조건부 결과입니다.'],
    }
    original = deepcopy(context)
    projected = composition_view(context)
    assert context == original
    assert projected['references'] == context['references']
    assert projected['warnings'] == context['warnings']
    assert projected['blocked_tasks'] == {'policy': 'RESULT_OR_REFERENCE_UNAVAILABLE'}
    assert projected['omissions'] == [{'task_id': 'fund', 'code': 'RESULT_OR_REFERENCE_UNAVAILABLE'}]
    assert projected['objective_coverage']['status'] == 'partial'
    assert projected['objective_coverage']['tasks'][0]['reason_codes'] == [
        'RESULT_OR_REFERENCE_UNAVAILABLE', 'FUND_PARTIAL_CALCULATION']
