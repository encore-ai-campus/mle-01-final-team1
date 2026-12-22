"""Model-facing composition scope; the native acceptance inventory is unchanged."""
from __future__ import annotations

# Coverage reasons describe what is available to explain, not whether to retry
# or invalidate an upstream result. Unknown/new integrity codes never become
# a model instruction; the full original codes remain in execution diagnostics.
_COVERAGE_LIMITS = frozenset({
    'CANDIDATE_DISCLOSURE_GAP', 'NO_VERIFIED_SEARCH_COVERAGE', 'SEARCH_PARTIAL',
    'NO_VERIFIED_CANDIDATE', 'REQUESTED_FACT_INCOMPLETE',
    'NO_VERIFIED_CALCULATION', 'FUND_PARTIAL_CALCULATION',
})
_UNAVAILABLE = 'RESULT_OR_REFERENCE_UNAVAILABLE'


def composition_view(context: dict) -> dict:
    """Project only error/coverage metadata, without dropping a reference.

    Reflection, the native resolver, the final status and Output Guard retain
    their original authority. The composer receives factual limitations, not
    diagnostic codes that invite a second upstream validity judgment.
    """
    view = dict(context)
    if isinstance(context.get('blocked_tasks'), dict):
        view['blocked_tasks'] = {tid: _UNAVAILABLE for tid in context['blocked_tasks']}
    if isinstance(context.get('omissions'), list):
        tids = dict.fromkeys(row['task_id'] for row in context['omissions']
                             if isinstance(row, dict) and isinstance(row.get('task_id'), str))
        view['omissions'] = [{'task_id': tid, 'code': _UNAVAILABLE} for tid in tids]
    coverage = context.get('objective_coverage')
    if isinstance(coverage, dict) and isinstance(coverage.get('tasks'), list):
        tasks = []
        for task in coverage['tasks']:
            if not isinstance(task, dict) or not isinstance(task.get('reason_codes'), list):
                tasks.append(task)
                continue
            codes = list(dict.fromkeys(code if isinstance(code, str) and code in _COVERAGE_LIMITS
                                       else _UNAVAILABLE for code in task['reason_codes']))
            tasks.append({**task, 'reason_codes': codes})
        view['objective_coverage'] = {**coverage, 'tasks': tasks}
    return view


def coverage_notice(info_template=None) -> str:
    """One public limitation shared by composition and response rendering."""
    if info_template:
        return '일부 항목은 조회 자료에서 확인되지 않아 확인된 내용만 안내했습니다.'
    return ('요청의 일부 작업 또는 조건을 확인하지 못했습니다. 아래 내용은 검증된 범위의 결과이며 '
            '전체 추천이나 비교가 완료된 것은 아닙니다.')
