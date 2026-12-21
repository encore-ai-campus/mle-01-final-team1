"""Offline State handoff tests. Native LangGraph tests live in a separate file."""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor

import pytest

from agent.graph.execution_policy import ExecutionBudget
from agent.node_agents.reflection.contracts import Settings
from agent.node_agents.reflection.node import evaluate_stage, take_advisory, _may_need_preparation
from test_adaptive_reflection import fixture, single, FakeReviewer, issue, QUESTION, SIMPLE, context_size

ACTIVE = Settings('active', 'fixture', 5)
SHADOW = Settings('shadow', 'fixture', 5)


def prepare_fixture(data):
    state, resolved, context = data
    state['consultation_id'] = 'consultation_fixture'
    state['turn_id'] = 'turn_fixture'
    for t in state['execution_plan']['tasks']:
        t.update(status='completed', run_id='run_' + t['task_id'])
    state['agent_results'] = deepcopy(resolved.accepted)
    state['review_results'] = {t['task_id']: {'target_run_id': t['run_id'], 'acceptance': {'status': 'passed'}}
                               for t in state['execution_plan']['tasks']}
    return state, resolved, context


def budget():
    return ExecutionBudget(seconds=120, max_calls=5, terminal_seconds=15, terminal_calls=1)


def execute(data, *, mode=ACTIVE, fake=None, request_budget=None, prepare=None, **kwargs):
    state, resolved, context = data
    fake = fake or FakeReviewer(issue())
    return evaluate_stage(state, settings=mode, reviewer=fake,
                          budget=request_budget if request_budget is not None else budget(),
                          prepare=prepare or (lambda state, general: (resolved, None, context)),
                          validate_context=context_size, **kwargs)


def forbidden(*args, **kwargs):
    pytest.fail('Optional preparation must not run')


def test_stage_active_does_not_mutate_native_state_and_binds_to_turn():
    data = prepare_fixture(fixture())
    state = data[0]
    before = deepcopy(state)
    fake = FakeReviewer(issue())
    handoff, diag = execute(data, fake=fake)
    assert fake.calls == 1 and diag['execution'] == 'reviewed' and diag['hint_staged']
    assert state == before
    assert set(handoff) == {'identity', 'review'}
    merged = {**state, 'reflection_advisory': handoff}
    advisory = take_advisory(merged)
    assert advisory == handoff['review']
    advisory['findings'].clear()
    assert handoff['review']['findings']
    assert QUESTION not in str(diag)  # operational report does not contain raw quotes


@pytest.mark.parametrize('change', ['turn', 'consultation', 'revision', 'run', 'status', 'scenario', 'repair', 'no_plan'])
def test_stale_advisory_cannot_cross_turn_or_execution(change):
    data = prepare_fixture(fixture())
    handoff, _ = execute(data)
    state = deepcopy(data[0]); state['reflection_advisory'] = handoff
    if change == 'turn': state['turn_id'] = 'other_turn'
    elif change == 'consultation': state['consultation_id'] = 'other_consultation'
    elif change == 'revision': state['execution_plan']['revision'] += 1
    elif change == 'run': state['execution_plan']['tasks'][0]['run_id'] = 'rerun'
    elif change == 'status': state['execution_plan']['tasks'][0]['status'] = 'failed'
    elif change == 'scenario': state['execution_plan']['tasks'][0]['scenario_id'] = 'other_branch'
    elif change == 'repair': state['workflow_report']['advice_attempts'] = 1
    else: state['execution_plan'] = None
    assert take_advisory(state) is None


def test_malformed_null_identity_does_not_authorize_hint():
    assert take_advisory({'reflection_advisory': {'identity': None,
                         'review': {'schema_version': 'reflection.v1', 'findings': [{}]}}}) is None


@pytest.mark.parametrize('kwargs,reason', [
    ({'mode': Settings('off')}, None),
    ({'general': True}, 'GENERAL_ROUTE'),
    ({'fast_path': True}, 'PUBLIC_RATE_FAST_PATH'),
    ({'preflight': lambda _: False}, 'NO_ADDITIONAL_REVIEW_NEEDED'),
    ({'request_budget': ExecutionBudget(seconds=120, max_calls=1)}, 'FINAL_ADVICE_RESERVE'),
])
def test_fast_paths_do_not_repeat_native_preparation(kwargs, reason):
    fake = FakeReviewer(issue())
    handoff, diag = execute(prepare_fixture(single()), fake=fake, prepare=forbidden, **kwargs)
    assert handoff is None and fake.calls == 0
    assert (diag['reason'] if diag is not None else None) == reason


