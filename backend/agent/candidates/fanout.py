"""Supervisor-owned late binding of independent, terminal candidate analysis tasks.

A template is a Fund task with candidate_source_task_id. Only a current direct
recommendation result may materialize its children. Candidate alternatives are
not economic scenarios. The shared search envelope in MainState is never edited.
"""
from __future__ import annotations
from copy import deepcopy
from hashlib import sha256
import json

from agent.contracts.search_spec import requested_rate_sort

PREFIX = 'candidate__'
SOURCE = 'candidate_source_task_id'
SCOPE = 'candidate_scope'
_SCOPE_KEYS = {'template_task_id', 'source_task_id', 'source_run_id', 'plan_revision', 'candidate_id', 'rate_option_id'}
_DRAFT_KEYS = ('task_id', 'agent', 'objective', 'scenario_id', 'depends_on', 'search_spec', SOURCE)


def _err(message):
    from agent.supervisor.contracts import SupervisorContractError
    raise SupervisorContractError(message)


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _child_id(template, source, candidate, option):
    raw = json.dumps([template, source, candidate, option], ensure_ascii=False, separators=(',', ':'))
    return PREFIX + sha256(raw.encode('utf-8')).hexdigest()[:32]


def _template_id(task):
    return (task.get(SCOPE) or {}).get('template_task_id', task['task_id'])


def _signature(task):
    return {k: deepcopy(task.get(k)) for k in _DRAFT_KEYS}


def _logical(task):
    copy = deepcopy(task)
    copy['task_id'] = _template_id(task)
    copy.pop(SCOPE, None)
    copy.update(status='pending', run_id=None)
    return copy


def _recommendation(task):
    return task.get('agent') in ('product', 'policy') and (task.get('search_spec') or {}).get('mode') == 'recommendations'


def prepare_draft(draft, intent, scenario):
    """Explicit templates also work in advanced plans. Infer only unambiguous
    single-source, terminal alternatives in candidate comparison plans.
    No guessing a combination of products or policies into alternatives.
    """
    if not isinstance(draft, dict) or not isinstance(draft.get('tasks'), list):
        return draft
    copy = deepcopy(draft)
    tasks = copy['tasks']
    if not all(isinstance(t, dict) for t in tasks):
        return copy
    by_id = {t.get('task_id'): t for t in tasks if _text(t.get('task_id'))}
    children = {d for t in tasks for d in (t.get('depends_on') or []) if isinstance(d, str)}
    candidate_compare = (intent or {}).get('analysis_mode') == 'candidate_compare'
    for task in tasks:
        if task.get('agent') != 'fund' or SOURCE in task:
            continue
        deps = [by_id[d] for d in task.get('depends_on', []) if isinstance(d, str) and d in by_id]
        candidates = [d for d in deps if d.get('agent') in ('product', 'policy') and (d.get('search_spec') or {}).get('mode') in ('recommendations', 'mixed')]
        if not candidates:
            continue
        if candidate_compare:
            if len(candidates) != 1 or not _recommendation(candidates[0]) or task.get('task_id') in children:
                _err('후보 비교 분석은 단일 추천 검색을 직접 참조하는 독립 terminal Fund 작업으로 분리하세요. 사실 조회는 별도 facts 작업을 사용하세요.')
            task[SOURCE] = candidates[0]['task_id']
    return copy


def normalize_families(tasks, previous_tasks):
    """A resubmitted candidate family that is not exactly the issued one (an edited
    objective, a missing sibling) becomes its logical template again, which is what
    the planner would have to do itself; the server re-expands it from the current
    search. Unknown candidate IDs are left for inherit_scope to refuse.
    """
    if not isinstance(tasks, list):
        return tasks
    family = lambda tid: ((previous_tasks.get(tid) or {}).get(SCOPE) or {}).get('template_task_id')
    issued = {}
    for tid, t in previous_tasks.items():
        if family(tid):
            issued.setdefault(family(tid), set()).add(tid)
    groups = {}
    for t in tasks:
        tid = t.get('task_id') if isinstance(t, dict) else None
        if isinstance(tid, str) and tid.startswith(PREFIX) and family(tid):
            groups.setdefault(family(tid), []).append(t)
    out, done = [], set()
    present = {t.get('task_id') for t in tasks if isinstance(t, dict)}
    for t in tasks:
        tid = t.get('task_id') if isinstance(t, dict) else None
        name = family(tid) if isinstance(tid, str) and tid.startswith(PREFIX) else None
        if name is None:
            out.append(t); continue
        members = groups[name]
        exact = ({m['task_id'] for m in members} == issued[name] and
                 all(SCOPE not in m and _signature(previous_tasks[m['task_id']]) == _signature({**m, SOURCE: m.get(SOURCE)}) for m in members))
        if exact:
            out.append(t); continue
        if name in done or name in present:
            continue
        done.add(name)
        template = _logical(previous_tasks[tid])
        template.update({k: deepcopy(t[k]) for k in ('objective',) if _text(t.get(k))})
        out.append({k: v for k, v in template.items() if k not in ('status', 'run_id')})
    return out


