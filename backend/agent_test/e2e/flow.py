"""Readable per-stage view of one graph E2E turn. Observation only, never scoring.

Every line is built from recorded State, Profile wires, agent bindings and the
request budget. A stage is `failed` when the run itself recorded a failure or when
an oracle check that belongs to the stage failed; the first such stage is where
the investigation starts, because later failures are usually its consequences.
"""
from __future__ import annotations

import json
from pathlib import Path
import re

from .graph_checks import SUCCESS, obj, pending, resolved_inputs, rows, templates

STAGES = (
    ('understand', '요청 이해'),
    ('context', '정보 확보'),
    ('plan', '계획'),
    ('agents', '업무 Agent 실행'),
    ('review', '결과 검수'),
    ('answer', '답변 작성'),
    ('delivery', '최종 전달'),
)
LABELS = dict(STAGES)
_MARK = {'ok': '정상', 'failed': '문제', 'not_reached': '미도달', 'not_needed': '해당 없음'}

# Check name (without the turn prefix and index suffix) -> stage that owns it.
_CHECK_STAGE = {
    'templates_selected': 'understand', 'no_budgeted_decision_on_resume': 'understand',
    'guardrail_pass_boundary': 'understand', 'execution_observed': 'understand', 'session_identity': 'understand',
    'resolved_input': 'context', 'required_question_fields': 'context', 'no_redundant_questions': 'context',
    'profile_context_calls': 'context', 'profile_wire_identity_no_write': 'context', 'waiting_contract': 'context',
    'registration_proposal': 'context', 'no_persist_proposals': 'context', 'script': 'context', 'intake_complete': 'context',
    'dag_and_branch_isolation': 'plan', 'branch_ids': 'plan', 'allowed_agents': 'plan',
    'agent_input': 'agents', 'required_actual_agents': 'agents', 'distinct_dispatched_tasks': 'agents',
    'actual_dependency_edges': 'agents', 'actual_dispatch_contract': 'agents', 'unique_dispatch_runs': 'agents',
    'current_result_identity': 'agents', 'no_running_tasks_at_exit': 'agents', 'outbox_drained': 'agents',
    'fault_exercised': 'agents', 'facts_agents': 'agents', 'candidate_agents': 'agents', 'accepted_metric': 'agents',
    'fixed_retry_scope': 'agents', 'bounded_recovery': 'agents', 'search_planner_budget_accounted': 'agents',
    'search_planner_no_shared_execution': 'agents',
    'required_accepted_agents': 'review', 'forbidden_accepted_agents': 'review', 'advice_only_current_accepted': 'review',
}


def check_stage(name):
    base = re.sub(r'_\d+$', '', name.split(':', 1)[-1])
    return _CHECK_STAGE.get(base, 'delivery' if base in ('terminal_status', 'response_present', 'known_terminal_state')
                            else 'answer')


def missing_required(turn):
    result = []
    for wire in turn.get('profile_wires', []):
        required = {(f.get('scope'), f.get('field')) for f in rows(obj(wire.get('request')).get('required_fields'))}
        result.extend(m.get('field') for m in rows(obj(wire.get('response')).get('missing_information'))
                      if (m.get('scope'), m.get('field')) in required)
    return result


# Provider or connection trouble. A TIMEOUT stays a quality failure: waiting within
# the request budget is our own behaviour. HTTP 400 is our own malformed request.
_EXTERNAL_CAUSE = re.compile(r'HTTP_(?:401|403|429|5\d\d)|DNS_ERROR|TLS_ERROR|CONNECTION_INTERRUPTED')
_UNRECOVERED = {'TRANSPORT_FAILURE', 'TRANSPORT_RETRY_SKIPPED', 'TRANSPORT_RETRY_FAILED'}


def external_failure(turn):
    """Cause of an unrecovered model API outage in this turn, or None."""
    report = obj(obj(turn.get('state')).get('workflow_report'))
    for note in rows(obj(report.get('execution')).get('diagnostics')) + rows(obj(turn.get('budget')).get('diagnostics')):
        if obj(note).get('code') in _UNRECOVERED and _EXTERNAL_CAUSE.fullmatch(str(note.get('cause'))):
            return f"{note.get('role')}: {note['cause']}"
    detail = re.fullmatch(r'OpenAI HTTP (401|403|429): .*', str(report.get('supervisor_error_detail') or ''))
    return f'supervisor: HTTP_{detail[1]}' if detail else None