def test_unaccepted_state_does_not_call_native_preparation():
    data = prepare_fixture(fixture())
    data[0]['review_results'] = {}
    handoff, diag = execute(data, prepare=forbidden)
    assert handoff is None and diag['reason'] == 'NO_ACCEPTED_RESULTS'


def test_shadow_never_hands_off_findings():
    handoff, diag = execute(prepare_fixture(fixture()), mode=SHADOW)
    assert handoff is None and diag['finding_count'] == 1 and not diag['hint_staged']


def test_prepare_exception_nonblocking():
    def fail(*args, **kwargs):
        raise RuntimeError('private input')
    handoff, diag = execute(prepare_fixture(fixture()), prepare=fail)
    assert handoff is None and diag['execution'] == 'unavailable'
    assert 'private input' not in str(diag)


@pytest.mark.parametrize('fake', [FakeReviewer(fail=True), FakeReviewer({'assessment': 'bad', 'findings': []})])
def test_review_failure_nonblocking(fake):
    handoff, diag = execute(prepare_fixture(fixture()), fake=fake)
    assert handoff is None and diag['execution'] == 'unavailable' and fake.calls == 1


def test_retry_does_not_call_preparation_or_reviewer():
    data = prepare_fixture(fixture()); data[0]['workflow_report']['advice_attempts'] = 1
    fake = FakeReviewer(issue())
    handoff, diag = execute(data, fake=fake, prepare=forbidden)
    assert handoff is None and diag['reason'] == 'ADVICE_REPAIR' and fake.calls == 0


def test_preflight_considers_original_question_not_form_reply():
    data = prepare_fixture(single())
    s = data[0]
    s['consultation_context'] = {'original_query': SIMPLE}
    assert not _may_need_preparation(s, question_reader=lambda _: SIMPLE + '\n추가 답변: 월 50만원 그리고 3년')
    assert _may_need_preparation({**s, 'consultation_context': {}}, question_reader=lambda _: QUESTION)


def test_single_task_multiple_goal_references_are_admitted():
    state = prepare_fixture(single())[0]
    state['agent_results'] = {'loan': {'data': {'metrics': [{'goal_ref': 'g1'}, {'goal_ref': 'g2'}]}}}
    assert _may_need_preparation(state, question_reader=forbidden)


def test_parallel_invocations_do_not_share_advisories():
    def call(i):
        data = prepare_fixture(fixture())
        data[0]['turn_id'] += str(i)
        fake = FakeReviewer(issue())
        handoff, diag = execute(data, fake=fake)
        return data[0], handoff, diag
    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = list(pool.map(call, range(2)))
    assert a[1]['identity'] != b[1]['identity']
    assert take_advisory({**a[0], 'reflection_advisory': b[1]}) is None
    assert take_advisory({**b[0], 'reflection_advisory': a[1]}) is None


def test_each_goal_coordination_cue_not_hidden_by_single_task():
    state = prepare_fixture(single())[0]
    assert _may_need_preparation(state, question_reader=lambda _: '두 목표를 위해 각각 필요한 저축액을 알려줘')


def test_injected_advice_model_never_calls_live_review(monkeypatch):
    from agent.node_agents.reflection import agent
    monkeypatch.setenv('SUPERVISOR_PLANNING_MODEL', 'configured-fixture')
    monkeypatch.setenv('OPENAI_API_KEY', 'test-only-not-a-real-key')
    monkeypatch.setattr(agent, 'OpenAIReflectionModel', forbidden)
    state, _, _ = prepare_fixture(fixture())
    handoff, diag = evaluate_stage(state, budget=budget(), prepare=forbidden, allow_live_model=False)
    assert handoff is None and diag['reason'] == 'OFFLINE_MODEL_INJECTED'
    assert diag['model_attempts'] == 0 and diag['mode'] == 'active'


def test_explicit_offline_reviewer_still_runs_in_injected_advice_graph():
    handoff, diag = execute(prepare_fixture(fixture()), allow_live_model=False)
    assert handoff is not None and diag['execution'] == 'reviewed'