def inherit_scope(raw_task, cleaned_task, previous_tasks):
    """The model may reissue an existing child ID unchanged, but cannot author
    candidate_scope, forge a child, or change its analysis to another target.
    """
    if SCOPE in raw_task:
        _err('candidate_scope는 서버 전용입니다.')
    source = raw_task.get(SOURCE)
    if source is not None:
        if not _text(source) or cleaned_task.get('agent') != 'fund':
            _err('candidate_source_task_id는 Fund의 검색 작업 ID여야 합니다.')
        cleaned_task[SOURCE] = source
    tid = cleaned_task.get('task_id')
    if isinstance(tid, str) and tid.startswith(PREFIX):
        previous = previous_tasks.get(tid)
        if not previous or not isinstance(previous.get(SCOPE), dict) or _signature(previous) != _signature(cleaned_task):
            _err('서버 발행 후보 작업 ID는 기존 명령과 완전히 동일하게 재제출하거나 원래 후보 분석 템플릿으로 교체하세요.')
        cleaned_task[SCOPE] = deepcopy(previous[SCOPE])


def validate_inherited_families(tasks, previous_tasks):
    """Do not silently drop selected siblings while claiming the same family.
    Replacing the complete family with its logical template is allowed.
    """
    old_groups, new_groups = {}, {}
    for task in previous_tasks.values():
        if task.get(SCOPE):
            old_groups.setdefault(_template_id(task), set()).add(task['task_id'])
    for task in tasks:
        if task.get(SCOPE):
            new_groups.setdefault(_template_id(task), set()).add(task['task_id'])
    for tid, ids in new_groups.items():
        if ids != old_groups.get(tid):
            _err('후보 분석 작업군은 전체를 그대로 유지하거나 전체를 새 템플릿으로 교체하세요.')


def validate_candidate_plan(plan, max_tasks):
    """Validate structural ownership, scenario, terminality and worst-case fanout.
    Existing DAG and candidate budget validators run before/after this function.
    """
    tasks = plan['tasks']; by_id = {t['task_id']: t for t in tasks}
    used = {d for t in tasks for d in t['depends_on']}
    groups = {}
    for task in tasks:
        tid = task['task_id']; source = task.get(SOURCE); scope = task.get(SCOPE)
        if source is None:
            if scope is not None or tid.startswith(PREFIX): _err('후보 작업 범위가 누락되었습니다.')
            continue
        parent = by_id.get(source)
        if (task['agent'] != 'fund' or not _text(source) or source not in task['depends_on']
                or not parent or not _recommendation(parent) or task.get('scenario_id') != parent.get('scenario_id')
                or tid in used):
            _err('후보별 분석은 같은 분기의 직접 추천 검색을 참조하는 terminal Fund 작업이어야 합니다.')
        for dep in task['depends_on']:
            if dep == source: continue
            other = by_id[dep]
            if other['agent'] not in ('product', 'policy') or (other.get('search_spec') or {}).get('mode') != 'facts':
                _err('후보별 Fund는 한 추천 검색과 별도 사실 조회만 직접 참조할 수 있습니다.')
        template = tid
        if scope is not None:
            if (not isinstance(scope, dict) or set(scope) != _SCOPE_KEYS
                    or not all(_text(scope.get(k)) for k in ('template_task_id', 'source_task_id', 'source_run_id', 'candidate_id'))
                    or scope['source_task_id'] != source or type(scope['plan_revision']) is not int or scope['plan_revision'] < 1
                    or (scope['rate_option_id'] is not None and not _text(scope['rate_option_id']))):
                _err('후보 작업 범위 형식 오류')
            template = scope['template_task_id']
            if template.startswith(PREFIX) or template in by_id or tid != _child_id(template, source, scope['candidate_id'], scope['rate_option_id']):
                _err('후보 작업 식별자 또는 템플릿 충돌')
        elif tid.startswith(PREFIX):
            _err('서버 발행 ID 사용 금지')
        groups.setdefault(template, []).append(task)
    worst = len(tasks)
    for template, members in groups.items():
        first = members[0]; parent = by_id[first[SOURCE]]
        cap = (parent.get('search_spec') or {}).get('requested_limit', 3)
        if type(cap) is not int or not 1 <= cap <= 3: _err('후보별 작업 상한 오류')
        if len(members) > cap: _err('후보별 작업 수 상한 초과')
        if any(_signature(_logical(t)) != _signature(_logical(first)) for t in members):
            _err('후보 작업군의 분석 조건이 일치하지 않습니다.')
        if first.get(SCOPE):
            if any(not t.get(SCOPE) for t in members): _err('후보 작업군 범위 불일치')
            if len({(t[SCOPE]['source_run_id'], t[SCOPE]['plan_revision']) for t in members}) != 1:
                _err('후보 작업군의 원본 실행 불일치')
            if len({t[SCOPE]['candidate_id'] for t in members}) != len(members): _err('후보 작업군 ID 중복')
        worst += cap - len(members)
    if worst > max_tasks:
        _err('후보별 독립 작업 확장 후 12개 작업 상한을 초과할 수 있습니다. 검색 상한 또는 계획을 조정하세요.')


