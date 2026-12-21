"""Isolated, offline tests. No search, DB, supervisor or external model calls."""
from copy import deepcopy
from io import BytesIO
import json
from types import SimpleNamespace

import pytest

from agent.graph.execution_policy import ExecutionBudget, budget_scope
from agent.node_agents.reflection.agent import review_for_advice
from agent.node_agents.reflection.context import detect_risks, project
from agent.node_agents.reflection.contracts import MAX_INPUT_BYTES, InvalidReview, Settings, validate_review
from agent.node_agents.reflection import reviewer as transport


QUESTION = '기존 대출 이자를 줄이면서 결혼 자금을 마련할 수 있을까?'
SIMPLE = '앞으로의 자산 변화가 궁금해.'
ACTIVE = Settings('active', 'test-model', 5)


def fixture(question=QUESTION, *, tasks=None, scenarios=None, groups=None, comparison='not_requested', goals=None):
    if tasks is None:
        tasks = [{'task_id': 'loan', 'agent': 'fund', 'objective': '대출 이자 비교',
                  'depends_on': [], 'scenario_id': None},
                 {'task_id': 'saving', 'agent': 'fund', 'objective': '저축 결과',
                  'depends_on': [], 'scenario_id': None}]
    tasks = deepcopy(tasks)
    state = {'execution_plan': {'revision': 1, 'tasks': tasks}, 'workflow_report': {}}
    coverage = []
    items = {}
    refs = []
    accepted = {}
    for n, task in enumerate(tasks, 1):
        tid, sid = task['task_id'], task.get('scenario_id')
        status = task.pop('test_coverage', 'covered')
        coverage.append({'task_id': tid, 'scenario_id': sid, 'status': status,
                         'reason_codes': ['FUND_PARTIAL_CALCULATION'] if status == 'partial' else []})
        if status == 'unavailable' or status == 'excluded':
            continue
        key = f'M{n:04d}'
        items[key] = {'kind': 'M', 'payload': {'source_task_id': tid, 'scenario_id': sid}}
        refs.append({'ref': key, 'kind': 'M', 'name': 'verified_metric', 'value': n * 100,
                     'scenario_id': sid, 'unit': 'KRW'})
        accepted[tid] = {'data': 'native_result'}
    context = {'mode': 'analysis', 'question': question, 'intent': {}, 'references': refs,
               'scenarios': scenarios or [], 'comparison': {'status': comparison},
               'objective_coverage': {'status': 'covered', 'tasks': coverage, 'goals': goals or []},
               'input_conditions': []}
    resolved = SimpleNamespace(items=items, accepted=accepted, general=False, info_template=None,
                               advice_hierarchy={'branches': groups or []})
    return state, resolved, context


def single(question=SIMPLE, **kwargs):
    return fixture(question, tasks=[{'task_id': 'loan', 'agent': 'fund', 'objective': '계산',
                                      'scenario_id': None, 'depends_on': []}], **kwargs)


def issue(kind='objective_gap', quote=QUESTION, tasks=None, refs=None):
    return {'assessment': 'possible_issue', 'findings': [{'type': kind, 'question_quote': quote,
                                                           'task_refs': tasks or [], 'evidence_refs': refs or []}]}


def no_issue():
    return {'assessment': 'no_issue_detected', 'findings': []}


class FakeReviewer:
    def __init__(self, raw=None, fail=False):
        self.raw = no_issue() if raw is None else raw
        self.fail = fail
        self.calls = 0
        self.usage = {'input_tokens': 60, 'output_tokens': 15, 'total_tokens': 75}
        self.projection = None

    def invoke(self, projection, risks, *, timeout):
        self.calls += 1
        self.projection = projection
        if self.fail:
            raise TimeoutError('private exception text')
        return deepcopy(self.raw)


def budget():
    return ExecutionBudget(seconds=120, max_calls=5, terminal_seconds=15, terminal_calls=1)


def context_size(context):
    return len(json.dumps(context, ensure_ascii=False).encode())


def execute(inputs, reviewer=None, *, settings=ACTIVE, request_budget=None, validator=context_size):
    return review_for_advice(*inputs, settings=settings, reviewer=reviewer,
                             budget=request_budget if request_budget is not None else budget(),
                             validate_context=validator)


