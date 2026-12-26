"""Keeping an existing savings contract while adding a new one: the plan also
states the kept contract's paid-to-date and full-term principal. Offline only."""
import pytest

from agent.consultation.scope import EXISTING_MARKER, project_inputs
from agent.node_agents.fund_agent import run_fund_agent

from test_prepared_template_routes import _supervise


def _plan(question):
    sup, state = _supervise(question)
    out = sup.run(state, use_graph=False)
    assert out.next_node == 'plan_validator' and sup.template_gate['decision'] == 'direct'
    return state, {t['task_id']: t for t in out.update['execution_plan']['tasks']}


def _run(state, task, question):
    request = {'task_id': task['task_id'], 'run_id': 'run_existing', 'plan_revision': 1,
               'scenario_id': task['scenario_id'], 'objective': task['objective'],
               'user_query': question, 'profile_view': {}, 'source_quotes': [question],
               'consultation_inputs': project_inputs(state, task, {})}
    return run_fund_agent(request, model=None)


CASES = [
    ('강남구 사는 30살이에요. 월급은 320만 원이에요. 지금 하나 적금에 매월 50만 원씩 10개월째 넣고 있고 계약 기간은 3년이에요. '
     '이건 그대로 유지하고 싶고, 추가로 매달 15만 원을 6개월 동안 넣을 적금을 추천해 주세요.', 5_000_000, 18_000_000, '15만 원'),
    ('부산에 사는 29살입니다. 현재 국민 자유적금에 매달 40만 원씩 4개월째 납입 중이고 계약기간은 1년이에요. '
     '해지하지 않고 유지하면서 추가로 매달 10만 원을 더 저축하려고 하는데 어떤 적금이 좋을까요?', 1_600_000, 4_800_000, '10만 원'),
]


@pytest.mark.parametrize(('question', 'paid', 'total', 'new_quote'), CASES)
def test_kept_contract_paid_and_full_term_principal(question, paid, total, new_quote):
    state, tasks = _plan(question)
    existing = tasks.pop('intake__template_existing')
    assert existing['agent'] == 'fund' and existing['depends_on'] == [] and existing['objective'].startswith(EXISTING_MARKER)
    # The new-savings work is unchanged and never reuses the kept contract.
    assert set(tasks) == {'new_search', 'new_candidate'} and new_quote in tasks['new_candidate']['objective']
    out = _run(state, existing, question)
    assert out['status'] == 'completed', out
    principals = {r['alias']: r['data']['principal_krw'] for r in out['data']['calculations']}
    assert principals == {'existing_paid_principal': paid, 'existing_total_principal': total}
    assert all(r['tool'] == 'calculate_savings_principal' for r in out['data']['calculations'])


def test_unquoted_contract_terms_add_no_existing_task():
    # No elapsed period: the paid principal cannot be stated, so no extra task.
    question = ('지금 하나 적금에 매월 50만 원씩 넣고 있고 계약 기간은 3년이에요. '
                '이건 그대로 유지하고 싶고, 추가로 매달 15만 원을 넣을 적금을 추천해 주세요.')
    sup, state = _supervise(question)
    out = sup.run(state, use_graph=False)
    tasks = {t['task_id'] for t in (out.update.get('execution_plan') or {}).get('tasks') or []}
    assert 'intake__template_existing' not in tasks


def test_answer_states_both_kept_contract_principals():
    from agent.node_agents.final_advice_agent.agent import prepare_advice
    from agent.node_agents.final_advice_agent.testing.fixtures import task, product, state
    from agent.node_agents.final_advice_agent.testing.test_input_and_meaning import make_draft
    from agent.node_agents.final_advice_agent.testing.test_semantic_contract import SemanticContractTests, direct, prose
    question, paid, total, _ = CASES[1]
    scoped, tasks = _plan(question)
    existing = {**tasks['intake__template_existing'], 'run_id': 'run_existing', 'status': 'completed'}
    search = task('new_search', 'product')
    s = direct(state(question, [search, existing], [product(search), _run(scoped, existing, question)]), 'maintain_and_add')
    resolved, _, ctx = prepare_advice(s)
    principals = {resolved.items[k]['payload']['value'] for k in ctx['semantic_contract']['primary_refs']}
    assert {paid, total} <= principals
    # Even when the model mentions only a candidate, both principals are delivered and named apart.
    advice, _, _ = SemanticContractTests().run_guarded(s, make_draft('[[C0001]]를 검토할 수 있습니다.', ['C0001']))
    text = prose(advice)
    assert f'현재까지 납입 원금 {paid:,}원' in text and f'만기 시 총 납입 원금 {total:,}원' in text


def test_full_graph_answer_separates_kept_and_new_principal():
    from tests.test_template_scoped_inputs import choose, run_graph
    question = ('현재 하나 청년적금에 매월 25만원씩 넣고 있고 36개월짜리인데 8개월째 납입 중이야. '
                '이건 해지하지 않고 그대로 두면서 추가로 매달 10만원씩 12개월 넣을 적금을 추천해줘.')
    result, _ = run_graph(question, choose(('maintain_and_add', question)))
    assert result['final_advice']['validation'] == 'passed'
    answer = result['workflow_report']['response']['answer']
    assert '현재까지 납입 원금 2,000,000원' in answer
    assert '만기 시 총 납입 원금 9,000,000원' in answer
    assert '1,200,000원' in answer  # the new savings principal stays separate
