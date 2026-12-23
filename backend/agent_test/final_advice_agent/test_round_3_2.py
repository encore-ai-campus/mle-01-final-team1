"""Round 3-2: presentation, scope retention and replay; no external API calls."""
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import pytest

from agent.node_agents.final_advice_agent.individual_advice.candidate_authority import (
    _candidate_status_sentence,
)
from agent.node_agents.final_advice_agent.tools.presentation_refinements import qualify_candidate_assertions
from agent.node_agents.final_advice_agent.tools.response_builder import (
    _format_number, _section_refs, calculation_follow_ups, coalesce_scoped_sections,
    search_follow_ups, search_next_action,
)
from agent.node_agents.final_advice_agent.tools.semantic_contract import Block, Clause, compose_delivery_lines
from agent.node_agents.final_advice_agent.tools.semantic_delivery import DeliveryLedger, ProseUnit
from agent.node_agents.final_advice_agent.tools.text_display import (
    attached_source_expression, candidate_metric_expression, repeated_unit_end,
)


def _candidate(name, agent='product', status='needs_check', availability='unknown'):
    return {'kind': 'C', 'payload': {'candidate_id': name}, 'internal': {},
            'context': {'name': name, 'agent': agent, 'eligibility': {'status': status},
                        'availability': availability}}


def _metric(value=100000, *, alias='a', scenario=None, candidate=None, basis='gross'):
    p = {'source_task_id': 'fund', 'source_run_id': 'run', 'scenario_id': scenario,
         'name': 'gross_maturity_krw', 'value': value, 'unit': 'KRW', 'value_kind': 'estimated',
         'amount_basis': basis, 'evidence_ref': 'fund:metric'}
    internal = {'alias': alias}
    if candidate:
        p['candidate_id'] = candidate
        internal['candidate_key'] = candidate
    return {'kind': 'M', 'payload': p, 'internal': internal, 'context': dict(p)}


def _resolved(items=None, **overrides):
    result = dict(items=items or {}, scenarios=[], outcomes=[], accepted={}, question='',
                  input_conditions={}, general=False, blocked={}, omissions=[], excluded={})
    result.update(overrides)
    return SimpleNamespace(**result)


@pytest.mark.parametrize('agent,term', [('product', '판매'), ('policy', '모집')])
@pytest.mark.parametrize('eligible,active', [(True, True), (True, False), (False, True), (False, False)])
def test_candidate_status_is_record_observation(agent, term, eligible, active):
    row = _candidate('후보', agent, 'eligible' if eligible else 'needs_check', 'active' if active else 'unknown')
    prose = _candidate_status_sentence(row['context'])
    assert term in prose
    if eligible:
        assert '자료상' in prose
    else:
        assert '확인' in prose and '조건과 일치' not in prose
    if active:
        assert '표시' in prose
    else:
        assert '확인' in prose and term + ' 중' not in prose


@pytest.mark.parametrize('claim', ['운영 중입니다.', '수급 가능합니다.', '혜택 수령 가능합니다.'])
def test_unverified_current_claims_are_qualified(claim):
    r = _resolved({'C0001': _candidate('정책', 'policy')})
    rendered = qualify_candidate_assertions(r, '[[C0001]]은 ' + claim)
    assert '[[C0001]]' in rendered and '별도 확인' in rendered and claim not in rendered


def test_candidate_metric_keeps_native_owner_and_respects_owned_heading():
    m1 = _metric(candidate='C0001')
    m2 = _metric(candidate='C0002')
    r = _resolved({'C0001': _candidate('가람 적금'), 'C0002': _candidate('누리 적금'),
                   'M0001': m1, 'M0002': m2})
    value = '자료상 지원액 100,000원 (실제 지급 미확정)'
    assert candidate_metric_expression(r, m1, '', value) == '가람 적금의 ' + value
    assert candidate_metric_expression(r, m2, '', value, owner_title='누리 적금') == value
    assert candidate_metric_expression(r, m2, '[[C0002]]의 ', value) == value
    assert candidate_metric_expression(r, m2, '[[C0001]]과 [[C0002]]는 각각 ', value) == '누리 적금의 ' + value
    assert candidate_metric_expression(r, m2, '[[C0001]]은 ', value).startswith('누리 적금의 ')
    assert candidate_metric_expression(r, _metric(), '', value) == value


