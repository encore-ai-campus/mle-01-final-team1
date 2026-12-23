"""Round 2-2 regressions. No API, database, or upstream agent execution."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from agent.node_agents.final_advice_agent.agent import run_final_advice
from agent.node_agents.final_advice_agent.orchestration.preparation import prepare_advice
from agent.node_agents.final_advice_agent.testing.fixtures import ReplayModel
from agent.node_agents.final_advice_agent.tools.request_money import (
    named_amounts, request_arithmetic, mislabeled_budget,
)
from agent.node_agents.final_advice_agent.tools.response_builder import build_advice
from agent.node_agents.final_advice_agent.tools.input_conditions import input_catalog
from agent_test.final_advice_agent.evaluator import _make_state
from agent_test.final_advice_agent.judge_scope import canonical_prose_evidence, audit_semantic_rows
from agent_test.final_advice_agent.judge_reference_repair import repair_exact_prose
from agent_test.common.metrics import check


_GOLD = Path(__file__).parent / 'golden_set' / 'questions.json'


def _state(case_id):
    case = next(x for x in json.loads(_GOLD.read_text(encoding='utf-8')) if x['case_id'] == case_id)
    return _make_state(case['input'], case['question'])


def _metric(resolved, name):
    return next(k for k, item in resolved.items.items() if item['kind'] == 'M' and item['payload']['name'] == name)


@pytest.mark.parametrize('case_id,name,amount,status', [
    ('ADV-FULL-V8-29', 'net_worth_krw', 29_000_000, 'draft_ready'),
    ('ADV-COMPOSITION-V9-80', 'projected_net_worth_krw', 13_000_000, 'partial'),
])
@pytest.mark.parametrize('bad_title', ['metric', 'unknown'])
def test_title_only_recovery(case_id, name, amount, status, bad_title):
    state = _state(case_id)
    snapshot = deepcopy(state)
    resolved, comparison, _ = prepare_advice(state)
    key = _metric(resolved, name)
    body = '확인된 범위에서 안내합니다. [[' + key + ']]입니다.'
    title = '[[' + (key if bad_title == 'metric' else 'C9999') + ']] 결과'
    draft = {'summary': '확인된 결과를 안내합니다.', 'summary_refs': [],
             'sections': [{'title': title, 'body': body, 'refs': [key]}], 'warnings': []}
    canonical = []
    model = ReplayModel(draft=draft)
    result = run_final_advice(state, model=model, draft_sink=canonical.append)
    assert result['status'] == status, result['diagnostics']
    assert model.calls == 1 and state == snapshot
    assert canonical[0]['sections'][0]['body'] == body
    assert canonical[0]['sections'][0]['refs'] == [key]
    assert canonical[0]['sections'][0]['title'] == '확인된 결과'
    assert any(x['mode'] == 'neutral_title' for x in result['diagnostics']['draft_recovery'])
    final = result['final_advice']
    assert any(m['name'] == name and m['value'] == amount for s in final['sections'] for m in s.get('metrics', []))
    rebuilt = build_advice(resolved, canonical[0], comparison)
    for field in ('summary', 'sections', 'warnings'):
        assert rebuilt[field] == final[field]
    if status == 'partial':
        assert result['diagnostics']['comparison_status'] == 'not_comparable'
        assert not any(m.get('scenario_id') == 'switch' for s in final['sections'] for m in s.get('metrics', []))


@pytest.mark.parametrize('body', ['[[C9999]]입니다.', 'https://example.invalid/unsupported', '근거 없는 금액은 123456789원입니다.'])
def test_invalid_body_not_hidden_by_title_repair(body):
    state = _state('ADV-FULL-V8-29')
    resolved, _, _ = prepare_advice(state)
    key = _metric(resolved, 'net_worth_krw')
    draft = {'summary': '확인된 결과를 안내합니다.', 'summary_refs': [],
             'sections': [{'title': '[[M9999]]', 'body': body, 'refs': [key]}], 'warnings': []}
    result = run_final_advice(state, model=ReplayModel(draft=draft))
    assert result['status'] == 'failed'
    assert result['final_advice'] is None


@pytest.mark.parametrize('case_id,field,value', [
    ('ADV-FULL-V8-42', 'deposit_budget_krw', 15_000_000),
    ('ADV-FULL-V8-43', 'jeonse_shortfall_krw', 55_000_000),
])
def test_request_budget_delivery(case_id, field, value):
    state = _state(case_id)
    snapshot = deepcopy(state)
    resolved, _, context = prepare_advice(state)
    catalog = input_catalog(resolved)
    budgets = [(k, i['context']) for k, i in catalog.items() if i['context']['source'] == 'request_arithmetic']
    assert len(budgets) == 1
    key, condition = budgets[0]
    assert condition['field'] == field and condition['value'] == value
    assert len(condition['derived_from']) == 2
    assert all(catalog[k]['context']['source'] == 'user_question' for k in condition['derived_from'])
    assert key not in resolved.items
    assert any(x['ref'] == key and x['derived_from'] == condition['derived_from'] for x in context['input_conditions'])
    model = ReplayModel()
    result = run_final_advice(state, model=model)
    assert result['status'] in ('draft_ready', 'partial'), result['diagnostics']
    assert model.calls == 1 and state == snapshot
    final = result['final_advice']
    assert f'{value:,}원' in final['summary']
    assert all(m.get('name') != field for s in final['sections'] for m in s.get('metrics', []))
    if field == 'jeonse_shortfall_krw':
        assert '승인 한도는 별도 확인' in final['summary']
    assert mislabeled_budget('대출 가능 금액은 [[' + key + ']]', catalog) == key


@pytest.mark.parametrize('question,categories', [
    ('현금 2000만원 중 비상금 2500만원을 빼고 예금 추천', {'deposit'}),
    ('현금 2000만원 또는 3000만원 중 비상금 500만원을 빼고 예금 추천', {'deposit'}),
    ('현금 2000만원 중 비상금 500만원 이상 남겨 예금 추천', {'deposit'}),
    ('현금 2000만원 중 비상금 500만원을 빼고 예금 추천', {'loan'}),
    ('친구 현금 2000만원 중 비상금 500만원을 빼고 예금 추천', {'deposit'}),
    ('전세보증금 9000만원 자기 돈은 3500만원.\n추가 답변: 전세대출 알아봐줘', {'loan'}),
])
def test_ambiguous_or_unscoped_budget_not_derived(question, categories):
    assert request_arithmetic(question, named_amounts(question), categories) is None


def test_no_profile_or_scenario_promotion():
    # Current question has only one operand; an older profile must not fill it.
    q = '현금 2000만원 중 비상금은 별도 보관하고 예금 추천해줘.'
    assert request_arithmetic(q, named_amounts(q), {'deposit'}) is None
    from agent.node_agents.final_advice_agent.tools.request_money import augment_request_money
    fake = SimpleNamespace(general=False, scenarios=[{'id': 'a'}], question='현금 2000만원 중 비상금 500만원을 빼고 예금 추천')
    catalog = {}
    augment_request_money(fake, catalog, lambda *a, **kw: pytest.fail('unscoped amount'))
    assert not catalog


def _evidence(path, quote):
    return {'path': path, 'kind': 'quote', 'text': quote, 'value_json': None}


_OBS = {'final_advice': {'summary': '확인된 상담 결과입니다.', 'sections': [
    {'title': '기존 계획', 'body': '현재 조건으로 확인된 순자산입니다.'},
    {'title': '새로운 계획', 'body': '전환 결과는 별도 확인이 필요합니다.'},
], 'warnings': ['대출 승인 여부는 확인되지 않았습니다.']}}


def test_exact_unique_judge_relocation_and_legacy_observation():
    evidence = [_evidence('/final_advice/sections/0/body', '전환 결과는 별도 확인이 필요합니다.')]
    rating = {'id': 'quality_case', 'rating': 1, 'evidence': evidence, 'reason': '부분 설명'}
    assert canonical_prose_evidence(_OBS, rating) == (None, False)
    fixed, count = repair_exact_prose(_OBS, evidence)
    assert count == 1 and fixed[0]['path'] == '/final_advice/sections/1/body'
    criterion = {'id': 'quality_case', 'group': 'quality', 'description': '설명의 충실성'}
    row = check('quality_case', 'quality', expected=criterion['description'], actual=rating,
                note='Judge evidence invalid or unobservable; human review')
    rows, meta = audit_semantic_rows([row], {'judge_status': 'review'}, _OBS, [criterion])
    assert rows[0]['score'] == 0.5
    assert rows[0]['legacy_judge_score'] is None
    assert rows[0]['original_evidence'] == evidence
    assert meta['judge_evidence_repaired_count'] == 1
    assert meta['judge_legacy_measured_criteria'] == 0


@pytest.mark.parametrize('path,quote', [
    ('/input/sections/0/body', '전환 결과는 별도 확인이 필요합니다.'),
    ('/final_advice/sections/0/title', '전환 결과는 별도 확인이 필요합니다.'),
    ('/final_advice/sections/0/body', '확인 불가능한 근거 문구입니다.'),
])
def test_no_fuzzy_or_structural_judge_repair(path, quote):
    assert repair_exact_prose(_OBS, [_evidence(path, quote)]) == (None, 0)


def test_ambiguous_evidence_remains_pending():
    actual = deepcopy(_OBS)
    actual['final_advice']['sections'][0]['body'] = actual['final_advice']['sections'][1]['body']
    assert repair_exact_prose(actual, [_evidence('/final_advice/sections/9/body', '전환 결과는 별도 확인이 필요합니다.')]) == (None, 0)


def test_distributive_metric_rendering_preserves_both_values_and_label():
    from agent.node_agents.final_advice_agent.tools.response_builder import _section_text
    from agent.node_agents.final_advice_agent.contracts import AdviceContractError
    resolved, _, _ = prepare_advice(_state('ADV-FULL-V8-42'))
    keys = [k for k, item in resolved.items.items() if item['kind'] == 'M' and item['payload']['name'] == 'base_rate']
    assert len(keys) == 2
    text = '자료상 기본금리는 각각 [[' + keys[0] + ']]와 [[' + keys[1] + ']]입니다.'
    rendered = _section_text(resolved, text, keys, field='sections[0].body', max_len=6000)
    assert rendered.count('기본금리') == 1
    assert '3.5%/년' in rendered and '4%/년' in rendered
    with pytest.raises(AdviceContractError, match='METRIC_LABEL_CONFLICT'):
        _section_text(resolved, text.replace('기본금리', '최고금리'), keys, field='sections[0].body', max_len=6000)