def test_explicit_disabled_fixture_is_exact_legacy_context():
    data = fixture()
    fake = FakeReviewer()
    ctx, diag = review_for_advice(*data, reviewer=fake, budget=budget(), settings=Settings('off'))
    assert ctx is data[2] and diag is None and fake.calls == 0


def test_single_verified_calculation_zero_calls():
    data = single()
    fake = FakeReviewer()
    ctx, diag = execute(data, fake)
    assert ctx is data[2] and fake.calls == 0
    assert diag['execution'] == 'skipped' and 'verdict' not in diag


def test_compound_request_not_hidden_by_single_task():
    data = single(QUESTION)
    fake = FakeReviewer(issue())
    ctx, diag = execute(data, fake)
    assert fake.calls == 1 and 'POSSIBLE_OBJECTIVE_GAP' in diag['trigger_codes']
    assert diag['hint_applied'] and ctx['reflection_review']['findings'][0]['action'] == 'check_requested_coverage'


def test_candidate_fanout_counts_logical_tasks_not_physical_children():
    tasks = [{'task_id': f'fund_{n}', 'agent': 'fund', 'objective': '후보 계산',
              'scenario_id': None, 'depends_on': [], 'candidate_scope': {'template_task_id': 'fund'}}
             for n in range(3)]
    data = fixture(SIMPLE, tasks=tasks)
    assert detect_risks(project(*data)) == []
    fake = FakeReviewer()
    assert execute(data, fake)[1]['execution'] == 'skipped'
    assert fake.calls == 0


def test_bound_recipe_not_counted_as_multiple_objectives():
    tasks = [{'task_id': 'p', 'agent': 'product', 'objective': '조회', 'scenario_id': None, 'depends_on': []},
             {'task_id': 'f', 'agent': 'fund', 'objective': '계산', 'scenario_id': None, 'depends_on': ['p']}]
    groups = [{'scenario_id': None, 'evaluations': [{'binding': 'explicit', 'template_id': 'recipe', 'task_ids': ['p', 'f']}]}]
    assert detect_risks(project(*fixture(SIMPLE, tasks=tasks, groups=groups))) == []


def test_multiple_objectives_and_combined_dependencies():
    data = fixture(SIMPLE)
    data[0]['execution_plan']['tasks'].append({'task_id': 'joint', 'agent': 'fund', 'objective': '종합',
                                                'scenario_id': None, 'depends_on': ['loan', 'saving']})
    data[2]['objective_coverage']['tasks'].append({'task_id': 'joint', 'status': 'partial'})
    codes = detect_risks(project(*data))
    assert 'MULTIPLE_OBJECTIVES' in codes and 'COMBINED_STRATEGY' in codes


def test_candidate_fanout_dependency_not_combined_strategy():
    tasks = [{'task_id': 'root', 'agent': 'product', 'objective': '후보 조회', 'scenario_id': None, 'depends_on': []}]
    tasks += [{'task_id': f'f{n}', 'agent': 'fund', 'objective': '후보 계산', 'scenario_id': None,
               'depends_on': ['root'], 'candidate_scope': {'template_task_id': 'fund'}} for n in range(3)]
    tasks.append({'task_id': 'aggregate', 'agent': 'fund', 'objective': '결과 정리', 'scenario_id': None,
                  'depends_on': ['f0', 'f1', 'f2']})
    assert detect_risks(project(*fixture(SIMPLE, tasks=tasks))) == []


def scenario_fixture(status):
    tasks = [{'task_id': sid, 'agent': 'fund', 'objective': '전략 계산', 'scenario_id': sid, 'depends_on': []}
             for sid in ('keep', 'switch')]
    scenarios = [{'id': sid, 'label': sid} for sid in ('keep', 'switch')]
    return fixture('기존 계약 유지와 전환 중 무엇이 나을까?', tasks=tasks, scenarios=scenarios, comparison=status)