def _short(value, limit=160):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    text = ' '.join(text.split())
    return text if len(text) <= limit else text[:limit] + '…'


def _agent_lines(turn):
    costs = obj(obj(turn.get('budget')).get('task_costs'))
    for call in turn.get('invocations', []):
        inp, out = obj(call.get('input')), obj(call.get('output'))
        data, meta = obj(out.get('data')), obj(obj(out.get('data')).get('search_meta'))
        given = {k: obj(v).get('value', v) for k, v in obj(inp.get('consultation_inputs')).items()}
        parts = [f"결과 {out.get('status') or '반환 없음'}"]
        if call.get('error_type'):
            parts.append(f"예외 {call['error_type']}")
        if call.get('fault_injected'):
            parts.append('시험용 실패 주입')
        if meta:
            parts.append(f"검색 {meta.get('outcome')} (조회 {meta.get('retrieved_count')}, 검토 {meta.get('reviewed_count')}, 선택 {meta.get('selected_count')})")
        for key, label in (('candidates', '후보'), ('facts', '사실'), ('metrics', '계산값')):
            if rows(data.get(key)):
                parts.append(f'{label} {len(data[key])}건')
        cost = obj(costs.get(inp.get('run_id')))
        if cost:
            parts.append(f"모델 {cost.get('llm_calls')}회, {cost.get('elapsed_ms')}ms")
        yield f"{call.get('agent')} `{inp.get('task_id')}`: " + ' · '.join(parts)
        yield f"  - 받은 상담 값: {_short(given) if given else '없음'}"
        spec = obj(meta.get('executed_spec')) or obj(inp.get('search_spec'))
        if spec:
            yield f"  - 검색 조건: {_short({k: v for k, v in spec.items() if v}, 300)}"
        for key, label in (('needed_fields', '부족한 값'), ('warnings', '경고')):
            if rows(out.get(key)):
                yield f'  - {label}: {_short(out[key])}'
        for metric in rows(data.get('metrics')):
            if isinstance(metric, dict):
                yield f"  - {metric.get('name')} = {metric.get('value')} {metric.get('unit')}"


