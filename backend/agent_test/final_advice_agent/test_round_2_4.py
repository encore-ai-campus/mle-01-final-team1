"""Round 2-4: source-bound heading repair, rendering, and payload diagnostics."""
from copy import deepcopy
from contextlib import nullcontext
import json
from types import SimpleNamespace
import sys

import pytest

from agent.node_agents.final_advice_agent.agent import run_final_advice
from agent.node_agents.final_advice_agent.contracts import AdviceContractError
from agent.node_agents.final_advice_agent.llm import openai_api
from agent.node_agents.final_advice_agent.llm.prompts import instructions_for, SYSTEM_PROMPT, DRAFT_SCHEMA
from agent.node_agents.final_advice_agent.orchestration.preparation import prepare_advice
from agent.node_agents.final_advice_agent.testing.fixtures import ReplayModel
from agent.node_agents.final_advice_agent.tools.input_conditions import input_catalog, shared_input_groups
from agent.node_agents.final_advice_agent.tools.response_builder import _section_text, build_advice
from agent_test.final_advice_agent.test_round_2_2 import _state
from agent_test.final_advice_agent.grading_completion import VERSION
from agent_test.common import schema


def _render(resolved, text, refs):
    return _section_text(resolved, text, refs, field='sections[0].body', max_len=6000)


def _partial_draft(resolved, heading, body='예상 순자산은 확인하지 못했습니다.'):
    keys = [k for k, i in resolved.items.items() if i['kind'] == 'C']
    assert len(keys) == 2
    return {
        'summary': '확인된 적금 후보를 안내합니다.',
        'summary_refs': [],
        'sections': [
            {'title': '상품 안내', 'body': '와 '.join('[[' + k + ']]' for k in keys) + '의 가입 조건을 확인하세요.', 'refs': keys},
            {'title': '정책 안내', 'body': '청년 지원 가능 여부는 확인하지 못했습니다.', 'refs': []},
            {'title': heading, 'body': body, 'refs': []},
        ],
        'warnings': [],
    }


@pytest.mark.parametrize('heading', ['1년 뒤 순자산', '[[M9999]] 결과', '[[I0001]', '', '안내' * 100])
def test_v7_06_heading_recovery_preserves_partial_answer(heading):
    state = _state('ADV-COMPACT-V7-06')
    original = deepcopy(state)
    resolved, comparison, _ = prepare_advice(state)
    draft = _partial_draft(resolved, heading)
    canonical = []
    model = ReplayModel(draft)
    result = run_final_advice(state, model=model, draft_sink=canonical.append)
    assert result['status'] == 'partial', result['diagnostics']
    assert model.calls == 1 and state == original
    assert canonical[0]['sections'][:2] == draft['sections'][:2]
    assert canonical[0]['sections'][2]['body'] == draft['sections'][2]['body']
    assert canonical[0]['sections'][2]['refs'] == []
    assert canonical[0]['sections'][2]['title'] == '확인 범위 및 제한'
    assert any(r['mode'] == 'neutral_title' for r in result['diagnostics']['draft_recovery'])
    assert result['diagnostics']['composition_timing']['builder_attempts'] >= 2
    assert result['diagnostics']['phase_seconds']['compose_total'] >= 0
    final = result['final_advice']
    rebuilt = build_advice(resolved, canonical[0], comparison)
    for field in ('summary', 'sections', 'warnings'):
        assert rebuilt[field] == final[field]
    # Retain original candidate IDs, not merely a count.
    expected = {i['payload']['candidate_id'] for i in resolved.items.values() if i['kind'] == 'C'}
    actual = {r['candidate_id'] for section in final['sections'] for r in section.get('candidate_refs', [])}
    assert actual == expected


@pytest.mark.parametrize('heading,body', [
    ('https://example.invalid/1', '조건을 확인하세요.'),
    ('<제목> 1년', '조건을 확인하세요.'),
    ('프로필을 수정했습니다. 1년', '조건을 확인하세요.'),
    ('1년 뒤 순자산', '검증되지 않은 순자산은 999999원입니다.'),
    ('1년 뒤 순자산', '[[M9999]]입니다.'),
])
def test_heading_recovery_never_hides_unsafe_body_or_heading(heading, body):
    state = _state('ADV-COMPACT-V7-06')
    resolved, _, _ = prepare_advice(state)
    result = run_final_advice(state, model=ReplayModel(_partial_draft(resolved, heading, body)))
    assert result['status'] == 'failed' and result['final_advice'] is None


