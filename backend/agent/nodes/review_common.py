"""현재 계획 및 검수 외피 공통 규칙. DB/LLM/State 변경 없음."""
from __future__ import annotations
from copy import deepcopy
from typing import Any

IDENTITY = ('task_id', 'run_id', 'plan_revision', 'scenario_id')
STAGES = ('evidence', 'reflection')


def obj(value):
    return value if isinstance(value, dict) else {}


def rows(value):
    return value if isinstance(value, list) else []


def text(value):
    return isinstance(value, str) and bool(value.strip())


def strings(value):
    return isinstance(value, list) and all(text(x) for x in value)


def current_result(task, output, revision):
    return (task.get('status') == 'completed' and text(task.get('run_id'))
            and isinstance(output, dict) and all(k in output for k in IDENTITY)
            and output['task_id'] == task.get('task_id') and output['run_id'] == task['run_id']
            and type(output['plan_revision']) is int and output['plan_revision'] == revision
            and output['scenario_id'] == task.get('scenario_id')
            and output.get('status') == 'completed' and isinstance(output.get('data'), dict)
            and isinstance(output.get('summary'), str)
            and all(strings(output.get(k)) for k in ('evidence_refs', 'warnings', 'needed_fields'))
            and not output['needed_fields'])


def active_tasks(state):
    return rows(obj(state.get('execution_plan')).get('tasks'))


def current_reviews(state):
    """이전 revision/run의 검수 및 다른 task의 검수를 재사용하지 않는다."""
    plan = obj(state.get('execution_plan'))
    results = obj(state.get('agent_results'))
    old = obj(state.get('review_results'))
    reviews = {}
    for task in active_tasks(state):
        tid = task['task_id']
        if not current_result(task, results.get(tid), plan.get('revision')):
            continue
        review = obj(old.get(tid))
        if review.get('target_run_id') != task['run_id']:
            continue
        reviews[tid] = {'target_run_id': task['run_id'], **{
            stage: deepcopy(review[stage]) for stage in STAGES
            if isinstance(review.get(stage), dict)
            and review[stage].get('status') in ('passed', 'needs_check', 'revise')
            and strings(review[stage].get('issues'))}}
    return reviews


def verdict(status, issues=()):
    if status not in ('passed', 'needs_check', 'revise'):
        raise ValueError('invalid review status')
    return {'status': status, 'issues': list(dict.fromkeys(issues))[:24]}


def review_passed(reviews, task, stage):
    r = obj(reviews.get(task['task_id']))
    return r.get('target_run_id') == task.get('run_id') and obj(r.get(stage)).get('status') == 'passed'


def walk_refs(value):
    """구조화 원본의 evidence_ref만 확인. 자연어 문자열에서 참조를 추정하지 않는다."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key == 'evidence_ref' and item is not None:
                yield item
            elif isinstance(item, (dict, list)):
                yield from walk_refs(item)
    elif isinstance(value, list):
        for item in value:
            yield from walk_refs(item)


def source_dependencies(state, task):
    """현재 계획의 직접 선행 작업만 허용한다."""
    plan = obj(state.get('execution_plan'))
    results = obj(state.get('agent_results'))
    by_id = {t['task_id']: t for t in active_tasks(state)}
    dependencies = {}
    for tid in task.get('depends_on', []):
        dep = by_id.get(tid)
        if (dep is not None and dep.get('scenario_id') in (None, task.get('scenario_id'))
                and current_result(dep, results.get(tid), plan.get('revision'))):
            dependencies[tid] = results[tid]
    return dependencies