def test_comparable_scenario_gets_one_review():
    data = scenario_fixture('comparable_metrics')
    fake = FakeReviewer()
    _, diag = execute(data, fake)
    assert fake.calls == 1 and diag['trigger_codes'] == ['SCENARIO_SYNTHESIS']
    assert diag['verdict'] == 'no_issue_detected' and not diag['hint_applied']


def test_already_rejected_scenario_comparison_is_not_repeated():
    fake = FakeReviewer()
    _, diag = execute(scenario_fixture('not_comparable'), fake)
    assert fake.calls == 0 and diag['reason'] == 'NO_ADDITIONAL_REVIEW_NEEDED'


def test_multiple_goals_trigger_review():
    data = single(goals=[{'goal_ref': 'g1', 'status': 'covered'}, {'goal_ref': 'g2', 'status': 'unavailable'}])
    assert 'MULTIPLE_GOALS' in detect_risks(project(*data))


def test_followup_form_does_not_create_compound_signal():
    data = single(SIMPLE + '\n추가 답변: 월 50만 원 그리고 3년')
    data[0]['consultation_context'] = {'original_query': SIMPLE}
    assert detect_risks(project(*data)) == []


def test_known_partial_single_scope_is_not_rejected_or_reviewed():
    data = single()
    data[2]['objective_coverage']['status'] = 'partial'
    data[2]['objective_coverage']['tasks'][0]['status'] = 'partial'
    ctx, diag = execute(data, FakeReviewer())
    assert ctx is data[2] and diag['execution'] == 'skipped'


def test_no_verified_results_skips_without_claiming_reviewed():
    data = fixture()
    data[1].accepted = {}
    ctx, diag = execute(data, FakeReviewer())
    assert ctx is data[2] and diag['reason'] == 'NO_USABLE_REFERENCES' and 'verdict' not in diag


def test_general_skips():
    data = fixture()
    data[2]['mode'] = 'general'
    assert execute(data, FakeReviewer())[1]['reason'] == 'GENERAL_ROUTE'


def test_advice_repair_never_calls_again():
    data = fixture()
    data[0]['workflow_report']['advice_attempts'] = 1
    fake = FakeReviewer()
    assert execute(data, fake)[1]['reason'] == 'ADVICE_REPAIR'
    assert fake.calls == 0


def test_no_request_budget_no_call():
    fake = FakeReviewer()
    _, diag = review_for_advice(*fixture(), settings=ACTIVE, reviewer=fake)
    assert diag['execution'] == 'budget_skipped' and fake.calls == 0


@pytest.mark.parametrize('budget_kwargs', [
    {'seconds': 120, 'max_calls': 2, 'terminal_seconds': 15, 'terminal_calls': 1},
    {'seconds': 120, 'max_calls': 1},
    {'seconds': 5, 'max_calls': 5},
])
def test_protects_final_answer_capacity_even_without_configured_reserve(budget_kwargs):
    request_budget = ExecutionBudget(**budget_kwargs)
    if request_budget.max_calls == 2:
        request_budget.reserve('work', 1)
    fake = FakeReviewer()
    old = request_budget.report()['llm_calls']
    _, diag = execute(fixture(), fake, request_budget=request_budget)
    assert diag['execution'] == 'budget_skipped' and fake.calls == 0
    assert request_budget.report()['llm_calls'] == old
    assert request_budget.report()['budget_error'] is None


def test_model_not_configured_is_nonblocking(monkeypatch):
    monkeypatch.delenv('OPENAI_API_KEY', raising=False)
    ctx, diag = execute(fixture(), settings=Settings('active', '', 5))
    assert 'reflection_review' not in ctx and diag['reason'] == 'MODEL_NOT_CONFIGURED'


def test_shadow_does_not_alter_advice_context():
    data = fixture()
    fake = FakeReviewer(issue())
    ctx, diag = execute(data, fake, settings=Settings('shadow', 'fake', 5))
    assert fake.calls == 1 and ctx is data[2] and diag['finding_count'] == 1
    assert diag['reason'] == 'SHADOW_MODE' and not diag['hint_applied']


