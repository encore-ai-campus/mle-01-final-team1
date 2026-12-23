"""Final stabilization: real golden inputs, injected drafts, no API calls."""
from copy import deepcopy

import pytest

from agent.node_agents.final_advice_agent.agent import run_final_advice
from agent.node_agents.final_advice_agent.orchestration.preparation import prepare_advice
from agent.node_agents.final_advice_agent.testing.fixtures import ReplayModel
from agent.node_agents.final_advice_agent.tools.input_conditions import (
    bind_scoped_condition_literals, input_catalog, rebuild_declared_conditions,
    scoped_condition_conflict, shared_input_groups,
)
from agent.node_agents.final_advice_agent.tools.reference_forms import declaration_id, TOKEN
from agent.node_agents.final_advice_agent.tools.response_builder import _section_text, build_advice
from agent_test.final_advice_agent.composition_evaluation import approved_calculation_conventions, source_projection
from agent_test.final_advice_agent.test_round_2_2 import _state, _metric


def _run(state, draft):
    snapshot = deepcopy(state)
    canonical = []
    model = ReplayModel(draft=draft)
    result = run_final_advice(state, model=model, draft_sink=canonical.append)
    assert model.calls == 1 and state == snapshot
    return result, canonical


def _assert_rebuild(resolved, comparison, result, canonical):
    assert result['status'] in ('draft_ready', 'partial'), result['diagnostics']
    assert len(canonical) == 1
    rebuilt = build_advice(resolved, canonical[0], comparison)
    for field in ('summary', 'sections', 'warnings'):
        assert rebuilt[field] == result['final_advice'][field]


def _v69_inputs(resolved):
    fields = {'horizon_months', 'new_savings_term_months', 'new_savings_annual_rate_pct',
              'new_savings_monthly_contribution_krw'}
    return [k for k, i in input_catalog(resolved).items()
            if i['context'].get('source') == 'calculation_input' and i['context'].get('field') in fields]


_DIRECT_CONDITIONS = (
    '두 전략 모두 공통 금리 조건은 연 3% 단리입니다.\n'
    '두 전략 모두 공통 전망 기간은 12개월입니다.\n'
    '기존 계약 유지의 월 250,000원 납입을 가정합니다.\n'
    '예산 조정의 월 100,000원 납입을 가정합니다.'
)
_MIXED_CONDITIONS = ('계산 조건은 연 3% 단리, 12개월, 기존 계약 유지의 월 250,000원 납입, '
                     '예산 조정의 월 100,000원 납입입니다.')


@pytest.mark.parametrize('body', [_DIRECT_CONDITIONS, _MIXED_CONDITIONS])
def test_v8_69_raw_conditions_preserve_native_results_and_comparison(body):
    state = _state('ADV-FULL-V8-69')
    resolved, comparison, _ = prepare_advice(state)
    assert comparison['status'] == 'comparable_metrics'
    shared_input_groups(resolved)
    keys = _v69_inputs(resolved)
    assert len(keys) >= 8
    difference = next(k for k, i in resolved.items.items() if i['kind'] == 'D'
                      and i['context']['name'] == 'projected_total_assets_krw')
    result_keys = [k for k, i in resolved.items.items() if i['kind'] == 'M']
    # Input-only section reproduces the important failure class. Verified
    # sibling/results and the native semantic contract must remain intact.
    draft = {'summary': '[[' + difference + ']]입니다.', 'summary_refs': [difference], 'sections': [
        {'title': '계산 조건', 'body': body, 'refs': keys},
        {'title': '결과와 한계', 'body': '저축 납입은 현금에서 저축으로의 자산 이동입니다. '
         '저축 납입 자체가 총자산 증가를 뜻하지 않으며 남는 현금의 유동성을 구분해야 합니다. '
         '이자와 자산은 가정에 따른 전망입니다.', 'refs': result_keys},
    ], 'warnings': []}
    result, canonical = _run(state, draft)
    _assert_rebuild(resolved, comparison, result, canonical)
    assert result['status'] == 'draft_ready'
    assert canonical[0]['sections'][1] == draft['sections'][1]
    assert set(canonical[0]['sections'][0]['refs']) >= set(keys)
    assert all(k in input_catalog(resolved) for k in TOKEN.findall(canonical[0]['sections'][0]['body']))
    assert any(r['field'] == 'sections[0].body' and (r.get('input_bindings') or r.get('condition_reconstructions'))
               for r in result['diagnostics']['draft_recovery'])
    final = result['final_advice']
    actual = {(m['source_task_id'], m['name'], m['value']) for s in final['sections'] for m in s.get('metrics', [])}
    expected = {(i['payload']['source_task_id'], i['payload']['name'], i['payload']['value'])
                for i in resolved.items.values() if i['kind'] == 'M'}
    assert actual == expected
    assert any(d['value'] == -24750 for s in final['sections'] for d in s.get('difference_refs', [])
               if d.get('from_scenario_id') == 'baseline' and d.get('to_scenario_id') == 'alternative')


