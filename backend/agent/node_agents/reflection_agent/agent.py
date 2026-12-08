"""Reflection: Fund 순수 연산 재현 + Fund 작업 일괄 LLM 의미 검수. State 직접 수정 없음.

권한 경계
- 검색(Product/Policy) 결과의 의미 판단은 Search Agent 선별기(LLM 제약 검토)와
  Evidence 규칙 검수가 담당한다. Reflection은 검색 결과를 의미 검수 대상으로
  다시 판정하지 않고, Fund 검수의 근거 문맥으로만 사용한다.
- 의미 검수 판정은 작업(task/run) 단위로 독립적이다. 한 작업의 누락·형식 오류나
  모델 장애가 다른 작업의 검수 결과를 무효화하지 않는다.
"""
from __future__ import annotations
import json
from copy import deepcopy
from agent.nodes.review_common import (active_tasks,current_result,current_reviews,obj,rows,text,verdict,review_passed)
from agent.node_agents.final_advice_agent.tools.result_resolver import latest_question
from .llm import OpenAIReflectionModel, ReflectionAPIError

MAX_CONTEXT_BYTES=160_000
MAX_ISSUES=8
MAX_ISSUE_CHARS=400
SEMANTIC_AGENTS=frozenset({'fund'})
# 응답 형식만 깨진 경우 한 번 교정 호출한다. 전송 장애/시간 초과는 재시도하지 않는다.
REPAIRABLE_ERRORS=frozenset({'OPENAI_INCOMPLETE_RESPONSE','OPENAI_INVALID_TOOL_CALL','OPENAI_INVALID_ARGUMENTS','REFLECTION_SCHEMA'})
MISSING_REVIEW='의미 검수 결과가 누락되었습니다.'
FAILED_REVIEW='의미 검수를 완료하지 못했습니다.'


def replay_fund(output):
    """Fund 원본 도구를 같은 입력으로 재현한다. 새 입력/계산 결과는 절대 채택하지 않는다."""
    from agent.node_agents.fund_agent.tools import discover_tools
    from agent.node_agents.fund_agent.runtime.core import json_value
    specs=discover_tools(); data=output['data']; errors=[]
    for record in data['calculations']:
        try:
            spec=specs[record['tool']]; e=data['calculation_evidence'][record['evidence_ref']]
            expected=json_value(spec.function(spec.schema.model_validate(e['inputs'])))
            if expected!=record['data']: errors.append(f"계산 {record['alias']}의 원본 수치와 재현 결과가 다릅니다.")
        except Exception:
            errors.append(f"계산 {record.get('alias','unknown')}의 입력 또는 도구를 재현할 수 없습니다.")
    return errors


def _projection_checks(state,task,out):
    if task['agent']!='fund': return []
    branch=next((s for s in rows(obj(state.get('scenario_state')).get('scenarios')) if s.get('id')==task.get('scenario_id')),None)
    errors=[]
    for r in rows(out['data'].get('calculations')):
        if r.get('tool')!='project_future_assets': continue
        d=obj(r.get('data')); e=obj(obj(out['data'].get('calculation_evidence')).get(r.get('evidence_ref'))); inputs=obj(e.get('inputs'))
        expected=obj(obj(branch).get('assumptions')).get('horizon_months')
        if expected is not None and inputs.get('horizon_months')!=expected:
            errors.append('시나리오 평가 기간과 Fund 자산 전망 기간이 다릅니다.')
        schedule=rows(d.get('schedule'))
        if len(schedule)!=inputs.get('horizon_months') or [x.get('month') for x in schedule]!=list(range(1,len(schedule)+1)):
            errors.append('월별 전망의 평가 기간 또는 월 순서가 일치하지 않습니다.')
    return errors


def _compact_value(v):
    # Keep numeric conditions, omit full schedules and large free text. A bounded
    # context failure is explicit, never silently considered semantically checked.
    if isinstance(v,dict):
        return {k:_compact_value(x) for k,x in v.items() if k not in ('schedule','official_url','application_url','review_text')}
    if isinstance(v,list): return [_compact_value(x) for x in v]
    return v[:1800] if isinstance(v,str) else v