def test_valid_active_hints_preserve_all_authoritative_data_and_do_not_leak_diagnostics():
    data = fixture()
    old = deepcopy(data)
    fake = FakeReviewer(issue('combination_uncertain', tasks=['loan', 'saving'], refs=['M0001', 'M0002']))
    ctx, diag = execute(data, fake)
    assert fake.calls == 1 and diag['hint_applied']
    assert ctx is not data[2] and {k: v for k, v in ctx.items() if k != 'reflection_review'} == data[2]
    assert data == old
    assert diag['usage']['total_tokens'] == 75
    assert QUESTION not in json.dumps(diag, ensure_ascii=False)
    assert 'M0001' not in json.dumps(diag)
    assert ctx['reflection_review']['findings'][0]['action'] == 'clarify_unverified_combination'


@pytest.mark.parametrize('raw', [
    {'assessment': 'no_issue_detected', 'findings': [{'type': 'objective_gap'}]},
    {'assessment': 'possible_issue', 'findings': []},
    issue(quote='사용자가 요구하지 않은 비상금'),
    issue(tasks=['forged-task']),
    issue(tasks=['loan'], refs=['M9999']),
    issue(tasks=['loan'], refs=['M0002']),
    issue('scope_mismatch'),
    issue('combination_uncertain', tasks=['loan'], refs=['M0001']),
    issue('unsupported_action'),
    {'assessment': 'possible_issue', 'findings': [{'type': 'objective_gap', 'question_quote': QUESTION,
                                                   'task_refs': [], 'evidence_refs': [], 'action': 'reject'}]},
])
def test_invalid_review_never_blocks_original_context(raw):
    data = fixture()
    ctx, diag = execute(data, FakeReviewer(raw))
    assert ctx is data[2] and diag['execution'] == 'unavailable'
    assert diag['reason'] == 'INVALID_REVIEW_OUTPUT' and 'verdict' not in diag


def test_known_gap_and_duplicate_findings_suppressed():
    data = fixture()
    data[2]['objective_coverage']['tasks'][0]['status'] = 'partial'
    projection = project(*data)
    known = issue(tasks=['loan'])['findings'][0]
    new = issue()['findings'][0]
    verdict, findings, suppressed = validate_review({'assessment': 'possible_issue', 'findings': [known, new, new]}, projection)
    assert verdict == 'possible_issue' and len(findings) == 1 and suppressed == 2


def test_known_noncomparable_cross_scenario_finding_suppressed():
    data = scenario_fixture('not_comparable')
    raw = issue('combination_uncertain', quote=data[2]['question'], tasks=['keep', 'switch'], refs=['M0001', 'M0002'])
    verdict, findings, suppressed = validate_review(raw, project(*data))
    assert verdict == 'no_issue_detected' and not findings and suppressed == 1


def test_uncertain_is_not_a_rejection_or_clean_pass():
    data = fixture()
    ctx, diag = execute(data, FakeReviewer({'assessment': 'uncertain', 'findings': []}))
    assert ctx is data[2] and diag['verdict'] == 'uncertain'


def test_exception_fails_open_without_echoing_private_error():
    data = fixture()
    fake = FakeReviewer(fail=True)
    ctx, diag = execute(data, fake)
    assert ctx is data[2] and diag['execution'] == 'unavailable' and fake.calls == 1
    assert 'private exception text' not in json.dumps(diag)


def test_projection_limit_skips_without_sampling_or_model_call():
    data = fixture(QUESTION + '가' * MAX_INPUT_BYTES)
    fake = FakeReviewer()
    ctx, diag = execute(data, fake)
    assert ctx is data[2] and diag['reason'] == 'PROJECTION_LIMIT' and fake.calls == 0


def test_owner_mismatch_is_not_new_financial_error():
    data = fixture()
    data[1].items['M0001']['payload']['scenario_id'] = 'different_scenario'
    ctx, diag = execute(data, FakeReviewer())
    assert ctx is data[2] and diag['reason'] == 'REFERENCE_OWNER_UNAVAILABLE'


