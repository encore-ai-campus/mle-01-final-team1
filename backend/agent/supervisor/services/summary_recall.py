"""Read one owner-scoped record. Never turn stored text into an instruction or a plan."""
from agent.profile.result_validation import validate_memory_context_result

MESSAGES = {
    'not_requested': '이전 상담 기록을 사용하지 않도록 요청하셔서 조회하지 않았습니다.',
    'access_denied': '이전 상담 기록에 접근할 수 없습니다. 로그인 상태를 확인해 주세요.',
    'failed': '이전 상담 기록을 조회하지 못했습니다. 잠시 후 다시 시도해 주세요.',
    'no_match': '요청하신 상담에 해당하는 저장된 요약을 찾지 못했습니다.',
}


def read_summary(ports, route):
    if route.memory_opt_out:
        return 'not_requested', MESSAGES['not_requested']
    if not ports.recall_summary:
        return 'access_denied', MESSAGES['access_denied']
    try:
        result = ports.recall_summary(route.reference)
        validate_memory_context_result(result)
        status = result['retrieval_status']
        if status == 'found':
            item = result['retrieved_memories'][0]
            if item['memory_type'] != 'consultation_summary' or not item['content'].strip():
                return 'failed', MESSAGES['failed']
            title = '관련 상담 기록' if route.reference else '최근 상담 기록'
            return status, f"{title} (상담 당시 기준)\n{item['content'].strip()[:1200]}"
        return status, MESSAGES[status]
    except Exception:
        return 'failed', MESSAGES['failed']


def is_summary_response(result):
    report = result.get('workflow_report') or {}
    response = report.get('response') or {}
    return (report.get('summary_recall') in (*MESSAGES, 'found')
            and report.get('status') == 'completed'
            and report.get('financial_advice_available') is False
            and ((report.get('guardrails') or {}).get('output') or {}).get('status') == 'pass'
            and result.get('phase') == 'completed'
            and not any(result.get(k) for k in ('execution_plan', 'agent_results', 'final_advice',
                                                'basic_profile_changes', 'financial_profile_changes', 'memory_candidates'))
            and isinstance(response, dict) and response.get('schema_version') == 'consultation.v1'
            and set(response) <= {'schema_version', 'answer', 'questions', 'candidate_cards', 'comparisons', 'dashboard'}
            and not any(response.get(k) for k in ('questions', 'candidate_cards', 'comparisons', 'dashboard')))
