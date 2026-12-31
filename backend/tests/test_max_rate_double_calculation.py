"""최고금리 순으로 고른 후보는 기본금리·우대 충족 최고금리 두 기준으로 만기액을 계산한다."""
from datetime import date

import pytest

from agent.node_agents.fund_agent.runtime.agent import run_fund_agent
from agent.candidates.fanout import SOURCE, _child_id, project_candidate_input
from agent.nodes.review_common import _check_provenance
from tests.test_goal_candidate_allocation import metric, setup

MAX_DESC = [{'field': 'max_rate', 'direction': 'desc'}, {'field': 'base_rate', 'direction': 'desc'}]


def ranked(goal, term, base, top, sort):
    state, task, request = setup(goal, term, base)
    source = task['candidate_scope']['source_task_id']
    data = request['upstream_results'][source]['data']
    candidate = data['candidates'][0]
    option = candidate['key_attributes']['rate_options'][0]
    if top is not None:
        ref = f'neo4j:RateOption:{goal}#max_rate'
        option['max_rate'] = metric(top, '%/year', ref)
        option['max_rate_basis'] = 'advertised_max_rate'
        candidate['evidence_refs'].append(ref)
        request['upstream_results'][source]['evidence_refs'].append(ref)
    if sort is not None:
        data['search_meta']['executed_spec'] = {'mode': 'recommendations', 'sort': sort}
    # 그래프와 같이 실제 후보 작업 ID로, 후보 하나만 남긴 투영본을 Fund에 넘긴다.
    scope = task['candidate_scope']
    child = _child_id(scope['template_task_id'], source, scope['candidate_id'], scope['rate_option_id'])
    state['execution_plan']['tasks'][-1].update(task_id=child, **{SOURCE: source})
    task.update(task_id=child, **{SOURCE: source})
    request['task_id'] = child
    request['upstream_results'] = project_candidate_input(task, request['upstream_results'], 1)
    return state, task, request


def bases(out):
    return [c['data'].get('rate_basis') or next((p.get('rate_basis') for p in c['provenance'] if p.get('rate_basis')), None)
            for c in out['data']['calculations']]


def test_max_sorted_candidate_is_calculated_at_both_rates():
    # 200,000 x 6 months, opening-day payments: interest = 200,000 x r x 21/12.
    state, task, request = ranked('goal_1', 6, 2.4, 5.2, MAX_DESC)
    out = run_fund_agent(request, model=None, as_of=date(2026, 11, 30))
    assert out['status'] == 'completed'
    calcs = out['data']['calculations']
    assert len(calcs) == 2
    assert sorted(bases(out)) == ['base_rate', 'max_rate']
    interest = {b: c['data']['gross_interest_krw'] for b, c in zip(bases(out), calcs)}
    assert interest == {'base_rate': 8400, 'max_rate': 18200}
    state['agent_results'][task['task_id']] = out
    assert _check_provenance(state, task, out) == []


@pytest.mark.parametrize('top,sort', [
    (2.4, MAX_DESC),                                     # 두 금리가 같으면 한 번
    (5.2, None),                                         # 요청된 정렬 없음(기본 순서)
    (5.2, [{'field': 'base_rate', 'direction': 'desc'}]),  # 기본금리 순
    (None, MAX_DESC),                                    # 최고금리 공시 없음
])
def test_other_candidates_are_calculated_once(top, sort):
    _, _, request = ranked('goal_1', 6, 2.4, top, sort)
    out = run_fund_agent(request, model=None, as_of=date(2026, 11, 30))
    assert out['status'] == 'completed'
    calc, = out['data']['calculations']
    assert calc['data']['gross_interest_krw'] == 8400


@pytest.mark.parametrize('text, expected', [
    ('기본금리와 최고금리를 비교해줘', {'base_rate', 'max_rate'}),
    ('기본금리 말고 최고금리로 부탁해', {'max_rate'}),
    ('최고금리로 가입했어요. 이번 적금은 기본금리로 계산해줘', {'base_rate'}),
    ('최대 금리로 계산하지 말고 기본 금리 기준으로 해줘', {'base_rate'}),
    ('최고금리 연 3.5%로 계산해줘', {'max_rate'}),
    ('기존 상품은 최고금리였어.', set()),
])
def test_maturity_rate_evidence(text, expected):
    from agent.consultation.maturity_rates import maturity_rate_bases

    assert maturity_rate_bases([text]) == expected


def test_excluded_maximum_is_not_reintroduced_by_sort():
    _, _, request = ranked('goal_1', 6, 2.4, 5.2, MAX_DESC)
    request['source_quotes'] = ['최고금리는 빼고 계산해줘']
    out = run_fund_agent(request, model=None, as_of=date(2026, 11, 30))
    assert bases(out) == ['base_rate']
