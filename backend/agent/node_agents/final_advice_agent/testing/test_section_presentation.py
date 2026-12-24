"""Exercise composition, independent Output Guard replay and public rendering."""
from copy import deepcopy

import pytest

from agent.nodes.output_guard import validate_advice
from agent.nodes.renderer import render_response
from ..agent import prepare_advice, run_final_advice
from ..tools.section_presentation import distinguish_headings
from .fixtures import ReplayModel, case, state, task
from .test_input_and_meaning import make_draft
from .test_round6_scope import nested_state
from .test_semantic_contract import calculation


def savings(amounts, terms=None):
    tasks = [task(f'fund_{i}', 'fund') for i in range(len(amounts))]
    outputs = []
    for t, amount, term in zip(tasks, amounts, terms or [12] * len(tasks), strict=True):
        inputs = {'term_months': term, 'monthly_contribution_krw': amount}
        outputs.append(calculation(t, 'calculate_savings_principal', inputs,
                                   [('principal_krw', amount * term, 'KRW')]))
    return state('각 적금의 납입 원금을 계산해 주세요.', tasks, outputs)


def checked(source, draft=None):
    original = deepcopy(source)
    resolved, _, _ = prepare_advice(source)
    model, drafts = ReplayModel(draft), []
    result = run_final_advice(source, model=model, draft_sink=drafts.append)
    assert result['status'] in ('draft_ready', 'partial'), result['diagnostics']
    assert model.calls == len(drafts) == 1
    advice, issues = validate_advice({**source, 'final_advice': result['final_advice']}, drafts[0])
    assert not issues and advice['validation'] == 'passed'
    response = render_response({**source, 'final_advice': advice})
    assert source == original
    assert response['sections'] == advice['sections']
    fields = {'M': 'metrics', 'C': 'candidate_refs', 'S': 'series_refs', 'F': 'fact_refs',
              'G': 'goal_result_refs', 'A': 'asset_snapshot_refs', 'R': 'roadmap_refs', 'D': 'difference_refs'}
    for item in resolved.items.values():
        if item['kind'] not in fields:
            continue
        payload = item['payload']
        owners = [s for s in response['sections'] if payload in s.get(fields[item['kind']], [])]
        assert owners, payload
        if payload.get('evidence_ref'):
            assert any(payload['evidence_ref'] in s['evidence_refs'] for s in owners)
    return response


@pytest.mark.parametrize('sparse', [True, False])
def test_four_calculations_keep_each_input_result_pair_and_source(sparse):
    amounts = [100000, 200000, 300000, 400000]
    draft = make_draft('[[M0001]]입니다.', ['M0001']) if sparse else None
    r = checked(savings(amounts), draft)
    section, = [s for s in r['sections'] if s['title'] == '원금 계산 내역']
    assert r['answer'].count('납입 원금만 합산') == 1
    assert r['answer'].count('계산 기간 12개월') == 1
    assert r['answer'].count('원금 계산 내역') == 1
    assert len(set(section['evidence_refs'])) == 4
    assert [m['source_task_id'] for m in section['metrics']] == [f'fund_{i}' for i in range(4)]
    for amount in amounts:
        assert f'월 납입액 {amount:,}원 · 원금 {amount * 12:,}원' in section['body']


def test_equal_results_do_not_erase_different_inputs():
    r = checked(savings([100000, 200000], [24, 12]))
    section, = [s for s in r['sections'] if s['title'] == '원금 계산 내역']
    assert '공통 조건' not in section['body']
    assert '100,000원, 계산 기간 24개월' in section['body']
    assert '200,000원, 계산 기간 12개월' in section['body']
    assert len(section['metrics']) == len(section['evidence_refs']) == 2


def test_identical_visible_results_keep_both_proofs():
    r = checked(savings([100000, 100000]))
    section, = [s for s in r['sections'] if s['title'] == '원금 계산 내역']
    assert len(section['metrics']) == len(section['evidence_refs']) == 2
    assert section['body'].count('월 납입액') == 1


def test_disjoint_value_kinds_stay_separate():
    source = savings([100000, 200000])
    source['agent_results']['fund_1']['data']['metrics'][0]['value_kind'] = 'planned'
    r = checked(source)
    sections = [s for s in r['sections'] if '계산 내역' in s['title']]
    assert len({s['title'] for s in sections}) == 2
    assert all(len(s['metrics']) == 1 for s in sections)


@pytest.mark.parametrize('duplicate', [True, False])
def test_keep_scenario_boundaries_and_comparisons(duplicate):
    r = checked(nested_state(duplicate=duplicate))
    assert any('comparison' in s for s in r['sections'])
    for section in r['sections']:
        if section['title'].startswith(('기존안 ·', '변경안 ·')):
            assert len({m['scenario_id'] for m in section['metrics']}) == 1
    assert len({s['title'] for s in r['sections']}) == len(r['sections'])


def test_product_and_policy_rosters_keep_native_order_and_one_notice():
    r = checked(case('mixed'), make_draft('[[M0001]]입니다.', ['M0001']))
    lists = [s for s in r['sections'] if s['title'].startswith('조회 후보 목록')]
    assert [s['title'] for s in lists] == ['조회 후보 목록 · 금융상품', '조회 후보 목록 · 정책']
    assert r['answer'].count('실제 개인별 자격') == 1
    assert [[c['source_task_id'] for c in s['candidate_refs']] for s in lists] == [
        ['product', 'product'], ['policy']]
    assert len(r['candidate_cards']) == 3


@pytest.mark.parametrize('title', ['요청한 조회 정보', '검증된 추가 근거'])
def test_disambiguate_without_collapsing_distinct_evidence(title):
    rows = [{'title': title, 'body': '내용', 'evidence_refs': [ref]} for ref in ('a', 'b')]
    distinguish_headings(rows)
    assert [row['title'] for row in rows] == [title + ' (1/2)', title + ' (2/2)']
    assert [row['evidence_refs'] for row in rows] == [['a'], ['b']]
