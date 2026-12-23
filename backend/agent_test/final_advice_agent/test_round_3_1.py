"""3-1: consecutive reference recovery and exact request profiling (no API)."""
from contextlib import nullcontext
from copy import deepcopy
import json
import sys
from types import SimpleNamespace

import pytest

from agent.node_agents.final_advice_agent.agent import run_final_advice
from agent.node_agents.final_advice_agent.contracts import AdviceContractError
from agent.node_agents.final_advice_agent.llm import openai_api
from agent.node_agents.final_advice_agent.llm.prompts import DRAFT_SCHEMA, instructions_for
from agent.node_agents.final_advice_agent.orchestration.preparation import prepare_advice
from agent.node_agents.final_advice_agent.testing.fixtures import ReplayModel
from agent.node_agents.final_advice_agent.tools import draft_recovery
from agent.node_agents.final_advice_agent.tools.input_conditions import input_catalog
from agent.node_agents.final_advice_agent.tools.response_builder import build_advice
from agent_test.final_advice_agent.test_round_2_2 import _metric, _state
from agent_test.final_advice_agent.test_round_2_4 import _partial_draft


def _run(state, draft):
    snapshot, original = deepcopy(state), deepcopy(draft)
    canonical = []
    model = ReplayModel(draft=draft)
    result = run_final_advice(state, model=model, draft_sink=canonical.append)
    assert model.calls == 1 and state == snapshot and draft == original
    return result, canonical


def _rebuild(resolved, comparison, result, canonical):
    assert len(canonical) == 1
    rebuilt = build_advice(resolved, canonical[0], comparison)
    for field in ('summary', 'sections', 'warnings'):
        assert rebuilt[field] == result['final_advice'][field]


@pytest.mark.parametrize('body', [
    '1년 뒤 예상 순자산은 확인하지 못했습니다.',
    '1년 뒤 예상 순자산은 확인된 계산 결과가 없어 금액을 제시할 수 없습니다.',
])
def test_v7_06_summary_heading_body_chain(body):
    state = _state('ADV-COMPACT-V7-06')
    resolved, comparison, _ = prepare_advice(state)
    draft = _partial_draft(resolved, '1년 뒤 순자산', body)
    keys = draft['sections'][0]['refs']
    first = keys[0]
    draft['summary'] = '[[' + first + ':v]]의 가입 조건을 확인하세요.'
    draft['summary_refs'] = [first + ':v']
    result, canonical = _run(state, draft)
    assert result['status'] == 'partial', result['diagnostics']
    _rebuild(resolved, comparison, result, canonical)
    assert canonical[0]['summary'] == draft['summary']
    assert canonical[0]['summary_refs'] == [first]
    assert canonical[0]['sections'][:2] == draft['sections'][:2]
    recovered = canonical[0]['sections'][2]
    assert recovered['title'] == '확인 범위 및 제한'
    assert len(recovered['refs']) == 1
    period = input_catalog(resolved)[recovered['refs'][0]]['context']
    assert period['source'] == 'user_question' and period['role'] == 'period'
    assert '[[' + recovered['refs'][0] + ']]' in recovered['body']
    repairs = result['diagnostics']['draft_recovery']
    assert [r['field'] for r in repairs] == ['summary', 'sections[2].title', 'sections[2].body']
    assert repairs[1]['body_validation'] == 'deferred'
    assert repairs[2]['unavailable_period_bindings'] == 1
    assert result['diagnostics']['composition_timing']['builder_attempts'] == 4
    final = result['final_advice']
    actual = list(dict.fromkeys(r['candidate_id'] for s in final['sections'] for r in s.get('candidate_refs', [])))
    expected = [resolved.items[k]['payload']['candidate_id'] for k in keys]
    assert actual == expected
    assert not any(m['name'] == 'projected_net_worth_krw' for s in final['sections'] for m in s.get('metrics', []))


def test_verified_result_body_can_be_repaired_after_heading():
    state = _state('ADV-FULL-V8-29')
    resolved, comparison, _ = prepare_advice(state)
    key = _metric(resolved, 'net_worth_krw')
    draft = {'summary': '순자산은 [[' + key + ':v]]입니다.', 'summary_refs': [key],
             'sections': [{'title': '[[C9999]] 결과', 'body': '[[' + key + ']]입니다. 별도로 987654321원입니다.',
                           'refs': [key]}], 'warnings': []}
    result, canonical = _run(state, draft)
    assert result['status'] == 'draft_ready', result['diagnostics']
    _rebuild(resolved, comparison, result, canonical)
    assert canonical[0]['sections'][0]['body'] == '[[' + key + ']]입니다.'
    assert canonical[0]['sections'][0]['refs'] == [key]
    assert [r['field'] for r in result['diagnostics']['draft_recovery']] == ['sections[0].title', 'sections[0].body']


@pytest.mark.parametrize('body', [
    '2년 뒤 예상 순자산은 확인하지 못했습니다.',  # different request period
    '1년 뒤 예상 총자산은 확인하지 못했습니다.',  # unrequested metric
    '1년 뒤 예상 순자산은 999999원입니다.',       # asserted invented result
    '1년 뒤 예상 순자산은 확인하지 못했습니다. 예상 금액은 999999원입니다.',
    '1년 뒤 예상 순자산은 확인하지 못했습니다. [[M9999]]입니다.',
    '1년 뒤 예상 순자산은 확인하지 못했습니다. https://example.invalid/',
    '1년 뒤 예상 순자산은 확인하지 못했습니다. <b>안내</b>',
])
def test_v7_06_unverified_body_stays_rejected(body):
    state = _state('ADV-COMPACT-V7-06')
    resolved, _, _ = prepare_advice(state)
    result, canonical = _run(state, _partial_draft(resolved, '1년 뒤 순자산', body))
    assert result['status'] == 'failed' and result['final_advice'] is None
    assert not canonical


