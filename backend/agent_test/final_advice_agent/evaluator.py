from copy import deepcopy
from ..common.metrics import check, exact, at
from ..common.report import record
from ..common.judge import semantic_checks
from ..common.trace import current_trace


def run(case,opts):
    from agent.node_agents.final_advice_agent.agent import run_final_advice
    from agent.node_agents.final_advice_agent.testing.fixtures import case as fixture_case, ReplayModel
    log=current_trace()
    inp=case['input'];exp=case['expected']
    state=deepcopy(inp['state']) if 'state' in inp else fixture_case(inp['fixture'])
    state['messages']=[{'role':'user','content':case['question']}]
    if inp.get('state_overlay'):state.update(deepcopy(inp['state_overlay']))
    model=ReplayModel() if opts.mode=='fixture' else None
    drafts=[]
    def draft_sink(draft):
        drafts.append(draft)
        log.emit('advice.draft','process',data=draft,message='기존 draft_sink에 전달된 구조화 초안 (검증 통과 후 관찰)')
    out=log.call('advice.compose',run_final_advice,state,model=model,general=inp.get('general',False),draft_sink=draft_sink,
                 input_data={'state':state,'general':inp.get('general',False),'source':'replay' if model else 'live'},message='Final Advice에 전달한 실제 State',console=True)
    log.emit('advice.diagnostics','process',data=out.get('diagnostics'),message='근거 채택·누락·비교 상태',source='returned_record')

    final=out.get('final_advice') or {}; diag=out.get('diagnostics') or {}; checks=[check('advice_status','grounding',out['status'] in exp.get('statuses',['draft_ready','partial']),expected=exp.get('statuses',['draft_ready','partial']),actual=out['status'])];metrics={}
    if 'accepted_task_ids' in exp:checks.append(exact('accepted_tasks','grounding',sorted(diag.get('accepted_task_ids',[])),sorted(exp['accepted_task_ids'])))
    if 'comparison_status' in exp:checks.append(exact('comparison_status','ranking',diag.get('comparison_status'),exp['comparison_status']))
    if final:
        known_candidates={c['candidate_id'] for r in (state.get('agent_results') or {}).values() for c in (r.get('data') or {}).get('candidates',[])}
        returned=[];number_checks=[]
        for s in final.get('sections',[]):
            for ref in s.get('candidate_refs',[]):
                if isinstance(ref,dict) and ref.get('candidate_id'):returned.append(ref['candidate_id'])
            for m in s.get('metrics',[]):
                # Only compare actual structured metrics when supplied independently in the gold.
                for rule in exp.get('metric_values',[]):
                    if m.get('name')==rule['name'] and (not rule.get('candidate_id') or m.get('candidate_id')==rule['candidate_id']):
                        number_checks.append(exact('metric:'+rule['name'],'grounding',m.get('value'),rule['value'],critical=True))
        checks.append(check('known_candidate_references','grounding',set(returned)<=known_candidates,expected=sorted(known_candidates),actual=returned,critical=True))
        checks.extend(number_checks)
        if number_checks:metrics['numeric_accuracy']=sum(c['status']=='pass' for c in number_checks)/len(number_checks)
        if exp.get('metric_values') and not number_checks:checks.append(check('expected_metric_reference','grounding',False,expected=exp['metric_values'],actual=[]))
        for path,value in exp.get('output_paths',{}).items():checks.append(exact('path:'+path,'grounding',at(out,path),value))
    criteria=deepcopy(exp.get('semantic_checks',[]))
    if exp.get('recommended_ids'):
        criteria.insert(0,{'id':'top1_recommendation','group':'ranking','description':'명확하게 가장 우선 추천한 후보가 다음 공동 최적 후보 중 하나여야 한다. 단순 언급/비교표 등장은 추천으로 보지 않는다: '+', '.join(exp['recommended_ids'])+'; 후보 이름과 ID 대응은 입력 State를 참조한다.'})
        # Judge needs the resolved fixture State, not just its name. It is supplied to grading only.
    judge_case={**case,'input':{**inp,'resolved_state':state}}
    sem,obs=semantic_checks(judge_case,{'final_advice':final,'diagnostics':diag},criteria,enabled=opts.judge and opts.mode=='live',model=opts.judge_model)
    checks+=sem
    for c in sem:
        if c['name']=='top1_recommendation' and c['status'] in {'pass','fail'}:metrics['top1_recommendation_accuracy']=float(c['status']=='pass')
    rec=record(case,out,checks,metrics=metrics,observations={'llm_calls':0 if model else diag.get('model_calls'),'total_tokens':0 if model else None,'drafts':drafts,'source':'replay_contract_only' if model else 'live_llm_with_synthetic_verified_state',**obs},review='Replay does not measure natural language quality' if model and criteria else None)
    code=str(diag.get('code') or '')
    if out['status']=='failed' and any(x in code.upper() for x in ('API','HTTP','CONNECTION','TIMEOUT')):rec['status']='execution_error';rec['error_type']='AdviceModelError'
    return rec