def _candidate_from_scope(task, upstream, revision):
    scope = task.get(SCOPE)
    if not isinstance(scope, dict) or set(scope) != _SCOPE_KEYS or scope['plan_revision'] != revision:
        _err('현재 실행에 결합된 후보 범위가 없습니다.')
    source = scope['source_task_id']
    out = upstream.get(source)
    if (not isinstance(out, dict) or out.get('status') != 'completed' or out.get('task_id') != source
            or out.get('run_id') != scope['source_run_id'] or out.get('plan_revision') != revision
            or out.get('scenario_id') != task.get('scenario_id') or task.get(SOURCE) != source
            or task.get('task_id') != _child_id(scope['template_task_id'], source, scope['candidate_id'], scope['rate_option_id'])):
        _err('후보 범위와 현재 직접 검색 결과가 일치하지 않습니다.')
    candidates = (out.get('data') or {}).get('candidates') or []
    matches = [c for c in candidates if isinstance(c, dict) and c.get('candidate_id') == scope['candidate_id']]
    if len(matches) != 1 or matches[0].get('selected_rate_option_id') != scope['rate_option_id']:
        _err('현재 검색 후보 또는 선택 금리 옵션이 일치하지 않습니다.')
    candidate = matches[0]; refs = candidate.get('evidence_refs')
    if not isinstance(refs, list) or not refs or any(not _text(r) or r not in out.get('evidence_refs', []) for r in refs):
        _err('후보와 선행 검색 근거 불일치')
    return out, candidate


def project_candidate_input(task, upstream, revision):
    """Filter before binding.prepare and before AgentInput creation. Full source
    remains authoritative in the graph, including every sibling candidate.
    """
    if SOURCE not in task:
        return upstream
    out, candidate = _candidate_from_scope(task, upstream, revision)
    scope = task[SCOPE]; source = scope['source_task_id']
    projected = deepcopy(upstream)
    for tid, dep in projected.items():
        if tid != source and (dep.get('data') or {}).get('candidates'):
            _err('후보별 Fund에 다른 후보 검색 결과를 전달할 수 없습니다.')
    data = out['data']; meta = data.get('search_meta') or {}
    projected[source] = {**{k: deepcopy(out[k]) for k in ('task_id','run_id','plan_revision','scenario_id','status')},
        'summary': '현재 작업에 배정된 단일 후보', 'data': {'mode': data.get('mode'), 'candidates': [deepcopy(candidate)], 'facts': [],
        'search_meta': {'outcome': meta.get('outcome'), 'candidate_limit': 1, 'selected_count': 1,
                        **({'rank_basis': basis} if (basis := requested_rate_sort(data)) else {})}},
        'evidence_refs': list(dict.fromkeys(candidate['evidence_refs'])), 'warnings': [], 'needed_fields': []}
    return projected