def test_v7_03_request_inline_source_and_units():
    resolved, _, _ = prepare_advice(_state('ADV-COMPACT-V7-03'))
    inputs = input_catalog(resolved)
    month = next(k for k, i in inputs.items() if i['context'].get('field') == 'question_monthly_amount')
    period = next(k for k, i in inputs.items() if i['context']['role'] == 'period')
    before = deepcopy(inputs)
    value = _render(resolved, '저축 조건은 월 [[' + month + ']]씩 [[' + period + ']]입니다.', [month, period])
    assert value == '질문에서 제시한 저축 조건은 월 30만원씩 1년 동안입니다.'
    assert value.count('질문에서 제시한') == 1
    assert inputs == before
    value = _render(resolved, '질문에서 제시한 월 [[' + month + ']]원', [month])
    assert value == '질문에서 제시한 월 30만원'
    value = _render(resolved, '질문에서 제시한 기간은 [[' + period + ']] 동안입니다.', [period])
    assert value.count('동안') == 1 and '1년' in value


def test_v7_14_explicit_common_suffix_never_attaches_one_branch():
    resolved, _, _ = prepare_advice(_state('ADV-COMPACT-V7-14'))
    shared_input_groups(resolved)
    key = next(k for k, v in input_catalog(resolved).items()
               if v['context']['role'] == 'period' and v['context'].get('common_refs'))
    value = _render(resolved, '[[' + key + ']]는 두 전략의 공통 전망 기간입니다.', [key])
    assert '12개월' in value and '공통' in value
    assert not any(s['label'] in value for s in resolved.scenarios)
    assert value.count('전망 기간') == 1
    assert any(s['label'] in _render(resolved, '[[' + key + ']]입니다.', [key]) for s in resolved.scenarios)


def test_v7_19_verified_basis_not_total_net_asset_type():
    resolved, comparison, _ = prepare_advice(_state('ADV-COMPACT-V7-19'))
    assert comparison['status'] == 'not_comparable'
    key, item = next((k, i) for k, i in resolved.items.items() if i['kind'] == 'M'
                     and i['payload']['amount_basis'] == 'gross')
    before = deepcopy(item)
    value = _render(resolved, '총 기준 [[' + key + ']]입니다.', [key])
    assert '세전' in value and '총 기준' not in value
    assert item == before
    with pytest.raises(AdviceContractError, match='METRIC_LABEL_CONFLICT'):
        _render(resolved, '순 기준 [[' + key + ']]입니다.', [key])


def test_v8_68_attached_difference_label_keeps_signed_equation():
    resolved, _, _ = prepare_advice(_state('ADV-FULL-V8-68'))
    key, item = next((k, i) for k, i in resolved.items.items()
                     if i['kind'] == 'D' and i['context']['name'] == 'projected_total_assets_krw')
    before = deepcopy(item)
    value = _render(resolved, '예상 총자산 차이는 [[' + key + ']]입니다.', [key])
    assert value.count('예상 총자산 차이') == 1
    assert '-100,000원' in value and '기존 계약 해지 − 가용 현금 사용' in value
    assert item == before


def test_spaced_rate_label_does_not_change_reference_type():
    resolved, _, _ = prepare_advice(_state('ADV-FULL-V8-42'))
    keys = [k for k, item in resolved.items.items()
            if item['kind'] == 'M' and item['payload']['name'] == 'base_rate']
    value = _render(resolved, '자료상 기본 금리는 각각 [[' + keys[0] + ']]와 [[' + keys[1] + ']]입니다.', keys)
    assert value.count('기본금리') == 1
    assert '3.5%/년' in value and '4%/년' in value
    with pytest.raises(AdviceContractError, match='METRIC_LABEL_CONFLICT'):
        _render(resolved, '최고 금리는 [[' + keys[0] + ']]입니다.', keys)