def _context(state,tasks,targets):
    results=obj(state.get('agent_results')); selected=[]
    for task in tasks:
        tid=task['task_id']; out=results[tid]; data=out['data']
        if task['agent']=='fund':
            payload={'calculations':[{'alias':r['alias'],'tool':r['tool'],'data':_compact_value(r['data']),
                'inputs':_compact_value(data['calculation_evidence'][r['evidence_ref']]['inputs']),
                'provenance':_compact_value(r.get('provenance',[]))} for r in data['calculations']], 'as_of':data.get('as_of')}
        else:
            payload=_compact_value({k:data[k] for k in ('mode','candidates','facts','search_meta') if k in data})
        selected.append({'task_id':tid,'run_id':out['run_id'],'agent':task['agent'],'scenario_id':task.get('scenario_id'),
            'depends_on':task.get('depends_on',[]),'objective':task.get('objective'),'warnings':out['warnings'],'data':payload,
            **({'candidate_scope':deepcopy(task['candidate_scope'])} if task.get('candidate_scope') else {})})
    ctx={'user_query':latest_question(state),'intent':_compact_value({k:v for k,v in obj(state.get('intent')).items() if k in ('purpose','operation','analysis_mode','strategy_preference')}),
         'scenarios':_compact_value(rows(obj(state.get('scenario_state')).get('scenarios'))),'targets':targets,'results':selected}
    if len(json.dumps(ctx,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode())>MAX_CONTEXT_BYTES:
        raise ValueError('REFLECTION_CONTEXT_LIMIT')
    return ctx


def _issues(raw,status):
    issues=[x.strip()[:MAX_ISSUE_CHARS] for x in raw if isinstance(x,str) and x.strip()][:MAX_ISSUES] if isinstance(raw,list) else []
    if status!='passed' and not issues: issues=['의미 검수에서 구체적 사유 없이 확인이 필요하다고 판정했습니다.']
    return issues


def _context_tasks(targets,available):
    """검수 대상 Fund와 그 선행 근거(검색 등), 그리고 시나리오 혼용 점검용 다른 Fund 결과."""
    by_id={t['task_id']:t for t in available}; keep=set(); stack=[t['task_id'] for t in targets]
    while stack:
        tid=stack.pop()
        if tid in keep or tid not in by_id: continue
        keep.add(tid); stack.extend(by_id[tid].get('depends_on',[]))
    keep.update(t['task_id'] for t in available if t['agent'] in SEMANTIC_AGENTS)
    return [t for t in available if t['task_id'] in keep]


def _validate_model(result,targets):
    """작업별 판정만 채택한다. 잘못된 항목은 버리고, 누락된 대상만 needs_check가 된다.
    최상위 구조가 깨진 응답만 전체 실패(REFLECTION_SCHEMA)로 처리한다."""
    if not isinstance(result,dict) or not isinstance(result.get('reviews'),list): raise ValueError('REFLECTION_SCHEMA')
    expected={t['task_id']:t['target_run_id'] for t in targets}; out={}
    for r in result['reviews']:
        if not isinstance(r,dict): continue
        tid=r.get('task_id'); status=r.get('status')
        if (not text(tid) or tid in out or tid not in expected or r.get('target_run_id')!=expected[tid]
                or status not in ('passed','needs_check','revise')): continue
        out[tid]=verdict(status,_issues(r.get('issues'),status))
    for tid in expected:
        out.setdefault(tid,verdict('needs_check',[MISSING_REVIEW]))
    return out


def _semantic_review(model,context,targets,config):
    """일괄 의미 검수. 형식 오류는 1회 교정하며 그 밖의 장애는 호출자에게 전달한다."""
    calls=0
    for attempt in range(2):
        calls+=1
        try:
            return _validate_model(model.invoke(context,config=config),targets),calls
        except (ReflectionAPIError,ValueError) as exc:
            if attempt or str(exc) not in REPAIRABLE_ERRORS: raise _Failed(type(exc).__name__,calls) from None
        except Exception as exc:
            raise _Failed(type(exc).__name__,calls) from None
    raise _Failed('ReflectionAPIError',calls)


class _Failed(RuntimeError):
    def __init__(self,error_type,calls):
        super().__init__(error_type); self.error_type=error_type; self.calls=calls


def run_reflection(state,*,model=None,config=None,semantic=True,replay=None):
    """검색 작업은 규칙 검수만, Fund 작업은 재현 후 일괄 의미 검수(형식 오류 시 1회 교정).
    재현·의미 검수에 실패한 Fund 작업은 passed로 승격하지 않으며, 그 실패는 해당
    작업과 그 하위 작업에만 전파된다. `replay`/`model` 주입은 오프라인 테스트 경계다.
    """
    plan=obj(state.get('execution_plan')); results=obj(state.get('agent_results')); reviews=current_reviews(state)
    stats={'passed':0,'needs_check':0,'revise':0,'reused':0,'model_calls':0,'semantic_status':'not_required'}
    replay=replay or replay_fund; new=[]; reusable=[]
    for t in active_tasks(state):
        tid=t['task_id']; out=results.get(tid)
        if not current_result(t,out,plan.get('revision')): continue
        review=reviews.setdefault(tid,{'target_run_id':t['run_id']})
        if not review_passed(reviews,t,'evidence'):
            # Evidence owns the rejection; do not generate another independent retry reason.
            review['reflection']=verdict('needs_check',['Evidence 검수 통과 전 분석 검수를 확정할 수 없습니다.']); continue
        if 'reflection' in review:
            stats['reused']+=1
            if review_passed(reviews,t,'reflection'): reusable.append(t)
            continue
        try:
            errors=_projection_checks(state,t,out)
            if t['agent']=='fund': errors.extend(replay(out))
        except Exception:
            errors=['계산 원본의 분석 검증을 완료할 수 없습니다.']
        if errors: review['reflection']=verdict('revise',errors)
        else: new.append(t)
    # Prevent semantic review of descendants of rejected or unavailable evidence.
    # Do not request redundant retries for descendants: the Supervisor invalidates the chain.
    by_id={t['task_id']:t for t in active_tasks(state)}
    for _ in range(len(by_id)):
        removed=False
        for t in [*reusable,*new]:
            if any(dep not in by_id or not review_passed(reviews,by_id[dep],'evidence')
                   or obj(obj(reviews.get(dep)).get('reflection')).get('status') in ('revise','needs_check')
                   for dep in t.get('depends_on',[])):
                reviews[t['task_id']]['reflection']=verdict('needs_check',['필수 선행 작업이 검수되지 않았습니다.'])
                if t in reusable: reusable.remove(t)
                if t in new: new.remove(t)
                removed=True
        if not removed: break
    # 검색 작업은 Search 선별기와 Evidence가 의미·근거를 이미 검수했다. Fund 계산만
    # 사용자 질문/시나리오/선행 근거와의 의미 정합성을 LLM으로 검수한다.
    targets=[t for t in new if t['agent'] in SEMANTIC_AGENTS]
    for t in new:
        if t not in targets: reviews[t['task_id']]['reflection']=verdict('passed')
    if targets and not semantic:
        stats['semantic_status']='disabled'
        for t in targets: reviews[t['task_id']]['reflection']=verdict('passed')
    elif targets:
        refs=[{'task_id':t['task_id'],'target_run_id':t['run_id']} for t in targets]
        try:
            context=_context(state,_context_tasks(targets,[*reusable,*new]),refs)
            if model is None: model=OpenAIReflectionModel.from_env()
            checked,stats['model_calls']=_semantic_review(model,context,refs,config)
            stats['semantic_status']='completed' if all(c['issues']!=[MISSING_REVIEW] for c in checked.values()) else 'partial'
        except Exception as exc:
            import logging
            error_type=exc.error_type if isinstance(exc,_Failed) else type(exc).__name__
            logging.getLogger(__name__).warning('Reflection semantic review failed: %s',error_type)
            stats.update(semantic_status='failed',error_type=error_type,model_calls=getattr(exc,'calls',stats['model_calls']))
            checked={r['task_id']:verdict('needs_check',[FAILED_REVIEW]) for r in refs}
        for t in targets: reviews[t['task_id']]['reflection']=checked[t['task_id']]
    # Propagate a failed semantic verdict to consumers after the batched result as well.
    for _ in range(len(by_id)):
        changed=False
        for t in active_tasks(state):
            if review_passed(reviews,t,'reflection') and any(dep not in by_id or not review_passed(reviews,by_id[dep],'reflection') for dep in t.get('depends_on',[])):
                reviews[t['task_id']]['reflection']=verdict('needs_check',['필수 선행 작업의 분석 검수가 통과하지 않았습니다.'])
                changed=True
        if not changed: break
    for r in reviews.values():
        status=obj(r.get('reflection')).get('status')
        if status in ('passed','needs_check','revise'): stats[status]+=1
    return reviews,stats
