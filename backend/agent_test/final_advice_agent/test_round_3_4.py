"""No-API tests for bounded reference repairs and existing delivery contracts."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from agent.node_agents.final_advice_agent.tools.scoped_recovery import (
    bind_exact_fact_sentence, fact_fallback_draft, fact_field_replacement,
    recover_scenario_declarations, summary_attachment_index, verified_fact_keys,
)


def fact_case():
    items, accepted, blocks = {}, {}, []
    for n, (target, value) in enumerate((('가람 적금', '개인 가입 대상'),
                                        ('나래 적금', '만 21세 이상 개인 가입 대상')), 1):
        tid = f'lookup_{n}'
        key = f'F{n:04}'
        fact = {'fact_id': f'public_{n}', 'field': 'eligible_member', 'status': 'verified',
                'source_kind': 'catalog', 'entity_ref': {'kind': 'product_id', 'id': f'p{n}'},
                'evidence_ref': f'ev:{n}', 'as_of': '2026-11-30', 'target_name': target, 'value': value}
        payload = {k: v for k, v in fact.items() if k not in ('value', 'target_name')}
        payload.update(source_task_id=tid, source_run_id=f'run_{n}', scenario_id=None)
        items[key] = {'kind': 'F', 'payload': payload, 'context': {**payload, 'target_name': target},
                      'internal': {'value': value}}
        accepted[tid] = {'run_id': f'run_{n}', 'scenario_id': None,
                         'evidence_refs': [fact['evidence_ref']], 'data': {'facts': [fact]}}
        blocks.append(SimpleNamespace(tool='exact_lookup', clauses=[SimpleNamespace(result_refs=[key])]))
    return SimpleNamespace(items=items, accepted=accepted, scenarios=[], general=False,
                           info_template='info_compare', semantic_contract=SimpleNamespace(blocks=blocks),
                           blocked={}, omissions=[], input_conditions={})


def scenario_case():
    items, catalog = {}, {}
    scenarios = [{'id': 'a', 'label': '유지안'}, {'id': 'b', 'label': '전환안'}]
    for n, s in enumerate(scenarios, 1):
        p = {'source_task_id': s['id'], 'source_run_id': f'run_{n}', 'scenario_id': s['id'],
             'name': 'comparison_assets_krw', 'value': 100, 'unit': 'KRW'}
        items[f'M{n:04}'] = {'kind': 'M', 'payload': p, 'context': dict(p), 'internal': {'alias': 'calc'}}
        catalog[f'I{n:04}'] = {'kind': 'I', 'payload': {}, 'internal': {}, 'context': {
            'source': 'scenario', 'role': 'scenario_label', 'literal': s['label'], 'scenario_id': s['id']}}
    items['D0001'] = {'kind': 'D', 'payload': {'from_scenario_id': 'a', 'to_scenario_id': 'b'},
                      'context': {}, 'internal': {}}
    return SimpleNamespace(items=items, input_conditions=catalog, scenarios=scenarios,
                           accepted={'a': {}, 'b': {}}, general=False)


@pytest.mark.parametrize('text,key', [
    ('나래 적금은 만 21세 이상 개인 가입 대상입니다.', 'F0002'),
    ('나래 적금의 가입 대상은 만 21세 이상 개인 가입 대상입니다.', 'F0002'),
    ('가람 적금은 개인 가입 대상입니다.', 'F0001'),
    ('가람 적금: 개인 가입 대상', 'F0001'),
])
def test_exact_fact_role_source_and_target(text, key):
    r = fact_case()
    before = deepcopy(r.items)
    assert bind_exact_fact_sentence(r, text, list(r.items)) == ('[[' + key + ']]', [key])
    assert r.items == before


@pytest.mark.parametrize('text', [
    '가람 적금은 만 21세 이상 개인 가입 대상입니다.',
    '나래 적금은 만 19세 이상 개인 가입 대상입니다.',
    '만 21세 이상 개인 가입 대상입니다.',
    '나래 적금은 만 21세 이하 개인 가입 대상입니다.',
    '나래 적금의 금리는 만 21세 이상 개인 가입 대상입니다.',
    '나래 적금은 만 21세 이상 개인 가입 대상입니다. 실제 승인이 완료됐습니다.',
    '[[F9999]]은 만 21세 이상 개인 가입 대상입니다.',
])
def test_fact_literal_not_guessed(text):
    r = fact_case()
    assert bind_exact_fact_sentence(r, text, list(r.items)) == (text, [])


@pytest.mark.parametrize('mutation', ['source', 'run', 'entity', 'field', 'status', 'value', 'evidence', 'target', 'unrequested', 'ambiguous'])
def test_native_fact_identity_is_required(mutation):
    r = fact_case()
    p = r.items['F0002']['payload']
    native = r.accepted['lookup_2']['data']['facts'][0]
    if mutation == 'source':
        p['source_kind'] = 'other'
    elif mutation == 'run':
        p['source_run_id'] = 'different'
    elif mutation == 'entity':
        p['entity_ref'] = {'kind': 'product_id', 'id': 'other'}
    elif mutation == 'field':
        p['field'] = 'application_method'
    elif mutation == 'status':
        p['status'] = 'user_reported'
    elif mutation == 'value':
        r.items['F0002']['internal']['value'] = '만 99세 이상'
    elif mutation == 'evidence':
        r.accepted['lookup_2']['evidence_refs'] = []
    elif mutation == 'target':
        native['target_name'] = '다른 상품'
    elif mutation == 'unrequested':
        r.semantic_contract.blocks.pop()
    else:
        r.accepted['lookup_2']['data']['facts'].append(deepcopy(native))
    assert 'F0002' not in verified_fact_keys(r)


def test_fact_field_replacement_keeps_native_declaration_order():
    r = fact_case()
    s = {'title': '조건', 'body': '만 99세 이상입니다.', 'refs': ['F0002', 'F0001']}
    assert fact_field_replacement(r, s) == ('[[F0002]]\n[[F0001]]', s['refs'])
    for refs in ([], ['F9999'], ['F0002', 'F9999']):
        assert fact_field_replacement(r, {**s, 'refs': refs}) is None


def test_fact_fallback_uses_only_verified_rows_and_not_raw_claim():
    r = fact_case()
    draft = {'summary': '확인된 조건입니다.', 'summary_refs': [], 'warnings': [], 'sections': [
        {'title': '조건', 'body': '만 99세 이상입니다.', 'refs': ['F0001', 'F0002']}]}
    fallback = fact_fallback_draft(r, draft)
    assert [s['refs'] for s in fallback['sections']] == [['F0001'], ['F0002']]
    assert '99' not in str(fallback)
    for text in ('[[F9999]]', '[[F0002', 'https://example.invalid', '<b>위험</b>'):
        bad = deepcopy(draft)
        bad['sections'][0]['body'] = text
        assert fact_fallback_draft(r, bad) is None
    bad = deepcopy(draft)
    bad['sections'][0]['refs'] = []
    assert fact_fallback_draft(r, bad) is None
    r.blocked = {'other': 'blocked'}
    assert fact_fallback_draft(r, draft) is None


@pytest.mark.parametrize('body,refs,expected', [
    ('[[I0001:v]]의 결과는 [[M0001]]입니다.', ['M0001'], ['M0001', 'I0001']),
    ('[[I0001]]은 [[M0001]]입니다. [[I0002]]는 [[M0002]]입니다.',
     ['M0001', 'M0002'], ['M0001', 'M0002', 'I0001', 'I0002']),
    ('[[I0001:v]]와 [[I0002:v]]의 차이는 [[D0001]]입니다.', ['D0001'], ['D0001', 'I0001', 'I0002']),
    ('[[I0002]]은 [[M0001]]입니다.', ['M0001'], None),
    ('[[I0001]]은 [[M0002]]입니다.', ['M0001', 'M0002'], None),
    ('[[I0001]]은 [[M0001]]입니다.', [], None),
    ('[[I9999]]은 [[M0001]]입니다.', ['M0001'], None),
    ('[[I0001]]은 [[M0002]]입니다.', ['M0001'], None),
    ('[[I0001]] [[I0002]] 중 전자가 유리합니다. [[D0001]]입니다.', ['D0001'], None),
    ('[[I0001]]은 [[M0001]]입니다. [[I9999]]', ['M0001'], None),
])
def test_scenario_declaration_needs_local_authority(body, refs, expected):
    r = scenario_case()
    section = {'title': '결과', 'body': body, 'refs': refs}
    before = deepcopy(section)
    assert recover_scenario_declarations(r, section, part='body') == expected
    assert section == before


@pytest.mark.parametrize('mutation', ['label', 'input_role', 'scope', 'general', 'empty_acceptance'])
def test_no_scope_promotion(mutation):
    r = scenario_case()
    section = {'title': '결과', 'body': '[[I0001]]은 [[M0001]]입니다.', 'refs': ['M0001']}
    if mutation == 'label':
        r.input_conditions['I0001']['context']['literal'] = '다른 전략'
    elif mutation == 'input_role':
        r.input_conditions['I0001']['context']['role'] = 'period'
    elif mutation == 'scope':
        r.input_conditions['I0001']['context']['scenario_id'] = 'b'
    elif mutation == 'general':
        r.general = True
    else:
        r.accepted = {}
    assert recover_scenario_declarations(r, section, part='body') is None


@pytest.mark.parametrize('different', ['none', 'task', 'run', 'alias', 'scenario', 'goal', 'candidate', 'prose'])
def test_identical_evidence_only_sections_keep_scope(different):
    r = scenario_case()
    r.items['M0002'] = deepcopy(r.items['M0001'])
    r.items['M0002']['payload']['name'] = 'monthly_surplus_krw'
    r.items['M0002']['payload']['value_kind'] = 'estimated'
    p = r.items['M0002']['payload']
    if different == 'task':
        p['source_task_id'] = 'other'
    elif different == 'run':
        p['source_run_id'] = 'other'
    elif different == 'alias':
        r.items['M0002']['internal']['alias'] = 'other'
    elif different == 'scenario':
        p['scenario_id'] = 'b'
    elif different == 'goal':
        p['goal_ref'] = 'goal_a'
    elif different == 'candidate':
        p['candidate_id'] = 'product_a'
    def evidence_body(resolved, keys):
        return '첨부 근거: 계산 및 수치 내역'
    section = {'title': '핵심 결론 근거', 'body': evidence_body(r, ['M0001'])}
    if different == 'prose':
        section['body'] += '\n사용자에게 전달할 별도 해석입니다.'
    assert summary_attachment_index(r, [section], [['M0001']], 'M0002', evidence_body) == (0 if different == 'none' else None)


def _run_actual(state, draft):
    from agent.node_agents.final_advice_agent.agent import run_final_advice
    from agent.node_agents.final_advice_agent.testing.fixtures import ReplayModel
    from agent.nodes.output_guard import validate_advice
    before = deepcopy(state)
    canonical = []
    model = ReplayModel(draft=draft)
    out = run_final_advice(state, model=model, draft_sink=canonical.append)
    assert out['status'] in ('draft_ready', 'partial'), out['diagnostics']
    assert state == before and model.calls == 1 and len(canonical) == 1
    final = out['final_advice']
    approved, issues = validate_advice({**state, 'final_advice': final}, canonical[0])
    assert not issues and approved['validation'] == 'passed'
    return out, canonical[0]


@pytest.mark.parametrize('body_style', ['exact', 'joined', 'incorrect_age'])
def test_real_golden_fact_consecutive_errors(body_style):
    """Real golden State, synthetic reproduction of the reported raw draft class."""
    from agent.node_agents.final_advice_agent.orchestration.preparation import prepare_advice
    from agent_test.final_advice_agent.test_round_2_2 import _state
    state = _state('ADV-FULL-V8-50')
    r, _, _ = prepare_advice(state)
    keys = list(verified_fact_keys(r))
    assert len(keys) == 2
    a, b = (r.items[k] for k in keys)
    ta, tb = (i['context']['target_name'] for i in (a, b))
    va, vb = (i['internal']['value'] for i in (a, b))
    if body_style == 'exact':
        body = f'{ta}은 {va}입니다. {tb}은 {vb}입니다.'
    elif body_style == 'joined':
        body = f'{ta}은 {va}이고 {tb}은 {vb}입니다.'
    else:
        body = f'{ta}은 {va}이고 {tb}은 만 99세 이상 개인 가입 대상입니다.'
    draft = {'summary': f'[[{keys[0]}]]와 [[{keys[1]}]]를 비교합니다.',
             'summary_refs': [keys[0]], 'warnings': [], 'sections': [
                 {'title': '가입 조건', 'body': body, 'refs': keys}]}
    out, canonical = _run_actual(state, draft)
    outcome = out['diagnostics']['recovery_outcome']
    assert outcome['attempted'] and outcome['delivered']
    assert any(e['field'] == 'summary' for e in outcome['builder_errors'])
    assert any(e['field'] == 'sections[0].body' for e in outcome['builder_errors'])
    rendered = '\n'.join(s['body'] for s in out['final_advice']['sections'])
    assert all(v in rendered for v in (ta, tb, va, vb)) and '99세' not in rendered
    assert '99세' not in str(canonical)
    assert {f['fact_id'] for s in out['final_advice']['sections'] for f in s.get('fact_refs', [])} >= {a['payload']['fact_id'], b['payload']['fact_id']}


def test_real_golden_scenario_missing_declarations():
    from agent.node_agents.final_advice_agent.orchestration.preparation import prepare_advice
    from agent_test.final_advice_agent.test_round_2_2 import _state
    state = _state('ADV-FULL-V8-58')
    r, _, _ = prepare_advice(state)
    keys = []
    labels = []
    sentences = []
    for scenario in r.scenarios:
        sid = scenario['id']
        label = next(k for k, item in r.input_conditions.items()
                     if item['context'].get('scenario_id') == sid and item['context'].get('role') == 'scenario_label')
        key = next(k for k, item in r.items.items() if item['kind'] == 'M'
                   and item['payload'].get('scenario_id') == sid and item['payload']['name'] == 'comparison_assets_krw')
        labels.append(label)
        keys.append(key)
        sentences.append(f'[[{label}:v]]의 결과는 [[{key}]]입니다.')
    body = '\n'.join(sentences)
    draft = {'summary': '각 전략의 확인된 결과를 안내합니다.', 'summary_refs': [], 'warnings': [],
             'sections': [{'title': '전략별 계산 결과', 'body': body, 'refs': keys}]}
    out, canonical = _run_actual(state, draft)
    assert canonical['sections'][0]['body'] == body
    assert canonical['sections'][0]['refs'] == [*keys, *labels]
    assert any(r['mode'] == 'scoped_scenario_declarations' for r in out['diagnostics']['draft_recovery'])
    assert out['diagnostics']['recovery_outcome']['delivered']


@pytest.mark.parametrize('case_id,status', [
    ('ADV-COMPACT-V7-04', 'needs_input'), ('ADV-COMPACT-V7-21', 'blocked'),
    ('ADV-FULL-V8-70', 'needs_input'), ('ADV-FULL-V8-71', 'blocked'),
    ('ADV-FULL-V8-72', 'blocked'), ('ADV-FULL-V8-73', 'blocked'),
])
def test_real_boundary_controls_remain_without_answer(case_id, status):
    from agent.node_agents.final_advice_agent.agent import run_final_advice
    from agent.node_agents.final_advice_agent.testing.fixtures import ReplayModel
    from agent_test.final_advice_agent.test_round_2_2 import _state
    model = ReplayModel()
    result = run_final_advice(_state(case_id), model=model)
    assert result['status'] == status and result['final_advice'] is None, result['diagnostics']
    assert model.calls == 0


def test_scenario_headings_prove_scope_from_following_native_results():
    r = scenario_case()
    section = {'title': '계산 결과', 'body': '[[I0001]]:\n[[M0001]]입니다.\n[[I0002]]:\n[[M0002]]입니다.',
               'refs': ['M0001', 'M0002']}
    assert recover_scenario_declarations(r, section, part='body') == ['M0001', 'M0002', 'I0001', 'I0002']
    section['body'] = section['body'].replace('[[M0001]]', '[[M0002]]')
    assert recover_scenario_declarations(r, section, part='body') is None


def test_fallback_may_use_original_valid_summary_declaration():
    r = fact_case()
    draft = {'summary': '[[F0001]]', 'summary_refs': ['F0001'], 'sections': [
        {'title': '조건', 'body': '만 99세 이상입니다.', 'refs': []}], 'warnings': []}
    assert fact_fallback_draft(r, draft) is not None


@pytest.mark.parametrize('prefix,replacement,expected', [
    ('순자산 전망 ', '전망 기간 12개월 (계산 입력)', ('순자산 전망 ', '기간 12개월 (계산 입력)')),
    ('현금 흐름 ', '전망 기간 12개월 (계산 입력)', ('현금 흐름 ', '전망 기간 12개월 (계산 입력)')),
    ('순자산 전망 ', '시나리오 A의 전망 기간 12개월 (계산 입력)',
     ('순자산 전망 ', '시나리오 A의 전망 기간 12개월 (계산 입력)')),
])
def test_period_component_preserves_source_and_scope(prefix, replacement, expected):
    from agent.node_agents.final_advice_agent.tools.reference_semantics import normalize_input_surface
    item = {'context': {'source': 'calculation_input', 'role': 'period', 'label': '전망 기간', 'literal': '12개월'}}
    assert normalize_input_surface(item, prefix, replacement, '') == expected


@pytest.mark.parametrize('body,expected', [
    ('[[C0001]]입니다. [[C0002:v]]입니다.', '함께 확인할 후보는 [[C0001]], [[C0002:v]]입니다.'),
    ('[[C0001:v]]입니다. [[C0001]]입니다. [[C0002]]입니다.', '함께 확인할 후보는 [[C0001]], [[C0002]]입니다.'),
    ('[[C0001]]입니다. [[C0002]] 조건도 확인해야 합니다.', '[[C0001]]입니다. [[C0002]] 조건도 확인해야 합니다.'),
])
def test_candidate_copulas_keep_original_caveat_forms(body, expected):
    from agent.node_agents.final_advice_agent.tools.reference_semantics import contextualize_candidate_lists
    assert contextualize_candidate_lists(body) == expected


def test_real_goal_debt_tie_guidance_has_no_new_winner():
    from agent.node_agents.final_advice_agent.orchestration.preparation import prepare_advice
    from agent.node_agents.final_advice_agent.tools.scoped_recovery import tied_allocation_guidance
    from agent_test.final_advice_agent.test_round_2_2 import _state
    r, comparison, _ = prepare_advice(_state('ADV-FULL-V8-59'))
    before = deepcopy(comparison)
    text = tied_allocation_guidance(r, comparison)
    assert '중간에 활용할 현금' in text and '개인적 우선순위' in text
    assert '우위를 정할 수 없습니다' in text and comparison == before