def test_missing_period_path_never_overrides_surviving_calculation():
    resolved, _, _ = prepare_advice(_state('ADV-FULL-V8-29'))
    text = '1년 뒤 예상 순자산은 확인하지 못했습니다.'
    assert draft_recovery._bind_unavailable_period(resolved, text) == (text, [])


def test_no_progress_does_not_spend_another_builder_attempt(monkeypatch):
    resolved, comparison, _ = prepare_advice(_state('ADV-FULL-V8-29'))
    key = _metric(resolved, 'net_worth_krw')
    draft = {'summary': '확인된 결과입니다.', 'summary_refs': [],
             'sections': [{'title': '안내', 'body': '[[' + key + ']]입니다.', 'refs': [key]}],
             'warnings': []}
    error = AdviceContractError('INVALID_SUMMARY_REFERENCES', details={
        'field': 'summary', 'reason': 'unknown_or_invalid_summary_reference'})
    def fail(*args):
        raise error
    monkeypatch.setattr(draft_recovery, 'build_advice', fail)
    monkeypatch.setattr(draft_recovery, '_repair_summary_declarations', lambda *args: [])
    with pytest.raises(AdviceContractError) as caught:
        draft_recovery.compose_with_recovery(resolved, draft, comparison)
    assert caught.value is error
    assert resolved.composition_timing['builder_attempts'] == 1
    assert resolved.composition_timing['repair_no_progress'] is True


@pytest.mark.parametrize('effort', [None, 'medium'])
def test_request_profile_matches_wire_payload_without_logging_input(monkeypatch, effort):
    context = {'mode': 'analysis', 'question': '개인 질문 원문', 'references': [{'kind': 'C', 'ref': 'C0001'},
                {'kind': 'M', 'ref': 'M0001'}, {'kind': 'M', 'ref': 'M0002'}],
               'input_conditions': [], 'scenarios': [], 'advice_hierarchy': {'branches': []},
               'semantic_contract': {'blocks': []}, 'blocked_tasks': {'private_task': 'not_available'},
               'unknown_key_private': 'unknown value private'}
    snapshot = deepcopy(context)
    draft = {'summary': '확인된 결과입니다.', 'summary_refs': [], 'sections': [
        {'title': '안내', 'body': '확인된 결과를 안내합니다.', 'refs': []}], 'warnings': []}
    raw = {'status': 'completed', 'output': [{'type': 'function_call', 'name': 'submit_advice',
            'arguments': json.dumps(draft, ensure_ascii=False)}], 'usage': {'input_tokens': 100,
            'output_tokens': 30, 'total_tokens': 130, 'input_tokens_details': {'cached_tokens': 20},
            'output_tokens_details': {'reasoning_tokens': 10}}}
    requests = []
    def model_open(req, **kwargs):
        requests.append(req.data)
        return nullcontext(SimpleNamespace(read=lambda: json.dumps(raw).encode()))
    monkeypatch.setattr(openai_api, 'model_open', model_open)
    monkeypatch.setitem(sys.modules, 'services.llm_observability', SimpleNamespace(
        generation=lambda *args: nullcontext(None), record_usage=lambda *args: None))
    monkeypatch.delenv('FINAL_ADVICE_REASONING_EFFORT', raising=False)
    if effort:
        monkeypatch.setenv('FINAL_ADVICE_REASONING_EFFORT', effort)
    model = openai_api.OpenAIAdviceModel('test-key', 'test-model')
    assert model.invoke(context) == draft and context == snapshot and len(requests) == 1
    payload = json.loads(requests[0])
    profile = model.last_request_profile
    def size(value):
        return len(json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode())
    assert payload['instructions'] == instructions_for(context)
    assert payload['tools'][0]['parameters'] == DRAFT_SCHEMA
    assert json.loads(payload['input']) == context
    assert profile['request_utf8_bytes'] == len(requests[0])
    assert profile['input_references_utf8_bytes'] == size(context['references'])
    assert profile['input_question_utf8_bytes'] == size(context['question'])
    assert profile['input_other_utf8_bytes'] == size(context['unknown_key_private'])
    assert profile['schema_utf8_bytes'] == size(payload['tools'][0]['parameters'])
    assert profile['tools_utf8_bytes'] == size(payload['tools'])
    assert profile['reference_c_count'] == 1 and profile['reference_m_count'] == 2
    assert profile['blocked_tasks_count'] == 1
    assert profile['reasoning_effort'] == (effort or 'provider_default')
    assert profile['max_output_tokens'] == payload['max_output_tokens'] == 8000
    assert profile['transport_seconds'] >= 0 and profile['profile_seconds'] >= 0
    if effort:
        assert payload['reasoning'] == {'effort': effort}
    else:
        assert 'reasoning' not in payload
    logged = json.dumps(profile, ensure_ascii=False)
    assert all(text not in logged for text in ('개인 질문 원문', 'private_task', 'unknown_key_private', 'unknown value private'))
    assert model.usage[0]['reasoning_tokens'] == 10 and model.usage[0]['cached_input_tokens'] == 20
