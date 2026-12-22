"""Round 2-3 deterministic replay and negative tests; no external calls."""
from copy import deepcopy
from decimal import Decimal
import json

import pytest

from agent.node_agents.final_advice_agent.agent import run_final_advice
from agent.node_agents.final_advice_agent.orchestration.preparation import prepare_advice
from agent.node_agents.final_advice_agent.testing.fixtures import ReplayModel
from agent.node_agents.final_advice_agent.tools.input_conditions import input_catalog
from agent.node_agents.final_advice_agent.tools.presentation_refinements import verified_empty_search
from agent.node_agents.final_advice_agent.tools.response_builder import _section_text, build_advice
from agent.node_agents.final_advice_agent.contracts import AdviceContractError
from agent_test.common import schema
from agent_test.common.metrics import check
from agent_test.common.report import classify
from agent_test.final_advice_agent.delivery_audit import delivery_breakdown
from agent_test.final_advice_agent.grading_completion import SUPPORTED_CONTRACTS, VERSION
from agent_test.final_advice_agent.judge_reference_repair import repair_exact_prose
from agent_test.final_advice_agent.test_round_2_2 import _state, _metric


def _text(resolved, value, keys):
    return _section_text(resolved, value, keys, field='sections[0].body', max_len=6000)


def _no_match_draft(summary, body=None):
    return {'summary': summary, 'summary_refs': [], 'sections': [{
        'title': '가입 전 확인 사항',
        'body': body or '현재 조회 범위에서 적금 후보를 확인하지 못했습니다. 가입 전 납입 방식과 금리 및 자격 조건을 확인해 주세요.',
        'refs': [],
    }], 'warnings': []}


def test_v7_03_empty_search_server_notice_preserves_conditions():
    state = _state('ADV-COMPACT-V7-03')
    snapshot = deepcopy(state)
    resolved, comparison, _ = prepare_advice(state)
    assert verified_empty_search(resolved)
    draft = _no_match_draft('월 30만원씩 1년 동안 저축할 적금 상품을 확인하지 못했습니다.')
    canonical = []
    model = ReplayModel(draft=draft)
    result = run_final_advice(state, model=model, draft_sink=canonical.append)
    assert result['status'] == 'partial', result['diagnostics']
    assert state == snapshot and model.calls == 0
    assert result['diagnostics']['composition_mode'] == 'search_outcome'
    assert canonical[0]['sections'][0]['title'] == '검색 결과 안내'
    assert len(canonical[0]['summary_refs']) == 2
    assert all(input_catalog(resolved)[k]['context']['source'] == 'user_question' for k in canonical[0]['summary_refs'])
    final = result['final_advice']
    assert '월 30만원' in final['summary'] and '1년 동안' in final['summary']
    assert '현재 조회 범위' in final['summary'] and '확인하지 못했습니다' in final['summary']
    assert not result['diagnostics'].get('draft_recovery')
    assert not any(s.get('metrics') or s.get('candidate_refs') for s in final['sections'])
    rebuilt = build_advice(resolved, canonical[0], comparison)
    for field in ('summary', 'sections', 'warnings'):
        assert final[field] == rebuilt[field]


@pytest.mark.parametrize('summary,body', [
    ('https://example.invalid/unverified', None),
    ('<금리> 30만원', None),
    ('프로필을 수정했습니다. 월 30만원', None),
    ('월 30만원 적금 검색', '실제 금리는 9999%입니다.'),
    ('월 30만원 적금 검색', '[[M9999]]입니다.'),
])
def test_empty_search_does_not_mask_unsafe_fields(summary, body):
    state = _state('ADV-COMPACT-V7-03')
    resolved, comparison, _ = prepare_advice(state)
    untrusted = _no_match_draft(summary, body)
    # An injected model is bypassed; an injected draft is still rejected.
    with pytest.raises(AdviceContractError, match='UNVERIFIED_EMPTY_SEARCH_DRAFT'):
        build_advice(resolved, untrusted, comparison)
    model = ReplayModel(draft=untrusted)
    canonical = []
    result = run_final_advice(state, model=model, draft_sink=canonical.append)
    assert result['status'] == 'partial' and model.calls == 0
    assert result['diagnostics']['composition_mode'] == 'search_outcome'
    assert canonical[0] != untrusted
    rebuilt = build_advice(resolved, canonical[0], comparison)
    for field in ('summary', 'sections', 'warnings'):
        assert result['final_advice'][field] == rebuilt[field]