def test_exact_source_attachment_preserves_institution_and_condition():
    item = {'kind': 'F', 'payload': {'field': 'eligible_member'}, 'internal': {},
            'context': {'institution_name': '가람은행', 'target_name': '누리 적금'}}
    r = _resolved()
    raw = '가람은행 누리 적금 — 가입 대상: 공식 자료 원문 (사용자 진술, 별도 확인 필요)'
    prefix = '가람은행 누리 적금의 가입 대상은 '
    assert attached_source_expression(r, item, prefix, raw) == (prefix, '공식 자료 원문 (사용자 진술, 별도 확인 필요)')
    assert attached_source_expression(r, item, '누리 적금의 가입 대상은 ', raw)[1] == raw
    p, v = attached_source_expression(r, item, '가입 대상은 ', raw)
    assert p == prefix and '별도 확인 필요' in v
    assert attached_source_expression(r, item, '다른 상품의 가입 대상은 ', raw)[1] == raw


def test_source_text_uses_only_exact_native_candidate_token():
    r = _resolved({'C0001': _candidate('누리 적금'), 'C0002': _candidate('가람 적금')})
    item = {'kind': 'T', 'payload': {'candidate_name': '누리 적금', 'label': '신청 방법'},
            'internal': {'candidate_key': 'C0001'}, 'context': {}}
    raw = '누리 적금 — 신청 방법: 원문 (반환 자료 길이 제한 가능성: 전체 원문 확인 필요)'
    prefix = '의 신청 방법은 '
    assert attached_source_expression(r, item, prefix, raw, clause='[[C0001]]' + prefix)[1].startswith('원문')
    assert attached_source_expression(r, item, prefix, raw, clause='[[C0002]]' + prefix)[1] == raw


@pytest.mark.parametrize('suffix,removed', [('원입니다.', 1), (' 원을 확인합니다.', 2),
                                            ('원/월입니다.', 0), ('원금입니다.', 0), ('개월입니다.', 0)])
def test_only_exact_duplicate_units_are_consumed(suffix, removed):
    item = _metric()
    raw = '[[M0001]]' + suffix
    n = len('[[M0001]]')
    assert repeated_unit_end(raw, n, item, '만기 금액 100,000원 (세전 기준)', _format_number) == n + removed
    assert repeated_unit_end(raw, n, item, '값 미확인', _format_number) == n


def test_semantic_grouping_retains_role_scope_and_basis():
    r = _resolved({'M0001': _metric(), 'M0002': _metric(200000), 'M0003': _metric(300000, basis='net')})
    scope = ('fund', 'run', 'a', None)
    clauses = tuple(Clause('result:' + k, 'conclusion', '[[' + k + ']]입니다.', (k,), (k,)) for k in r.items)
    b = Block(scope, '계산 결과', None, 'test', clauses, tuple(r.items))
    bodies = ['만기 금액 100,000원 (세전 기준)입니다.', '이자 200,000원 (세전 기준)입니다.', '세후 금액 300,000원입니다.']
    result = compose_delivery_lines(r, b, list(zip(clauses, bodies)))
    assert result == [bodies[0].removesuffix('입니다.') + '이며, ' + bodies[1], bodies[2]]
    assert compose_delivery_lines(r, replace(b, common=True), list(zip(clauses, bodies))) == bodies
    assert compose_delivery_lines(r, b, [(clauses[0], bodies[0]), (replace(clauses[1], role='supporting'), bodies[1])]) == bodies[:2]
    assert compose_delivery_lines(r, replace(b, scope=('fund', 'run', 'wrong', None)), list(zip(clauses, bodies))) == bodies


def test_delivery_signature_does_not_confuse_role_or_proofs():
    r = _resolved({'M0001': _metric()})
    scope = ('fund', 'run', 'a', None)
    c = Clause('code', 'interpretation', '검증된 설명입니다.', ('M0001',), evidence_mode='observed',
               input_proofs=((scope, 'input_a'),))
    b = Block(scope, '계산', None, 'test', (c,), ('M0001',))
    ledger = DeliveryLedger(r)
    ledger.record_delivery(b, c)
    assert ledger.covered(b, c)
    for altered in (replace(c, role='limitation'), replace(c, evidence_mode='definition'),
                    replace(c, input_proofs=((scope, 'input_b'),)), replace(c, text='다른 설명입니다.')):
        assert not ledger.covered(b, altered)
    assert not ledger.covered(replace(b, common=True), c)