@pytest.mark.parametrize('body', [
    '기존 계약 유지의 월 100,000원 납입을 가정합니다.',
    '기존 계약 유지의 월 999,999원 납입을 가정합니다.',
    '기존 계약 유지의 월 -250,000원 납입을 가정합니다.',
    '기존 계약 유지의 연 3%p 금리 조건입니다.',
    '예상 순자산은 250,000원입니다.',
    '월 250,000원 이상 지급을 보장합니다.',
    'https://example.invalid/3',
    '[[I9999]]입니다.',
])
def test_scoped_recovery_never_binds_wrong_values_or_authority(body):
    resolved, _, _ = prepare_advice(_state('ADV-FULL-V8-69'))
    keys = _v69_inputs(resolved)
    assert bind_scoped_condition_literals(resolved, body, keys) == (body, [])
    assert rebuild_declared_conditions(resolved, body, keys) == (None, [])


def test_explicit_wrong_branch_blocks_legacy_condition_binding():
    resolved, _, _ = prepare_advice(_state('ADV-FULL-V8-69'))
    keys = _v69_inputs(resolved)
    assert scoped_condition_conflict(resolved, '기존 계약 유지의 월 10만원 납입을 가정합니다.', keys)
    assert not scoped_condition_conflict(resolved, '기존 계약 유지의 월 25만원 납입을 가정합니다.', keys)


@pytest.mark.parametrize('declaration', ['bare', 'value_option', 'wrapped_option', 'missing'])
def test_summary_value_tokens_keep_original_prose(declaration):
    state = _state('ADV-FULL-V8-29')
    resolved, comparison, _ = prepare_advice(state)
    key = _metric(resolved, 'net_worth_krw')
    refs = {'bare': [key], 'value_option': [key + ':v'], 'wrapped_option': ['[[' + key + ':v]]'], 'missing': []}[declaration]
    summary = '순자산은 [[' + key + ':v]]입니다.'
    draft = {'summary': summary, 'summary_refs': refs, 'sections': [
        {'title': '계산 결과', 'body': '확인된 순자산을 안내합니다. [[' + key + ']]입니다.', 'refs': [key]},
    ], 'warnings': []}
    result, canonical = _run(state, draft)
    _assert_rebuild(resolved, comparison, result, canonical)
    assert canonical[0]['summary'] == summary
    assert canonical[0]['summary_refs'] == [key]
    assert canonical[0]['sections'] == draft['sections']
    repairs = result['diagnostics'].get('draft_recovery', [])
    if declaration == 'bare':
        assert not repairs
    else:
        assert any(r['mode'] == 'canonical_summary_declarations' for r in repairs)


def test_unused_summary_reference_is_retained_in_verified_body():
    state = _state('ADV-FULL-V8-25')
    resolved, comparison, _ = prepare_advice(state)
    key = _metric(resolved, 'gross_interest_krw')
    other = _metric(resolved, 'gross_maturity_krw')
    draft = {'summary': '세전 이자는 [[' + key + ':v]]입니다.', 'summary_refs': [key, other],
             'sections': [{'title': '만기 계산', 'body': '[[' + other + ']]입니다.', 'refs': [other]}], 'warnings': []}
    result, canonical = _run(state, draft)
    _assert_rebuild(resolved, comparison, result, canonical)
    assert canonical[0]['summary'] == draft['summary'] and canonical[0]['summary_refs'] == [key]
    assert canonical[0]['sections'] == draft['sections']
    assert any(m['name'] == 'gross_maturity_krw' and m['value'] == 10300000
               for s in result['final_advice']['sections'] for m in s.get('metrics', []))


@pytest.mark.parametrize('raw,expected', [('M0001', 'M0001'), ('M0001:v', 'M0001'),
    ('[[M0001:v]]', 'M0001'), ('M0001:x', None), ('[[M0001:raw]]', None),
    ('M0001:v:v', None), ('M0001 ', None), (1, None)])
def test_declaration_identity_only(raw, expected):
    assert declaration_id(raw) == expected