def test_projection_uses_typed_conditions_but_not_raw_profile_or_schedules():
    data = fixture()
    data[0]['financial_profile'] = {'private': 'SECRET_PROFILE'}
    data[2]['references'][0]['schedule'] = ['PRIVATE_SCHEDULE']
    data[2]['input_conditions'] = [{'field': 'term_months', 'value_text': '12개월', 'source_task_id': 'loan'}]
    projected = project(*data)
    raw = json.dumps(projected, ensure_ascii=False)
    assert 'SECRET_PROFILE' not in raw and 'PRIVATE_SCHEDULE' not in raw
    assert projected['input_conditions'][0]['value_text'] == '12개월'


def test_advice_context_size_failure_does_not_change_existing_answer():
    data = fixture()
    def reject_extra(_):
        raise ValueError('context limit')
    ctx, diag = execute(data, FakeReviewer(issue()), validator=reject_extra)
    assert ctx is data[2] and diag['execution'] == 'reviewed'
    assert diag['reason'] == 'HINT_CONTEXT_LIMIT' and not diag['hint_applied']


def test_mutating_injected_reviewer_cannot_change_authoritative_projection():
    data = fixture()
    old = deepcopy(data)
    class Mutator:
        def invoke(self, projection, risks, *, timeout):
            projection['question'] = '새로운 허위 질문입니다.'
            return issue(quote=projection['question'])
    ctx, diag = execute(data, Mutator())
    assert ctx is data[2] and data == old
    assert diag['reason'] == 'INVALID_REVIEW_OUTPUT'


def test_schema_rejects_too_many_findings():
    raw = issue()
    raw['findings'] *= 5
    with pytest.raises(InvalidReview):
        validate_review(raw, project(*fixture()))


def test_real_transport_reserves_one_work_call_and_keeps_final_answer_slot(monkeypatch):
    calls = []
    response = {'status': 'completed', 'usage': {'input_tokens': 50, 'output_tokens': 10, 'total_tokens': 60},
                'output': [{'type': 'function_call', 'name': 'submit_review', 'arguments': json.dumps(no_issue())}]}
    def opener(req, timeout):
        calls.append((json.loads(req.data), timeout))
        return BytesIO(json.dumps(response).encode())
    monkeypatch.setattr(transport, 'urlopen', opener)
    monkeypatch.setenv('LANGFUSE_ENABLED', 'false')
    monkeypatch.setenv('REFLECTION_REASONING_EFFORT', 'invalid-legacy-setting')
    req_budget = ExecutionBudget(seconds=120, max_calls=2, terminal_seconds=15, terminal_calls=1)
    ctx, diag = execute(fixture(), transport.OpenAIReflectionModel('fake-key', 'fake-model'), request_budget=req_budget)
    assert len(calls) == 1 and calls[0][1] <= 5 and 'reflection_review' not in ctx
    assert calls[0][0]['store'] is False and calls[0][0]['parallel_tool_calls'] is False
    assert calls[0][0]['tools'][0]['strict'] is True and diag['usage']['total_tokens'] == 60
    assert req_budget.report()['llm_calls_by_role'] == {'reflection': 1}
    with budget_scope(req_budget):
        req_budget.reserve('final_advice', 15)
    assert req_budget.report()['llm_calls_by_role'] == {'reflection': 1, 'final_advice': 1}


def test_transport_incomplete_response_no_retry(monkeypatch):
    calls = []
    def opener(req, timeout):
        calls.append(timeout)
        return BytesIO(b'{"status":"incomplete","output":[]}')
    monkeypatch.setattr(transport, 'urlopen', opener)
    monkeypatch.setenv('LANGFUSE_ENABLED', 'false')
    monkeypatch.setenv('REFLECTION_REASONING_EFFORT', 'invalid-legacy-setting')
    data = fixture()
    ctx, diag = execute(data, transport.OpenAIReflectionModel('fake-key', 'fake-model'))
    assert ctx is data[2] and diag['execution'] == 'unavailable' and len(calls) == 1