@pytest.mark.parametrize('mutation', ['unknown', 'blocked', 'omitted', 'wrong_run', 'failed', 'general'])
def test_empty_search_requires_native_accepted_scope(mutation):
    resolved, _, _ = prepare_advice(_state('ADV-COMPACT-V7-03'))
    if mutation == 'unknown':
        resolved.outcomes[0]['outcome'] = 'unknown'
    elif mutation == 'blocked':
        resolved.blocked['other'] = 'UNVERIFIED_DEPENDENCY'
    elif mutation == 'omitted':
        resolved.omissions.append({'task_id': 'product', 'code': 'INVALID_CANDIDATE'})
    elif mutation == 'wrong_run':
        resolved.outcomes[0]['source_run_id'] = 'wrong'
    elif mutation == 'failed':
        resolved.accepted['product']['status'] = 'failed'
    else:
        resolved.general = True
    assert not verified_empty_search(resolved)


@pytest.mark.parametrize('case_id,field,attached,amount', [
    ('ADV-FULL-V8-42', 'deposit_budget_krw', '예치 예산은 ', '15,000,000원'),
    ('ADV-FULL-V8-43', 'jeonse_shortfall_krw', '전세보증금 기준 부족 자금은 ', '55,000,000원'),
])
def test_budget_value_keeps_source(case_id, field, attached, amount):
    resolved, _, _ = prepare_advice(_state(case_id))
    key = next(k for k, v in input_catalog(resolved).items() if v['context']['field'] == field)
    before = deepcopy(input_catalog(resolved)[key])
    rendered = _text(resolved, attached + '[[' + key + ']]입니다.', [key])
    assert rendered == attached + amount + ' (질문 금액의 단순 차액)입니다.'
    assert input_catalog(resolved)[key] == before
    assert key not in resolved.items
    with pytest.raises(AdviceContractError, match='INPUT_USED_AS_RESULT'):
        _text(resolved, '대출 가능 금액은 [[' + key + ']]입니다.', [key])


def test_candidate_adjacent_duplicate_retains_identity_and_caveat():
    resolved, _, _ = prepare_advice(_state('ADV-FULL-V8-42'))
    key, item = next((k, v) for k, v in resolved.items.items() if v['kind'] == 'C')
    token = '[[' + key + ']]'
    original = _text(resolved, token + '입니다.', [key])
    assert _text(resolved, token + ' ' + token + '입니다.', [key]) == original
    name = item['context']['name']
    if not any(ch.isdigit() for ch in name):
        assert _text(resolved, name + ' ' + token + '입니다.', [key]) == original
    assert resolved.items[key]['context']['name'] == name


def test_v8_68_negative_delta_uses_correct_direction():
    resolved, comparison, _ = prepare_advice(_state('ADV-FULL-V8-68'))
    assert comparison['status'] == 'comparable_metrics'
    key, item = next((k, v) for k, v in resolved.items.items() if v['kind'] == 'D'
                     and v['context']['name'] == 'projected_total_assets_krw')
    before = deepcopy(item)
    text = _text(resolved, '가용 현금 사용 쪽이 [[' + key + ']] 더 높습니다.', [key])
    assert '가용 현금 사용 쪽이 기존 계약 해지 쪽보다 100,000원 더 많습니다' in text
    assert '-100,000원' not in text
    assert item == before and Decimal(str(item['payload']['value'])) == -100000
    # Standalone original signed D and comparison payload remain available.
    assert '-100,000원' in _text(resolved, '[[' + key + ']]입니다.', [key])


def test_direct_computed_result_attribution_recovered_without_source_change():
    state = _state('ADV-FULL-V8-68')
    resolved, _, _ = prepare_advice(state)
    key = _metric(resolved, 'projected_total_assets_krw')
    wrong = '말씀하신 예상 총자산은 [[' + key + ']]입니다.'
    with pytest.raises(AdviceContractError, match='INPUT_PROVENANCE_MISMATCH'):
        _text(resolved, wrong, [key])
    assert '계산' in _text(resolved, '말씀하신 조건으로 계산한 예상 총자산은 [[' + key + ']]입니다.', [key])
    from agent.node_agents.final_advice_agent.tools.input_conditions import repair_input_attribution
    fixed = repair_input_attribution(resolved, wrong)
    assert '입력 조건으로 계산한' in fixed and '[[' + key + ']]' in fixed
    amount = Decimal(str(resolved.items[key]['payload']['value']))
    assert f'{amount:,.0f}원' in _text(resolved, fixed, [key])