def test_section_declaration_spelling_repair_does_not_change_body():
    state = _state('ADV-FULL-V8-29')
    resolved, comparison, _ = prepare_advice(state)
    key = _metric(resolved, 'net_worth_krw')
    body = '순자산은 [[' + key + ':v]]입니다.'
    draft = {'summary': '확인된 순자산을 안내합니다.', 'summary_refs': [],
             'sections': [{'title': '계산 결과', 'body': body, 'refs': [key + ':v']}], 'warnings': []}
    result, canonical = _run(state, draft)
    _assert_rebuild(resolved, comparison, result, canonical)
    assert canonical[0]['sections'][0] == {'title': '계산 결과', 'body': body, 'refs': [key]}
    assert any(r['mode'] == 'canonical_section_declarations' for r in result['diagnostics']['draft_recovery'])


@pytest.mark.parametrize('spelling', ['M9999:v', 'M0001:x', 'M0001:raw'])
def test_invalid_declaration_or_option_stays_blocked(spelling):
    state = _state('ADV-FULL-V8-29')
    draft = {'summary': '확인된 결과입니다.', 'summary_refs': [],
             'sections': [{'title': '계산 결과', 'body': '[[' + spelling + ']]입니다.', 'refs': [spelling]}], 'warnings': []}
    result, _ = _run(state, draft)
    assert result['status'] == 'failed' and result['final_advice'] is None


def test_v7_22_projection_is_not_a_user_statement():
    state = _state('ADV-COMPACT-V7-22')
    resolved, comparison, _ = prepare_advice(state)
    key = _metric(resolved, 'projected_total_assets_krw')
    body = '[[' + key + ':v]]는 말씀하신 값입니다.'
    draft = {'summary': '확인된 범위의 전망을 안내합니다.', 'summary_refs': [],
             'sections': [{'title': '전망 결과', 'body': body, 'refs': [key]},
                          {'title': '확인 한계', 'body': '예상 순자산은 확인하지 못했습니다.', 'refs': []}], 'warnings': []}
    result, canonical = _run(state, draft)
    _assert_rebuild(resolved, comparison, result, canonical)
    assert result['status'] == 'partial'
    assert '입력 조건으로 계산한' in canonical[0]['sections'][0]['body']
    assert '말씀하신 값' not in canonical[0]['sections'][0]['body']
    assert any(m['name'] == 'projected_total_assets_krw' and m['value'] == 13000000
               for s in result['final_advice']['sections'] for m in s.get('metrics', []))
    assert not any(m['name'] == 'projected_net_worth_krw' for s in result['final_advice']['sections'] for m in s.get('metrics', []))


@pytest.mark.parametrize('case_id,claim,required,forbidden', [
    ('ADV-FULL-V8-43', '현재 판매 중입니다.', ('현재 판매·모집 여부', '별도 확인'), ('판매 중',)),
    ('ADV-FULL-V8-44', '지원 대상입니다.', ('지원 자격', '별도 확인'), ('지원 대상입니다.',)),
    ('ADV-FULL-V8-44', '현재 모집 중입니다.', ('현재 운영 여부', '신청·모집 상태', '별도 확인'), ('모집 중',)),
])
def test_candidate_assertions_remain_source_bound(case_id, claim, required, forbidden):
    resolved, _, _ = prepare_advice(_state(case_id))
    key = next(k for k, i in resolved.items.items() if i['kind'] == 'C')
    before = deepcopy(resolved.items[key])
    value = _section_text(resolved, '[[' + key + ':v]]는 ' + claim, [key], field='sections[0].body', max_len=6000)
    assert all(s in value for s in required)
    assert not any(s in value for s in forbidden)
    assert resolved.items[key] == before


def test_v8_59_judge_sees_real_repayment_method_and_no_guessed_method():
    state = _state('ADV-FULL-V8-59')
    resolved, comparison, _ = prepare_advice(state)
    conventions = approved_calculation_conventions(resolved)
    matching = [row for row in conventions if any(c['path'] == 'loan_repayment_method' and c['value'] == 'equal_principal'
                                                  for c in row['conditions'])]
    assert len(matching) == 3
    assert {row['scenario_id'] for row in matching} == {'saving_first', 'balanced', 'repay_first'}
    source, _, _ = source_projection(state, resolved, comparison)
    assert source['calculation_conventions'] == conventions
    missing = deepcopy(resolved)
    for output in missing.accepted.values():
        for record in output['data']['calculation_evidence'].values():
            record['inputs'].pop('loan_repayment_method', None)
    assert not any(c['path'] == 'loan_repayment_method'
                   for row in approved_calculation_conventions(missing) for c in row['conditions'])