def expand_ready(plan, results, reviews, scenario, *, current_result, candidate_issue, validate):
    """Expand only completed, current, validated source results. Same revision
    late-binds terminal templates; existing search/run identities never change.
    On source rerun replace children and invalidate their old result/review.
    """
    families = {}
    for task in plan['tasks']:
        if SOURCE in task: families.setdefault(_template_id(task), []).append(task)
    if not families:
        return plan, results, reviews, []
    tasks = plan['tasks']; by_id = {t['task_id']: t for t in tasks}
    new_families = {}; stale = set(); events = []
    for template, members in families.items():
        parent = by_id[members[0][SOURCE]]; out = results.get(parent['task_id'])
        if parent.get('status') != 'completed' or not current_result(out, parent, plan['revision']) or out.get('status') != 'completed' or candidate_issue(parent, out) is not None:
            continue
        candidates = out['data']['candidates']
        if len(candidates) > parent['candidate_limit']:
            _err('후보 검색 상한 초과')
        logical = _logical(members[0]); desired = []
        for candidate in candidates:
            cid = candidate['candidate_id']; option = candidate.get('selected_rate_option_id')
            if not _text(cid):
                _err('후보 식별자 오류')
            # An invalid option is a per-candidate preparation failure, not a
            # reason to discard the other candidates. Projection rejects the
            # mismatch against the untouched original option.
            if option is not None and not _text(option): option = None
            scope = {'template_task_id': template, 'source_task_id': parent['task_id'], 'source_run_id': out['run_id'],
                     'plan_revision': plan['revision'], 'candidate_id': cid, 'rate_option_id': option}
            child = {**deepcopy(logical), 'task_id': _child_id(template, parent['task_id'], cid, option), SCOPE: scope}
            desired.append(child)
        if not desired:
            desired = [{**logical, 'status': 'skipped'}]
        old = {t['task_id']: t for t in members}
        if len(old) == len(desired) and all(t['task_id'] in old and old[t['task_id']].get(SCOPE) == t.get(SCOPE)
                and (t.get(SCOPE) is not None or old[t['task_id']]['status'] == 'skipped') for t in desired):
            continue
        new_families[template] = desired
        stale.update(old)
        events.append({'template_task_id': template, 'source_task_id': parent['task_id'], 'source_run_id': out['run_id'],
                       'replaced_task_ids': list(old), 'child_task_ids': [t['task_id'] for t in desired if t.get(SCOPE)],
                       'status': 'expanded' if candidates else 'no_candidates'})
    if not new_families:
        return plan, results, reviews, []
    new = []; emitted = set()
    for task in tasks:
        template = _template_id(task)
        if template not in new_families:
            new.append(deepcopy(task)); continue
        if template not in emitted:
            new.extend(new_families[template]); emitted.add(template)
    plan = {**deepcopy(plan), 'tasks': new}
    validate(plan, scenario)
    return plan, {k: deepcopy(v) for k,v in results.items() if k not in stale}, {k: deepcopy(v) for k,v in reviews.items() if k not in stale}, events


def scope_issues(task, upstream, output, revision):
    """Evidence-side independent check; a candidate-specific result must use
    its own candidate and never claim another sibling in a record or metric.
    """
    if SOURCE not in task: return []
    try:
        _candidate_from_scope(task, upstream, revision)
        scope = task[SCOPE]
        expected = f"{scope['source_task_id']}/{scope['source_run_id']}/{scope['candidate_id']}"
        data = output['data']; observed = set(); provenance_refs = set()
        def refs(row):
            values = row.get('candidate_refs', [])
            if not isinstance(values, list) or any(not _text(x) for x in values):
                raise ValueError('invalid candidate refs')
            direct = row.get('candidate_ref')
            if direct is not None:
                if not _text(direct): raise ValueError('invalid candidate ref')
                values = [*values, direct]
            return set(values)
        for record in data.get('calculations', []):
            observed.update(refs(record))
            for p in record.get('provenance', []):
                values = refs(p); observed.update(values); provenance_refs.update(values)
                if values and p.get('rate_option_id') is not None and p['rate_option_id'] != scope['rate_option_id']:
                    return ['후보별 계산이 배정된 금리 옵션을 사용하지 않았습니다.']
        for field in ('metrics','series','goal_results','asset_snapshots','roadmap'):
            for row in data.get(field, []): observed.update(refs(row))
        if observed != {expected} or provenance_refs != {expected}:
            return ['후보별 계산 근거 누락 또는 다른 후보의 결과 혼입']
    except (ValueError, TypeError, KeyError, AttributeError):
        return ['후보별 계산의 원본 범위를 검증할 수 없습니다.']
    return []
