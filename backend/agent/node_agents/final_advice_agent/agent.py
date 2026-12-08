"""상위 State를 읽어 Final Advice 초안을 생성하는 독립 실행기."""
from __future__ import annotations
from .contracts import AdviceResult, AdviceContractError, AdviceBlocked
from .tools.result_resolver import resolve_state
from .tools.comparison import compare_if_needed
from .tools.response_builder import add_difference_refs, make_context, build_advice
from .llm.openai_api import OpenAIAdviceModel, AdviceAPIError
from .tools.safe_fallback import fallback_draft


def _diagnostics(resolved=None, *, code=None, model_calls=0, comparison=None):
    return {'code':code,'model_calls':model_calls,'accepted_task_ids':list(resolved.accepted) if resolved else [],
            'blocked_tasks':dict(resolved.blocked) if resolved else {},'omissions':list(resolved.omissions) if resolved else [],
            'reference_count':len(resolved.items) if resolved else 0,
            'comparison_status':comparison['status'] if comparison else 'not_requested'}


def resolve_for_advice(state, *, general=False):
    """DB/LLM 호출 없이 준비. 검수 노드가 없는 경우 임의 통과 처리하지 않는다."""
    resolved=resolve_state(state,general=general)
    from agent.candidates.partial_fund import mark_partial_omissions
    mark_partial_omissions(resolved)
    if not general and not resolved.accepted:
        return resolved,None
    comparison=compare_if_needed(resolved)
    add_difference_refs(resolved,comparison)
    return resolved,comparison


def prepare_advice(state, *, general=False):
    resolved,comparison=resolve_for_advice(state,general=general)
    context=make_context(resolved,comparison) if general or resolved.accepted else None
    if context is not None and not general:
        from agent.nodes.presentation import build_coverage, assessments
        context['objective_coverage']=build_coverage(state,resolved)
        context['condition_assessments']={key:{**{k:v for k,v in item.items() if k!='conditions'},
            'conditions':[{k:v for k,v in row.items() if k!='source_text'} for row in item['conditions']]} for key,item in assessments(resolved).items()}
        context['coverage_instruction']='부분 성공은 확인된 계산을 우선 설명하고 실제로 누락된 목적만 명시하세요. condition_assessments의 catalog_record 판정을 유지합니다. not_listed는 공시상 별도 조건 미기재로 상담을 진행하고, 명시적으로 없는 조건은 없음으로 전달합니다. 실제 제한·충돌·필수 미확인 항목만 구체적으로 안내하며 가입 자격과 판매 상태를 분리합니다. 수치와 원문 인용은 기존 참조 토큰 규칙을 따르세요.'
    return resolved,comparison,context


def run_final_advice(state, *, model=None, config=None, general=False, draft_sink=None, repair_code=None, repair_details=None) -> AdviceResult:
    resolved=None; comparison=None; calls=0
    try:
        resolved,comparison,context=prepare_advice(state,general=general)
        if context is None:
            return {'status':'blocked','final_advice':None,'diagnostics':_diagnostics(resolved,code='NO_VERIFIED_RESULTS')}
        if not general and not resolved.items and not resolved.outcomes:
            return {'status':'blocked','final_advice':None,'diagnostics':_diagnostics(resolved,code='NO_USABLE_REFERENCES')}
        if repair_code is not None:
            context['repair_feedback']={'code':str(repair_code)[:120],
                'instruction':'실패한 필드에서 원본 C/M/F/T/D 토큰을 사용하고 해당 refs에 선언하세요. 자료의 숫자를 직접 복사하거나 근거 없는 수치·링크를 넣지 마세요. 토큰 없는 summary/warnings는 정성적인 문장만 작성하세요.',
                'details':repair_details or {}}
            if repair_code == 'UNVERIFIED_POLICY_BENEFIT_ORDER':
                context['repair_feedback']['instruction'] = '순위·우열을 삭제하고 각 후보의 공시 금액과 지급 조건을 참조로 설명하세요. 검증된 비교는 서버가 붙입니다.'
        draft = None
        if resolved.info_template in ('product_lookup', 'policy_lookup'):
            draft = fallback_draft(resolved, lookup=True)
        if draft is None:
            if resolved.info_template:
                context['response_instruction'] = '사용자가 물은 상품이나 정책이 무엇이고 어떤 조건이 있는지 소개하세요. 목록은 항목별로 짧게 설명하세요.'
            if model is None: model=OpenAIAdviceModel.from_env()
            calls=1
            draft=model.invoke(context,config=config)
        advice=build_advice(resolved,draft,comparison)
        if draft_sink is not None:
            from copy import deepcopy
            draft_sink(deepcopy(draft))
        partial=bool(resolved.blocked or resolved.omissions or (comparison and comparison['status']=='not_comparable') or (context.get('objective_coverage') or {}).get('status')=='partial')
        return {'status':'partial' if partial else 'draft_ready','final_advice':advice,
                'diagnostics':_diagnostics(resolved,model_calls=calls,comparison=comparison)}
    except AdviceBlocked as exc:
        return {'status':'needs_input' if exc.needs_input else 'blocked','final_advice':None,'diagnostics':_diagnostics(resolved,code=exc.code,model_calls=calls,comparison=comparison)}
    except (AdviceContractError, AdviceAPIError) as exc:
        diagnostics=_diagnostics(resolved,code=str(exc),model_calls=calls,comparison=comparison)
        if isinstance(exc,AdviceContractError) and exc.details: diagnostics['error_details']=exc.details
        return {'status':'failed','final_advice':None,'diagnostics':diagnostics}
    except Exception as exc:
        # Do not expose prompts, financial data, API keys or raw exception messages.
        return {'status':'failed','final_advice':None,'diagnostics':_diagnostics(resolved,code='ADVICE_ERROR:'+type(exc).__name__,model_calls=calls,comparison=comparison)}


def run_safe_fallback(state, *, general=False, draft_sink=None) -> AdviceResult:
    """After bounded generation/guard failure only. Never bypass pending or failed reviews."""
    resolved=None; comparison=None
    try:
        resolved,comparison=resolve_for_advice(state,general=general)
        draft=fallback_draft(resolved)
        if draft is None:
            return {'status':'blocked','final_advice':None,'diagnostics':_diagnostics(resolved,code='FALLBACK_NO_VERIFIED_DISPLAY',comparison=comparison)}
        advice=build_advice(resolved,draft,comparison)
        if draft_sink is not None:
            from copy import deepcopy
            draft_sink(deepcopy(draft))
        return {'status':'partial','final_advice':advice,'diagnostics':{**_diagnostics(resolved,comparison=comparison),'composition_mode':'safe_fallback'}}
    except AdviceBlocked as exc:
        return {'status':'needs_input' if exc.needs_input else 'blocked','final_advice':None,'diagnostics':_diagnostics(resolved,code=exc.code,comparison=comparison)}
    except Exception as exc:
        return {'status':'failed','final_advice':None,'diagnostics':_diagnostics(resolved,code='FALLBACK_ERROR:'+type(exc).__name__,comparison=comparison)}