def describe_turn(turn, checks):
    """Return ordered stage rows: status, evidence lines and failed check names."""
    state = obj(turn.get('state'))
    report = obj(state.get('workflow_report'))
    plan = obj(state.get('execution_plan'))
    wires, calls = turn.get('profile_wires', []), turn.get('invocations', [])
    stages_seen = {s.get('stage'): s.get('status') for s in rows(report.get('stages')) if isinstance(s, dict)}
    selected, missing = templates(state), missing_required(turn)
    status, waiting = report.get('status'), pending(state)
    error = report.get('supervisor_error_code') or report.get('supervisor_error_detail') or report.get('supervisor_error')
    wire_error = next((w['error_type'] for w in wires if w.get('error_type')), None)
    lines = {key: [] for key, _ in STAGES}
    reached = {'understand': bool(selected or stages_seen.get('supervisor') == 'completed')}
    broken = {'understand': bool(error) and not selected, 'context': bool(wire_error),
              'plan': bool(error) and bool(selected) and not wire_error or stages_seen.get('plan_validator') == 'failed'}

    lines['understand'].append(f"선택한 상담 유형: {', '.join(selected) or '없음'}")
    if report.get('profile_action'):
        lines['understand'].append(f"프로필 요청: {report['profile_action']}")
    lines['understand'].append(f"다음 단계: {report.get('supervisor_route') or '진행하지 못함'}")

    registration = turn.get('registration')
    reached['context'] = bool(wires or waiting or registration)
    for wire in wires:
        req, res = obj(wire.get('request')), obj(wire.get('response'))
        lines['context'].append('Supervisor가 요청한 필수 값: ' + (', '.join(f['field'] for f in rows(req.get('required_fields'))) or '없음'))
        lines['context'].append(f"Profile 응답: {wire.get('error_type') or res.get('status')}")
        used = [r['field'] for r in rows(res.get('resolved_information')) if r.get('scope') == 'authenticated_profile']
        lines['context'].append('프로필에서 읽은 값: ' + (', '.join(used) or '없음'))
    if wires:
        lines['context'].append('질문에서 확보한 값: ' + (', '.join(f'{f}={_short(v)} ({s})' for f, v, s in resolved_inputs(turn)) or '없음'))
        lines['context'].append('확보하지 못한 필수 값: ' + (', '.join(missing) or '없음'))
    if waiting:
        lines['context'].append('사용자에게 물은 값: ' + ', '.join(f for q in waiting for f in q.get('fields', [])))
    if registration:
        lines['context'].append(f"계약 등록 제안: {registration['status']} · {_short(obj(registration.get('proposal')).get('proposed_value'), 300)}")

    tasks = rows(plan.get('tasks'))
    reached['plan'] = bool(tasks)
    if broken['plan']:
        lines['plan'].append(f"계획을 만들지 못함: `{error or obj(report.get('connection_failure')).get('error_type')}`")
    for task in tasks:
        scope = f" · 분기 {task['scenario_id']}" if task.get('scenario_id') else ''
        after = f" ← {', '.join(task['depends_on'])}" if task.get('depends_on') else ''
        lines['plan'].append(f"{task.get('agent')} `{task.get('task_id')}` [{task.get('status')}]{scope}{after}")
    for replan in rows(report.get('replans')):
        lines['plan'].append(f"재시도: {_short({k: replan.get(k) for k in ('reason', 'task_ids')})}")

    reached['agents'] = bool(calls)
    lines['agents'].extend(_agent_lines(turn))
    broken['agents'] = any(c.get('error_type') or (obj(c.get('output')).get('status') == 'failed' and not c.get('fault_injected')) for c in calls)

    reviews = obj(state.get('review_results'))
    reached['review'] = bool(reviews)
    for tid, review in reviews.items():
        acceptance = obj(obj(review).get('acceptance'))
        lines['review'].append(f"`{tid}`: {acceptance.get('status')}" + (f" · {_short(acceptance['issues'], 300)}" if acceptance.get('issues') else ''))
    reflection = obj(report.get('reflection'))
    if reflection:
        lines['review'].append(f"Reflection: {reflection.get('execution')} / {reflection.get('decision') or '-'} ({reflection.get('reason')})")

    composition = obj(report.get('fallback')) if report.get('fallback_attempted') else obj(report.get('composition'))
    reached['answer'] = bool(composition)
    guard = obj(report.get('output_guard'))
    broken['answer'] = bool(composition.get('code')) or guard.get('status') not in (None, 'passed')
    if composition:
        lines['answer'].append(f"상태 {report.get('composition_status')} · 모델 {composition.get('model_calls')}회 · 오류 코드 {composition.get('code') or '없음'}")
        lines['answer'].append('반영한 작업: ' + (', '.join(composition.get('accepted_task_ids') or []) or '없음'))
        for tid, why in obj(composition.get('blocked_tasks')).items():
            lines['answer'].append(f'제외한 작업 `{tid}`: {why}')
        if composition.get('omissions'):
            lines['answer'].append(f"생략: {_short(composition['omissions'], 300)}")
        if report.get('fallback_attempted'):
            lines['answer'].append('대체 답변을 사용함')
        lines['answer'].append(f"출력 검증: {guard.get('status') or '기록 없음'} {_short(guard['issues'], 300) if guard.get('issues') else ''}".rstrip())

    response = obj(report.get('response'))
    reached['delivery'] = status in SUCCESS | {'waiting_for_user'}
    broken['delivery'] = status == 'failed'
    lines['delivery'].append(f'최종 상태: {status}')
    if isinstance(response.get('answer'), str):
        lines['delivery'].append(f"답변: {_short(response['answer'], 400)}")

    failed = {}
    for item in checks:
        if item.get('status') == 'fail':
            failed.setdefault(check_stage(item['name']), []).append(item['name'].split(':', 1)[-1])
    # Without a plan, a direct answer or a follow-up question legitimately skips the work stages.
    skipped_work = not tasks and not error and status in SUCCESS | {'waiting_for_user'}
    result, blocked = [], False
    for key, label in STAGES:
        if broken.get(key):
            value = 'failed'
        elif blocked and not reached.get(key):
            # Its checks failed only because an earlier stage never handed over.
            value = 'not_reached'
        elif key in failed:
            value = 'failed'
        elif reached.get(key):
            value = 'ok'
        else:
            value = 'not_needed' if skipped_work or (key == 'context' and tasks) or (key == 'review' and composition) else 'not_reached'
        blocked = blocked or value == 'failed'
        result.append({'stage': key, 'label': label, 'status': value, 'evidence': lines[key], 'failed_checks': failed.get(key, [])})
    return result