def test_native_descriptor_kind_does_not_hide_scenario_results():
    data = scenario_fixture('comparable_metrics')
    data[1].items['S0001'] = {'kind': 'S', 'payload': {'source_task_id': 'keep', 'scenario_id': 'keep'}}
    data[2]['references'].append({'ref': 'S0001', 'kind': 'asset_projection', 'point_count': 12})
    data[1].items['D0001'] = {'kind': 'D', 'payload': {}}
    data[2]['references'].append({'ref': 'D0001', 'kind': 'D', 'value': 100})
    projected = project(*data)
    assert projected['references'][-1]['kind'] == 'S'
    assert projected['references'][-1]['descriptor_kind'] == 'asset_projection'
    assert 'D0001' not in {r['ref'] for r in projected['references']}
    fake = FakeReviewer()
    assert execute(data, fake)[1]['execution'] == 'reviewed'
    assert fake.calls == 1


def test_explicit_repair_code_skips_even_without_graph_report():
    fake = FakeReviewer()
    _, diag = review_for_advice(*fixture(), settings=ACTIVE, reviewer=fake, budget=budget(), repair=True)
    assert diag['reason'] == 'ADVICE_REPAIR' and fake.calls == 0


@pytest.mark.parametrize('planner,generic,expected', [
    ('planning-fixture', 'generic-fixture', 'planning-fixture'),
    ('   ', 'generic-fixture', 'generic-fixture'),
    ('', '', ''),
])
def test_runtime_uses_existing_model_resolution_only(monkeypatch, planner, generic, expected):
    monkeypatch.setenv('SUPERVISOR_PLANNING_MODEL', planner)
    monkeypatch.setenv('OPENAI_MODEL', generic)
    monkeypatch.setenv('SUPERVISOR_DECISION_MODEL', 'decision-only-fixture')
    # Old deployment settings must not alter the new runtime policy.
    monkeypatch.setenv('REFLECTION_MODE', 'off')
    monkeypatch.setenv('REFLECTION_OPENAI_MODEL', 'legacy-fixture')
    monkeypatch.setenv('REFLECTION_TIMEOUT_SECONDS', '9999')
    settings = Settings.for_runtime()
    assert settings.mode == 'active'
    assert settings.model == expected
    assert settings.timeout == 5


def test_default_active_without_reflection_environment(monkeypatch):
    for key in ('REFLECTION_MODE', 'REFLECTION_OPENAI_MODEL', 'REFLECTION_TIMEOUT_SECONDS',
                'REFLECTION_REASONING_EFFORT'):
        monkeypatch.delenv(key, raising=False)
    data = fixture()
    fake = FakeReviewer(issue())
    context, diag = review_for_advice(*data, reviewer=fake, budget=budget(), validate_context=context_size)
    assert fake.calls == 1 and diag['mode'] == 'active' and diag['hint_applied']
    assert 'reflection_review' in context and 'reflection_review' not in data[2]


def test_default_runtime_uses_inherited_model_and_existing_key(monkeypatch):
    monkeypatch.setenv('SUPERVISOR_PLANNING_MODEL', 'planning-fixture')
    monkeypatch.setenv('OPENAI_MODEL', 'generic-fixture')
    monkeypatch.setenv('OPENAI_API_KEY', 'test-only-not-a-real-key')
    monkeypatch.setenv('REFLECTION_MODE', 'off')
    monkeypatch.setenv('REFLECTION_OPENAI_MODEL', 'legacy-fixture')
    monkeypatch.setenv('REFLECTION_REASONING_EFFORT', 'invalid-legacy-setting')
    monkeypatch.setenv('LANGFUSE_ENABLED', 'false')
    calls = []
    response = {'status': 'completed', 'output': [{'type': 'function_call', 'name': 'submit_review',
                 'arguments': json.dumps(no_issue())}]}
    def opener(req, timeout):
        calls.append((json.loads(req.data), timeout))
        return BytesIO(json.dumps(response).encode())
    monkeypatch.setattr(transport, 'urlopen', opener)
    request_budget = budget()
    data = fixture()
    context, diag = review_for_advice(*data, budget=request_budget, validate_context=context_size)
    assert len(calls) == 1 and calls[0][0]['model'] == 'planning-fixture'
    assert 'reasoning' not in calls[0][0] and calls[0][1] <= 5
    assert diag['mode'] == 'active' and diag['execution'] == 'reviewed'
    assert context is data[2] and request_budget.report()['llm_calls_by_role'] == {'reflection': 1}
