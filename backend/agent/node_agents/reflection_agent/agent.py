"""Reflection: Fund 순수 연산 재현 + 조건부 일괄 LLM 의미 검수. State 직접 수정 없음."""
from __future__ import annotations
import json
from copy import deepcopy
from agent.nodes.review_common import (active_tasks,current_result,current_reviews,obj,rows,text,strings,verdict,review_passed)
from agent.node_agents.final_advice_agent.tools.result_resolver import latest_question
from .llm import OpenAIReflectionModel

MAX_CONTEXT_BYTES=160_000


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


def _validate_model(result,targets):
    if not isinstance(result,dict) or set(result)!={'reviews'} or not isinstance(result['reviews'],list): raise ValueError('REFLECTION_SCHEMA')
    expected={t['task_id']:t['target_run_id'] for t in targets}; out={}
    for r in result['reviews']:
        if not isinstance(r,dict) or set(r)!={'task_id','target_run_id','status','issues'}: raise ValueError('REFLECTION_SCHEMA')
        tid=r['task_id']; issues=r['issues']; status=r['status']
        if (not text(tid) or tid in out or tid not in expected or r['target_run_id']!=expected[tid]
                or status not in ('passed','needs_check','revise') or not strings(issues) or len(issues)>8
                or any(len(x)>400 for x in issues) or status!='passed' and not issues): raise ValueError('REFLECTION_SCHEMA')
        out[tid]=verdict(status,issues)
    if set(out)!=set(expected): raise ValueError('REFLECTION_TARGETS')
    return out


def run_reflection(state,*,model=None,config=None,semantic=True,replay=None):
    """단독 단순 검색은 규칙만, Fund 또는 복합 작업은 최대 한 번 의미 검수.
    실제 재현 및 검수 실패는 passed로 승격하지 않는다.
    `replay`/`model` 주입은 오프라인 테스트 경계다.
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
    if new:
        tasks = active_tasks(state)
        work_count = len(tasks)
        independent_searches = all(
            t['agent'] in ('product', 'policy') and not t['depends_on'] and t.get('scenario_id') is None
            for t in tasks
        )
        if independent_searches:
            # An empty or unavailable independent search has nothing to compare.
            # The surviving search still goes through evidence and projection checks.
            work_count = sum(
                bool(results[t['task_id']]['data'].get('candidates') or results[t['task_id']]['data'].get('facts'))
                for t in [*reusable, *new]
            )
        complex_request=((work_count>1 and not independent_searches)
                         or any(t['agent']=='fund' for t in new)
                         or obj(state.get('intent')).get('operation')=='compare')
        if semantic and complex_request:
            targets = [
                {'task_id': t['task_id'], 'target_run_id': t['run_id']}
                for t in new
            ]
            try:
                # Reused current results provide context but are not independently promoted.
                context = _context(state, [*reusable, *new], targets)
                if model is None:
                    model = OpenAIReflectionModel.from_env()

                stats['model_calls'] = 1
                checked = _validate_model(
                    model.invoke(context, config=config), targets
                )

                for t in new:
                    reviews[t['task_id']]['reflection'] = checked[t['task_id']]

                stats['semantic_status'] = 'completed'

            except Exception as exc:
                import logging
                logging.getLogger(__name__).exception(
                    'Reflection semantic review failed: %s',
                    type(exc).__name__,
                )

                stats['semantic_status'] = 'failed'
                stats['error_type'] = type(exc).__name__

                for t in new:
                    reviews[t['task_id']]['reflection'] = verdict(
                        'needs_check',
                        ['의미 검수를 완료하지 못했습니다.']
                    )
        else:
            stats['semantic_status']='disabled' if not semantic and complex_request else 'not_required'
            for t in new: reviews[t['task_id']]['reflection']=verdict('passed')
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