def first_problem(stages):
    return next((s for s in stages if s['status'] == 'failed'), None)


def _internal_lines(path):
    """Compact timeline of the production trace: one line per completed boundary."""
    depth, output = {}, []
    for raw in Path(path).read_text(encoding='utf-8').splitlines():
        row = json.loads(raw)
        if row['phase'] == 'input':
            depth[row['span_id']] = depth.get(row.get('parent_span_id'), -1) + 1
            output.append([row['span_id'], depth[row['span_id']], row['event'], obj(row.get('task')).get('task_id'), '반환 기록 없음'])
        elif row['phase'] in ('return', 'error'):
            # Mid-graph nodes report `running`; only a decided status is informative.
            result = next((v for v in [row.get('result_status')] if v != 'running'), None) or (obj(row.get('data')).get('error_type') if row['phase'] == 'error' else None)
            for line in output:
                if line[0] == row['span_id']:
                    line[4] = f"{row.get('duration_ms', 0):.0f}ms" + (f' · {result}' if result else '')
        elif row['event'] == 'supervisor.step':
            output.append([None, depth.get(row.get('parent_span_id'), 0) + 1,
                           f"supervisor.step {obj(row.get('data')).get('node')}", None, ''])
    return ['  ' * level + f'- {event}' + (f' `{task}`' if task else '') + (f' — {note}' if note else '')
            for _, level, event, task, note in output]


def write_flow(path, record, *, attempt=1, attempts=1):
    """Append one case attempt to flow.md; a report problem must not change grading."""
    path = Path(path)
    title = f"## {record['case_id']} · {record.get('capability') or record['kind']}" + (f' ({attempt}/{attempts}회차)' if attempts > 1 else '')
    out = [title, '', f"- 질문: {_short(record['question'], 400)}"]
    usage = obj(record.get('observations'))
    if 'usage_calls' in usage:
        out.append(f"- 토큰 측정 {usage['usage_calls']}/{usage.get('llm_calls')}회 · 관측 {usage['observed_tokens']}개"
                   + (' (일부 미측정)' if usage.get('total_tokens') is None else ''))
    if record.get('error_type'):
        out.append(f"- 실행 오류: `{record['error_type']}`" + (f" ({record['error_stage']})" if record.get('error_stage') else ''))
    turns = obj(record.get('actual')).get('turns') or []
    for i, (stages, turn) in enumerate(zip(record.get('flow') or [], turns), 1):
        problem = first_problem(stages)
        budget = obj(turn.get('budget'))
        out += ['', f'### {i}번째 대화', '',
                f"**처음 막힌 단계: {problem['label'] if problem else '없음'}** · 모델 호출 {budget.get('llm_calls')}/{budget.get('max_llm_calls')}회 · {budget.get('elapsed_ms')}ms",
                '', '| 단계 | 상태 | 실패한 검사 |', '|---|---|---|']
        out += [f"| {s['label']} | {_MARK[s['status']]} | {', '.join(s['failed_checks']) or '-'} |" for s in stages]
        for stage in stages:
            if stage['evidence'] and stage['status'] not in ('not_reached', 'not_needed'):
                out += ['', f"**{stage['label']}**", '']
                out += [line if line.startswith('  - ') else '- ' + line for line in stage['evidence']]
        trace = turn.get('internal_trace')
        if trace:
            out += ['', f"<details><summary>내부 실행 순서 (전체 입출력: {trace})</summary>", '']
            out += _internal_lines(path.parent / trace)
            out += ['', '</details>']
    with path.open('a', encoding='utf-8') as f:
        f.write('\n'.join(out) + '\n\n')