def test_server_paraphrase_with_different_role_does_not_satisfy_requirement():
    r = _resolved({'M0001': _metric()})
    scope = ('fund', 'run', 'a', None)
    c = Clause('code', 'limitation', '동일한 문구입니다.', ('M0001',))
    b = Block(scope, '계산', None, 'test', (c,), ('M0001',))
    ledger = DeliveryLedger(r, [ProseUnit(c.text, c.refs, server_refs=c.refs, role='interpretation')])
    assert not ledger.covered(b, c)
    ledger.add(ProseUnit(c.text, c.refs, server_refs=c.refs, role='limitation'))
    assert ledger.covered(b, c)


@pytest.mark.parametrize('separate', ['same', 'scenario', 'alias', 'basis'])
def test_duplicate_headings_merge_only_same_native_scope(separate):
    first = _metric()
    options = {'scenario': {'scenario': 'b'}, 'alias': {'alias': 'b'}, 'basis': {'basis': 'net'}}
    second = _metric(200000, **options.get(separate, {}))
    r = _resolved({'M0001': first, 'M0002': second})
    keys = [['M0001'], ['M0002']]
    sections = [{'title': '계산 결과', 'body': k[0], **_section_refs(r, k)} for k in keys]
    expected = deepcopy([first['payload'], second['payload']])
    coalesce_scoped_sections(r, sections, keys)
    assert len(sections) == (1 if separate == 'same' else 2)
    assert [p for s in sections for p in s.get('metrics', [])] == expected
    assert r.items['M0001']['payload'] == first['payload']


@pytest.mark.parametrize('outcome,phrase', [('no_match', '최신 공시'), ('unsupported_scope', '조회 범위 밖'),
                                          ('error', '오류가 해소된 뒤'), ('partial', '확인되지 않은'),
                                          ('insufficient_input', '실제로 필요한 조건')])
def test_next_action_uses_reported_outcome(outcome, phrase):
    result = search_next_action({'agent': 'product', 'outcome': outcome})
    assert phrase in result
    assert search_next_action({'agent': 'product', 'outcome': 'found'}) == ''


def test_follow_up_retains_scenario_ownership_and_no_unproven_missing_fields():
    r = _resolved(scenarios=[{'id': 'a', 'label': '기존 유지'}], outcomes=[
        {'agent': 'policy', 'outcome': 'no_match', 'scenario_id': 'a'},
        {'agent': 'product', 'outcome': 'error', 'scenario_id': 'unknown'},
    ], accepted={'f': {'scenario_id': 'a', 'data': {'result_schema_version': 'fund.v3',
                'calculations': [{'status': 'failed'}]}}})
    assert len(search_follow_ups(r)) == 1 and search_follow_ups(r)[0].startswith('기존 유지: ')
    assert len(calculation_follow_ups(r)) == 1 and calculation_follow_ups(r)[0].startswith('기존 유지: ')
    assert '입력이 부족' not in calculation_follow_ups(r)[0]
    assert not calculation_follow_ups(_resolved(blocked={'x': 'TASK_NOT_COMPLETED'}))


def test_replay_retains_native_candidates_and_guard():
    from agent.node_agents.final_advice_agent.agent import run_final_advice
    from agent.node_agents.final_advice_agent.testing.fixtures import ReplayModel, case
    from agent.nodes.output_guard import validate_advice

    state = case('candidate')
    original = deepcopy(state)
    drafts = []
    model = ReplayModel({'summary': '조회 자료의 조건을 설명합니다.', 'summary_refs': [],
                         'sections': [{'title': '후보', 'body': '[[C0001]]의 조건을 확인해 주세요.',
                                       'refs': ['C0001']}], 'warnings': []})
    result = run_final_advice(state, model=model, draft_sink=drafts.append)
    assert result['status'] in ('draft_ready', 'partial'), result['diagnostics']
    assert model.calls == 1 and state == original and len(drafts) == 1
    roster = next(s for s in result['final_advice']['sections'] if s['title'].startswith('조회 후보 목록'))
    assert [c['candidate_id'] for c in roster['candidate_refs']] == ['product:fixture1', 'product:fixture2']
    assert '실제 개인별 자격' in roster['body']
    validated, issues = validate_advice({**state, 'final_advice': result['final_advice']}, drafts[0])
    assert not issues and validated['validation'] == 'passed'