@pytest.mark.parametrize('case_id,need,absent', [
    ('ADV-COMPACT-V7-03', ('[조회]', 'no_match'), ('[계산]', '[종합]')),
    ('ADV-FULL-V8-25', ('[계산]', 'gross=세전'), ('[조회]', '[종합]')),
    ('ADV-FULL-V8-46', ('[조회]', '중복수혜'), ('[계산]', '[종합]')),
    ('ADV-FULL-V8-68', ('[계산]', '[종합]'), ('[조회]',)),
    ('ADV-FULL-V8-42', ('[조회]', 'request_arithmetic'), ('[종합]',)),
])
def test_conditional_prompt_keeps_scope_and_reference_inventory(case_id, need, absent):
    _, _, context = prepare_advice(_state(case_id))
    before = deepcopy(context)
    instructions = instructions_for(context)
    assert context == before
    assert '제목 C/I' in instructions and 'summary_refs' in instructions
    assert 'submit_advice를 정확히 한 번' in instructions
    assert all(term in instructions for term in need)
    assert all(term not in instructions for term in absent)
    assert len(instructions.encode('utf-8')) <= len(SYSTEM_PROMPT.encode('utf-8'))


def test_actual_request_sizes_and_nested_usage_without_network(monkeypatch):
    context = {'mode': 'general', 'references': [], 'input_conditions': []}
    draft = {'summary': '일반적인 저축 설명입니다.', 'summary_refs': [],
             'sections': [{'title': '안내', 'body': '조건을 확인하세요.', 'refs': []}], 'warnings': []}
    raw = {'status': 'completed', 'output': [{'type': 'function_call', 'name': 'submit_advice',
            'arguments': json.dumps(draft, ensure_ascii=False)}],
           'usage': {'input_tokens': 100, 'output_tokens': 40, 'total_tokens': 140,
                     'input_tokens_details': {'cached_tokens': 20}, 'output_tokens_details': {'reasoning_tokens': 10}}}
    requests = []

    def model_open(req, **kwargs):
        requests.append(req.data)
        return nullcontext(SimpleNamespace(read=lambda: json.dumps(raw).encode()))

    monkeypatch.setattr(openai_api, 'model_open', model_open)
    monkeypatch.setattr(openai_api, 'apply_reasoning', lambda *a: None)
    monkeypatch.setitem(sys.modules, 'services.llm_observability', SimpleNamespace(
        generation=lambda *a: nullcontext(None), record_usage=lambda *a: None))
    model = openai_api.OpenAIAdviceModel('test-key', 'test-model')
    assert model.invoke(context) == draft
    assert len(requests) == 1
    payload = json.loads(requests[0])
    assert payload['tools'][0]['parameters'] == DRAFT_SCHEMA
    assert payload['instructions'] == instructions_for(context)
    assert json.loads(payload['input']) == context
    assert model.last_request_profile['request_utf8_bytes'] == len(requests[0])
    assert model.last_request_profile['input_utf8_bytes'] == len(payload['input'].encode('utf-8'))
    assert model.last_request_profile['instructions_utf8_bytes'] == len(payload['instructions'].encode('utf-8'))
    assert model.usage == [{'input_tokens': 100, 'output_tokens': 40, 'total_tokens': 140,
                           'cached_input_tokens': 20, 'reasoning_tokens': 10}]


def test_scoring_contract_unchanged():
    assert VERSION == 'agent_eval.v9_3_composition'
    assert schema.load_metrics('final_advice_agent')['evaluation_contract'] == VERSION


def test_empty_search_bypasses_invalid_summary_and_heading():
    state = _state('ADV-COMPACT-V7-03')
    draft = {'summary': '월 30만원씩 1년 동안 저축할 상품은 확인하지 못했습니다.',
             'summary_refs': [], 'sections': [{'title': '1년 저축 안내',
             'body': '현재 조회 범위에서 적금 후보를 확인하지 못했습니다. 가입 전 금리와 자격 조건을 확인하세요.',
             'refs': []}], 'warnings': []}
    model = ReplayModel(draft)
    canonical = []
    result = run_final_advice(state, model=model, draft_sink=canonical.append)
    assert result['status'] == 'partial', result['diagnostics']
    assert model.calls == 0
    assert result['diagnostics']['composition_mode'] == 'search_outcome'
    assert canonical[0]['sections'][0]['title'] == '검색 결과 안내'
    assert '월 30만원' in result['final_advice']['summary']
    assert '1년 동안' in result['final_advice']['summary']
    resolved, comparison, _ = prepare_advice(state)
    with pytest.raises(AdviceContractError, match='UNVERIFIED_EMPTY_SEARCH_DRAFT'):
        build_advice(resolved, draft, comparison)