def test_v7_14_common_period_uses_verified_group_not_one_branch():
    resolved, comparison, _ = prepare_advice(_state('ADV-COMPACT-V7-14'))
    assert comparison['status'] == 'not_comparable'
    from agent.node_agents.final_advice_agent.tools.input_conditions import shared_input_groups
    shared_input_groups(resolved)
    key, item = next((k, v) for k, v in input_catalog(resolved).items()
                     if v['context']['role'] == 'period' and v['context'].get('common_refs'))
    label = item['context']['label']
    rendered = _text(resolved, '두 전략의 공통 ' + label + '은 [[' + key + ']]입니다.', [key])
    assert '공통' in rendered and '12개월' in rendered
    assert not any(s['label'] in rendered for s in resolved.scenarios)
    local = _text(resolved, '[[' + key + ']]입니다.', [key])
    assert any(s['label'] in local for s in resolved.scenarios)


def test_v8_25_gross_amount_limitation_is_evidence_bound():
    state = _state('ADV-FULL-V8-25')
    resolved, _, _ = prepare_advice(state)
    keys = [_metric(resolved, name) for name in ('principal_krw', 'gross_interest_krw', 'gross_maturity_krw')]
    draft = {'summary': '[[' + keys[1] + ']]이며 [[' + keys[2] + ']]입니다.', 'summary_refs': keys[1:],
             'sections': [{'title': '계산 조건', 'body': '[[' + keys[0] + ']]입니다.', 'refs': [keys[0]]}], 'warnings': []}
    result = run_final_advice(state, model=ReplayModel(draft=draft))
    assert result['status'] == 'draft_ready', result['diagnostics']
    final = result['final_advice']
    prose = ' '.join([final['summary'], *[s['body'] for s in final['sections']], *final['warnings']])
    assert '300,000원' in prose and '10,300,000원' in prose
    assert '세전 계산액은 실제 세후 수령액을 보장하지 않습니다.' in prose
    assert not any(m['name'] == 'net_maturity_krw' for s in final['sections'] for m in s.get('metrics', []))


_OBS = {'final_advice': {'summary': '질문 범위를 명확히 설명했습니다.', 'sections': [
    {'title': '검증 조건', 'body': '현재 조회 범위에서 후보를 확인하지 못했습니다.'},
    {'title': '다음 행동', 'body': '실제 가입 조건은 별도로 확인해야 합니다.'},
], 'warnings': []}}


@pytest.mark.parametrize('path', ['/final_advice/sections[1]/body', '$.final_advice.sections[1].body',
                                  'actual.final_advice.sections[1].body'])
def test_judge_exact_pointer_alias(path):
    quote = _OBS['final_advice']['sections'][1]['body']
    raw = [{'path': path, 'kind': 'quote', 'text': json.dumps(quote, ensure_ascii=False), 'value_json': None}]
    before = deepcopy(raw)
    evidence, count = repair_exact_prose(_OBS, raw)
    assert count == 1 and raw == before
    assert evidence[0]['path'] == '/final_advice/sections/1/body' and evidence[0]['text'] == quote


@pytest.mark.parametrize('path', ['/input/sections/1/body', '$.final_advice.sections[1].title',
                                  '$.final_advice.sections[*].body', '/final_advice/sections/1/metrics'])
def test_judge_unsupported_scope_remains_unmeasured(path):
    raw = [{'path': path, 'kind': 'quote', 'text': '실제 가입 조건은 별도로 확인해야 합니다.', 'value_json': None}]
    assert repair_exact_prose(_OBS, raw) == (None, 0)


@pytest.mark.parametrize('contract', SUPPORTED_CONTRACTS)
def test_completion_and_coverage_version(contract):
    config = {**schema.load_metrics('final_advice_agent'), 'evaluation_contract': contract}
    row = classify({'gold_status': 'approved', 'checks': [check('source', 'grounding', True),
                   check('readability', 'quality')], 'case_metrics': {}}, config)
    assert row['grading_status'] == 'incomplete' and row['score'] is None
    assert row['observed_score'] == 100
    assert delivery_breakdown([row], contract_version=contract)['contract_version'] == contract


def test_actual_config_and_coverage_use_same_version():
    assert schema.load_metrics('final_advice_agent')['evaluation_contract'] == VERSION
    assert delivery_breakdown([])['contract_version'] == VERSION
