"""Final Advice의 초안과 현재 검수 원본을 다시 연결해 출력 무결성을 검증한다.
재검색·새 금융 계산·새 값 생성 없음. 자연어 의미의 완전한 보증은 아님.
"""
from __future__ import annotations
from copy import deepcopy
import re
from agent.node_agents.final_advice_agent.agent import resolve_for_advice
from agent.node_agents.final_advice_agent.contracts import AdviceContractError
from agent.node_agents.final_advice_agent.tools.response_builder import build_advice


from agent.shared.routing import general_route


def validate_advice(state,draft,*,general=False):
    """검수 참조를 새로 해석하여 동일 초안의 정본을 재생성/대조. 새 advice_id는 비교 제외.
    `draft`는 Final Advice가 메모리 내부로 전달한 실제 모델 반환이다.
    """
    advice=state.get('final_advice')
    if not isinstance(advice,dict) or advice.get('validation')!='pending' or not isinstance(draft,dict):
        return None,['FINAL_DRAFT_MISSING']
    if not isinstance(advice.get('advice_id'),str) or not re.fullmatch(r'advice_[0-9a-f]{32}',advice['advice_id']):
        return None,['INVALID_ADVICE_ID']
    try:
        resolved,comparison=resolve_for_advice(state,general=general)
        if not general and not resolved.accepted: return None,['NO_CURRENT_VERIFIED_REFERENCES']
        expected=build_advice(resolved,draft,comparison)
        expected['advice_id']=advice['advice_id']
        if advice!=expected: return None,['FINAL_ADVICE_SOURCE_MISMATCH']
    except AdviceContractError as exc:
        return None,['OUTPUT_CONTRACT_'+str(exc)]
    except Exception as exc:
        return None,['OUTPUT_CONTRACT_'+type(exc).__name__]
    result=deepcopy(expected); result['validation']='passed'
    return result,[]


def next_advice_stage(state, max_advice_repairs=1):
    """Pure bounded routing: one repair, at most one fallback, never another search."""
    report=state['workflow_report']
    if report.get('fallback_attempted') or state.get('final_advice') is not None or state.get('phase')=='waiting_for_user':
        return 'renderer'
    if report.get('advice_repairable') and report.get('advice_attempts',0)<=max_advice_repairs:
        return 'final_advice_stage'
    if (not report.get('general_route')
            and (report.get('composition_status')=='failed' or (report.get('output_guard') or {}).get('status')=='rejected')):
        return 'safe_fallback'
    return 'renderer'
