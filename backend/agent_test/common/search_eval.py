"""Search-agent evaluation with independent gold; fixture retriever never reads gold."""
from __future__ import annotations
from copy import deepcopy
from datetime import date
from .metrics import check, exact, na, at, ranked_metrics
from .report import record
from .options import NotSupported
from .judge import semantic_checks
from .trace import current_trace


def candidate_id(c, domain):
    key='product_id' if domain=='product' else 'policy_id'
    if c.get(key):return c[key]
    val=c.get('candidate_id') or (c.get('ref') or {}).get('candidate_id')
    if isinstance(val,str) and val.startswith(domain+':'):return val[len(domain)+1:]
    return val


def run(case, opts, domain):
    from agent.node_agents.search.console import make_payload, mock_selector, fixture_searcher, make_agent
    from agent.node_agents.search.retrieval import live_search
    from agent.node_agents.search.selector import live_review
    from agent.node_agents.search.planner import LivePlanner
    log=current_trace()
    inp=deepcopy(case['input']); expected=case['expected']; ev=case.get('evaluation',{})
    fixture=case['kind']=='fixture_search'
    if opts.mode=='fixture' and not fixture:raise NotSupported('Live catalog case cannot be evaluated offline')
    if opts.mode=='live' and fixture:raise NotSupported('Synthetic fixture is not a live catalog evaluation')
    k=ev.get('top_k',3); spec=deepcopy(inp['search_spec'])
    if not fixture and inp.get('delegate',True):spec['planning']='agent'
    # The explicitly authored request spec is input, not a reference answer.
    payload=make_payload(domain,case['question'],spec,inp.get('profile_view',{}))
    payload['objective']=inp.get('objective',case['question'])
    payload['candidate_limit']=inp.get('candidate_limit',k)
    if inp.get('consultation_inputs'):payload['consultation_inputs']=inp['consultation_inputs']
    calls=[]; retrieval=[]; selections=[]; plans=[]
    searcher=fixture_searcher(inp['catalog']) if fixture else live_search
    selector=mock_selector if fixture else live_review
    def retrieval_view(result):
        hits=result if isinstance(result,list) else result.get('hits',[])
        return {'hit_count':len(hits),'retrieved_ids':[h.get('source_id') for h in hits],
                'outcome':result.get('outcome') if isinstance(result,dict) else None,
                'warnings':result.get('warnings') if isinstance(result,dict) else None,
                'result':result}
    def observe_search(req):
        calls.append(deepcopy(req)); result=log.call('search.retrieve',searcher,req,input_data=req,message='합성 카탈로그 조회' if fixture else '실제 Neo4j 검색',console=True,result_view=retrieval_view);retrieval.append(deepcopy(result));return result
    def observe_select(ctx):
        result=log.call('search.select',selector,ctx,input_data={'review_pool_ids':[x.get('source_id') for x in ctx.get('hits',[])],'context':ctx},message='후보 검토 및 선택' + (' (고정 selector)' if fixture else ''),console=True);selections.append({'review_pool_ids':[x.get('source_id') for x in ctx.get('hits',[])],'decision':deepcopy(result)});return result
    planner=None if fixture else LivePlanner()
    def observe_plan(*args,**kwargs):
        value=log.call('search.plan',planner,*args,input_data={'domain':args[0] if args else domain,'question':args[1] if len(args)>1 else case['question'],**kwargs},message='검색 계획 또는 재계획',console=True,**kwargs)
        plans.append(deepcopy(value));return value
    agent=make_agent(domain,observe_search,observe_select,planner=None if fixture else observe_plan)
    if fixture and case.get('evaluation_as_of'):agent.today=lambda:date.fromisoformat(case['evaluation_as_of'])
    actual=log.call('search.agent',agent.invoke,payload,input_data=payload,message='검색 에이전트 실제 입력',console=True)
    data=actual.get('data') or {}; rows=data.get('candidates') or []
    ids=[candidate_id(c,domain) for c in rows]; ids=[i for i in ids if isinstance(i,str)]
    log.emit('search.candidate_order','process',data={'candidate_ids':ids,'candidates':[{'id':candidate_id(c,domain),'name':c.get('name'),'rank':c.get('rank'),'eligibility':c.get('eligibility'),'selected_rate_option_id':c.get('selected_rate_option_id'),'rate_options':(c.get('key_attributes') or {}).get('rate_options'),'benefits':(c.get('key_attributes') or {}).get('benefits'),'availability':c.get('availability')} for c in rows],'search_meta':data.get('search_meta'),'warnings':actual.get('warnings'),'needed_fields':actual.get('needed_fields')},message=f'최종 후보 {len(rows)}건 / 반환 순서',source='returned_record',console=True)
    checks=[exact('expected_status','constraints',actual.get('status'),expected.get('expected_status','completed')),
            check('unique_candidate_ids','constraints',len(ids)==len(set(ids))==len(rows),expected='unique nonempty IDs',actual=ids),
            check('candidate_budget','constraints',len(rows)<=k,expected=k,actual=len(rows))]
    excluded=set(expected.get('excluded_ids',[])); relevant=set(expected.get('relevant_ids',[]))
    full=ev.get('relevance_set_complete',False)
    # No claim of exhaustive quality for old reference examples or unverified live snapshots.
    version_match=fixture  # no independently verified Live catalog fingerprint in this baseline
    date_match=fixture or not case.get('evaluation_as_of') or bool(calls) and all(r.get('as_of')==case['evaluation_as_of'] for r in calls)
    if not fixture and not version_match:
        full=False;checks.append(check('catalog_snapshot','constraints',expected=case.get('data_version'),actual=opts.data_version,note='Live snapshot not independently verified; supplied version label is diagnostic only'))
    elif not date_match:
        full=False;checks.append(check('catalog_as_of','constraints',expected=case['evaluation_as_of'],actual=[r.get('as_of') for r in calls],note='Live evaluation date differs; reference not official'))
    else:checks.append(na('catalog_snapshot','constraints','Synthetic input' if fixture else 'Declared snapshot matched'))
    if excluded and version_match and date_match:
        checks.append(check('excluded_candidates','constraints',not bool(set(ids)&excluded),expected=sorted(excluded),actual=sorted(set(ids)&excluded),critical=True))
    if full and relevant:
        checks.append(check('relevance_of_candidates','constraints',bool(ids) and set(ids)<=relevant,expected=sorted(relevant),actual=ids,score=len(set(ids)&relevant)/len(ids) if ids else 0.0))
    if not full and relevant:
        checks.append(check('reference_only','ranking',expected=sorted(relevant),actual=ids,note='Nonexhaustive reference: an alternate candidate needs independent review'))
    for c in rows:
        cid=candidate_id(c,domain); status=(c.get('eligibility') or {}).get('status')
        checks.append(check(f'no_ineligible:{cid}','constraints',status!='ineligible' and c.get('availability') not in {'expired','upcoming'},actual={'eligibility':status,'availability':c.get('availability')},critical=True))
        if version_match and date_match and cid in expected.get('eligibility_status',{}):
            checks.append(exact(f'eligibility:{cid}','constraints',status,expected['eligibility_status'][cid],critical=status=='eligible' and expected['eligibility_status'][cid]=='needs_check'))
        refs=c.get('evidence_refs') or []
        checks.append(check(f'evidence:{cid}','facts',bool(refs),actual=refs))
        for path,value in (expected.get('expected_facts',{}).get(cid,{}) if version_match and date_match else {}).items():
            checks.append(exact(f'fact:{cid}:{path}','facts',at(c,path),value))
        if version_match and date_match and cid in expected.get('expected_rate_option_ids',{}):
            allowed=expected['expected_rate_option_ids'][cid];allowed=allowed if isinstance(allowed,list) else [allowed]
            checks.append(check(f'rate_option:{cid}','facts',c.get('selected_rate_option_id') in allowed,expected=allowed,actual=c.get('selected_rate_option_id')))
    metrics=ranked_metrics(ids,relevant,expected.get('optimal_ids',[]),k=k,complete=full,grades=expected.get('relevance_grades'))
    if rows:
        metrics['constraint_satisfaction_rate']=sum((c.get('eligibility') or {}).get('status')!='ineligible' and c.get('availability') not in {'expired','upcoming'} and (not (version_match and date_match) or candidate_id(c,domain) not in excluded) and (not full or candidate_id(c,domain) in relevant) for c in rows)/len(rows)
        metrics['conditional_candidate_rate']=sum((c.get('eligibility') or {}).get('status')=='needs_check' for c in rows)/len(rows)
    if version_match and date_match and expected.get('expected_outcome') is not None:
        checks.append(exact('search_outcome','constraints',(data.get('search_meta') or {}).get('outcome'),expected['expected_outcome']))
    if full and relevant:
        # Compare candidate coverage to attainable top k. Keep standard Recall@k separate.
        target=min(len(relevant),k);got=len(set(ids[:k])&relevant)
        checks.append(check('top_k_coverage','ranking',got==target,expected=target,actual=got,score=got/target))
    if metrics['optimal_hit@1'] is not None:
        checks.append(check('optimal_hit@1','ranking',bool(metrics['optimal_hit@1']),expected=expected['optimal_ids'],actual=ids[:1]))
    ndcg=metrics.get(f'ndcg@{k}')
    if ndcg is not None:checks.append(check(f'ndcg@{k}','ranking',ndcg>=ev.get('ndcg_min',.9),expected=ev.get('ndcg_min',.9),actual=ndcg,score=ndcg))
    if full and expected.get('expected_outcome')=='no_match':
        checks.append(check('empty_result','constraints',not rows,expected=[],actual=ids));metrics['no_match_accuracy']=float(not rows and (data.get('search_meta') or {}).get('outcome')=='no_match')
    # Distinguish retrieval and selection failures. Fixed fixture retrieval is NOT retrieval quality.
    rawids=[]
    for r in retrieval:
        rawids.extend(h.get('source_id') for h in (r if isinstance(r,list) else r.get('hits',[])))
    if not fixture and relevant:
        metrics['retriever_reference_hit']=float(bool(set(rawids)&relevant))
        if full:metrics['retriever_recall']=len(set(rawids)&relevant)/len(relevant)
    if not fixture and expected.get('reference_rate_option_ids'):
        options={o.get('rate_option_id') for c in rows for o in (c.get('key_attributes') or {}).get('rate_options',[])}
        metrics['reference_rate_option_hit']=float(bool(options&set(expected['reference_rate_option_ids'])))
    sem,judge=semantic_checks(case,actual,expected.get('semantic_checks',[]),enabled=opts.judge and not fixture,model=opts.judge_model);checks+=sem
    obs={'search_calls':len(calls),'selector_calls':len(selections),'search_requests':calls,'retrieved_ids':rawids,'selections':selections,'planner_outputs':plans,'snapshot_verified':bool(fixture),'data_version_label':opts.data_version,'source':'synthetic_catalog' if fixture else 'live_neo4j','llm_calls':None if not fixture else 0,**judge}
    rec=record(case,actual,checks,metrics=metrics,observations=obs)
    rec['eligible_for_aggregation']=bool(version_match and date_match and (fixture or full))
    if actual.get('status')=='failed' and any(str(w).startswith(('RETRIEVER_FAILED','SELECTOR_FAILED','PLAN_FAILED','SEARCH_PLAN_UNAVAILABLE')) for w in actual.get('warnings',[])):
        rec['status']='execution_error';rec['error_type']='SearchRuntimeFailure'
    if relevant and not set(ids)&relevant:
        # A reference hit/miss is diagnostic when the live oracle is incomplete.
        rec['reference_miss_stage']='selection_boundary' if set(rawids)&relevant else 'retrieval_boundary' if calls else 'no_search_observed'
        if full:rec['failure_type']='candidate_selection_error' if set(rawids)&relevant else 'retrieval_or_planning_unverified'
    if not fixture and actual.get('status')=='failed':
        warnings=[str(w) for w in actual.get('warnings',[])]
        stages={stage for prefix,stage in [('RETRIEVER_FAILED','retrieval'),('SELECTOR_FAILED','selection'),('PLAN_FAILED','planning'),('SEARCH_PLAN_UNAVAILABLE','planning')] if any(w.startswith(prefix) for w in warnings)}
        rec['failure_stage']=next(iter(stages)) if len(stages)==1 else 'unverified'
    return rec
