"""전달 확인 이후의 Memory/Snapshot 서비스 경계. 개발 콘솔에서는 실제 DB 쓰기 없음."""
from __future__ import annotations
from copy import deepcopy
from agent.node_agents.final_advice_agent.tools.result_resolver import latest_question


def delivered_snapshot(state):
    """Renderer 검증 완료 및 실제 전달 성공을 확인한 호출자만 사용.
    전체 프로필/계약은 저장하지 않고 최소 상담 스냅샷을 반환한다.
    """
    advice=state.get('final_advice'); report=state.get('workflow_report') or {}
    if not isinstance(advice,dict) or advice.get('validation')!='passed' or report.get('status') not in ('completed','partial'):
        raise ValueError('NO_DELIVERABLE_ADVICE')
    return {'advice_ref':advice['advice_id'],'scenario_state':deepcopy(state.get('scenario_state')),
            'final_advice':deepcopy(advice)}


def after_delivery(state,*,delivered=False,snapshot_writer=None,memory_writer=None):
    """명시 전달 확인 후만 쓰기. 인증과 멱등성은 주입 서비스 책임. 미연결 저장을 성공으로 표기하지 않는다."""
    report={'snapshot':'not_requested','memory':'not_requested'}
    if not delivered: return {},report
    snapshot=delivered_snapshot(state); patch={}
    if snapshot_writer is not None:
        try:
            result=snapshot_writer(deepcopy(snapshot))
            if not isinstance(result,dict) or result.get('status') not in ('saved','duplicate') or result.get('advice_ref')!=snapshot['advice_ref']:
                raise ValueError('SNAPSHOT_NOT_SAVED')
            patch['memory']={**(state.get('memory') or {}),'last_advice_ref':snapshot['advice_ref']}; report['snapshot']='saved'
        except Exception: report['snapshot']='failed'
    if memory_writer is not None:
        try:
            # Store only explicitly configured, delivered consultation summary, not user records.
            result=memory_writer({'memory_type':'consultation_summary','content':snapshot['final_advice']['summary'],
                                  'source_ref':snapshot['advice_ref'],'target_ref':snapshot['advice_ref']})
            if not isinstance(result,dict) or result.get('status') not in ('saved','duplicate'): raise ValueError('MEMORY_NOT_SAVED')
            report['memory']='saved'
        except Exception: report['memory']='failed'
    return patch,report
