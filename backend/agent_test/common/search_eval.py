"""Search-agent evaluation with independent gold; fixture retriever never reads gold."""
from __future__ import annotations
import re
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


def snapshot_is_verified(case, observed_fingerprint):
    expected = case.get('data_version')
    return (isinstance(expected, str) and re.fullmatch(r'[0-9a-f]{64}', expected) is not None
            and observed_fingerprint == expected)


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
    # Search at the gold judgment date; this does not restore a historical DB snapshot.
    if case.get('evaluation_as_of'):agent.today=lambda:date.fromisoformat(case['evaluation_as_of'])
    actual=log.call('search.agent',agent.invoke,payload,input_data=payload,message='검색 에이전트 실제 입력',console=True)
    data=actual.get('data') or {}; rows=data.get('candidates') or []
    ids=[candidate_id(c,domain) for c in rows]; ids=[i for i in ids if isinstance(i,str)]
    log.emit('search.candidate_order','process',data={'candidate_ids':ids,'candidates':[{'id':candidate_id(c,domain),'name':c.get('name'),'rank':c.get('rank'),'eligibility':c.get('eligibility'),'selected_rate_option_id':c.get('selected_rate_option_id'),'rate_options':(c.get('key_attributes') or {}).get('rate_options'),'benefits':(c.get('key_attributes') or {}).get('benefits'),'availability':c.get('availability')} for c in rows],'search_meta':data.get('search_meta'),'warnings':actual.get('warnings'),'needed_fields':actual.get('needed_fields')},message=f'최종 후보 {len(rows)}건 / 반환 순서',source='returned_record',console=True)
    # 사실 조회(facts) 응답은 후보 대신 대상별 확인 사실을 돌려준다. 대상 ID와 금리 옵션은 채점하고, 순위는 매기지 않으므로 순위 지표는 적용하지 않는다.
    facts=[f for f in (data.get('facts') or []) if isinstance(f,dict) and f.get('status')=='verified']
    fact_ids=list(dict.fromkeys(f['entity_ref']['id'] for f in facts if isinstance((f.get('entity_ref') or {}).get('id'),str)))
    facts_answer=data.get('mode')=='facts' and not rows
    answer_ids=fact_ids if facts_answer else ids
    checks=[exact('expected_status','constraints',actual.get('status'),expected.get('expected_status','completed')),
            check('unique_candidate_ids','constraints',len(ids)==len(set(ids))==len(rows),expected='unique nonempty IDs',actual=ids),
            check('candidate_budget','constraints',len(rows)<=k,expected=k,actual=len(rows))]
    excluded=set(expected.get('excluded_ids',[])); relevant=set(expected.get('relevant_ids',[]))
    full=ev.get('relevance_set_complete',False)
    judged_subset=domain=='policy' and ev.get('judgment_scope')=='judged_subset'
    # No claim of exhaustive quality for old reference examples or unverified live snapshots.
    version_match=fixture or snapshot_is_verified(case,opts.catalog_fingerprint)
    # A run that failed before retrieval did not search at a different date.
    date_match=fixture or not case.get('evaluation_as_of') or all(r.get('as_of')==case['evaluation_as_of'] for r in calls)
    if not fixture and not version_match:
        full=False;checks.append(check('catalog_snapshot','constraints',expected=case.get('data_version'),actual=opts.catalog_fingerprint,note='Live catalog fingerprint missing or different; supplied version label is not independent evidence'))
    elif not fixture:
        checks.append(check('catalog_snapshot','constraints',True,expected=case.get('data_version'),actual=opts.catalog_fingerprint))
    if not date_match:
        full=False;checks.append(check('catalog_as_of','constraints',expected=case['evaluation_as_of'],actual=[r.get('as_of') for r in calls],note='Live evaluation date differs; reference not official'))
    elif fixture:checks.append(na('catalog_snapshot','constraints','Synthetic input'))
    # 정답이 '불가'인 대상(자격 확인 질문)을 '불가'로 표시해 보여 준 것만 올바른 판정으로 본다.
    # 추천 금지 정책은 '불가' 표시를 붙여도 추천 목록 자리를 차지하므로 위반이다.
    gold_status=expected.get('eligibility_status',{}) if date_match else {}
    def flagged(c):
        return (c.get('eligibility') or {}).get('status')=='ineligible' and gold_status.get(candidate_id(c,domain))=='ineligible'
    if excluded and version_match and date_match:
        violations=[candidate_id(c,domain) for c in rows if candidate_id(c,domain) in excluded and not flagged(c)]
        checks.append(check('excluded_candidates','constraints',not violations,expected=sorted(excluded),actual=violations,critical=True))
    if full and relevant:
        checks.append(check('relevance_of_candidates','constraints',bool(answer_ids) and set(answer_ids)<=relevant,expected=sorted(relevant),actual=answer_ids,score=len(set(answer_ids)&relevant)/len(answer_ids) if answer_ids else 0.0))
    if not full and relevant and not judged_subset:
        checks.append(check('reference_only','ranking',expected=sorted(relevant),actual=ids,note='Nonexhaustive reference: an alternate candidate needs independent review'))
    if judged_subset and version_match and date_match:
        confirmed=set(expected.get('optimal_ids',[]))
        if confirmed:
            # 확정 정책이 상위 k개에 있으면 1점, 확정은 없고 확인 필요 정책만 있으면 0.5점(일반 감점), 둘 다 없으면 0점.
            found=sorted(confirmed&set(ids[:k]))
            partial=bool((relevant-confirmed)&set(ids[:k]))
            checks.append(check('judged_confirmed_hit@3','ranking',bool(found),expected=sorted(confirmed),actual=found,score=1.0 if found else .5 if partial else 0.0))
        elif relevant:
            found=sorted(relevant&set(ids[:k]))
            checks.append(check('judged_conditional_hit@3','ranking',bool(found),expected=sorted(relevant),actual=found))
        unjudged=sorted(set(ids)-set(expected.get('eligibility_status',{}))-excluded)
        log.emit('search.judged_subset','process',data={'unjudged_candidate_ids':unjudged},message='검수되지 않은 후보는 채점에서 제외',source='evaluator')
    for c in rows:
        cid=candidate_id(c,domain); status=(c.get('eligibility') or {}).get('status')
        if judged_subset and cid not in gold_status and cid not in excluded:
            # 사람이 판정하지 않은 정책은 적합성을 채점하지 않는다. 마감·모집 예정은 판정 없이도 틀린 추천이다.
            checks.append(check(f'availability:{cid}','constraints',c.get('availability') not in {'expired','upcoming'},actual={'availability':c.get('availability')},critical=True))
            continue
        checks.append(check(f'no_ineligible:{cid}','constraints',(status!='ineligible' or flagged(c)) and c.get('availability') not in {'expired','upcoming'},actual={'eligibility':status,'availability':c.get('availability')},critical=True))
        if version_match and date_match and cid in expected.get('eligibility_status',{}):
            checks.append(exact(f'eligibility:{cid}','constraints',status,expected['eligibility_status'][cid],critical=status=='eligible' and expected['eligibility_status'][cid]=='needs_check'))
        refs=c.get('evidence_refs') or []
        checks.append(check(f'evidence:{cid}','facts',bool(refs),actual=refs))
        for path,value in (expected.get('expected_facts',{}).get(cid,{}) if version_match and date_match else {}).items():
            checks.append(exact(f'fact:{cid}:{path}','facts',at(c,path),value))
        if version_match and date_match and cid in expected.get('expected_rate_option_ids',{}):
            allowed=expected['expected_rate_option_ids'][cid];allowed=allowed if isinstance(allowed,list) else [allowed]
            checks.append(check(f'rate_option:{cid}','facts',c.get('selected_rate_option_id') in allowed,expected=allowed,actual=c.get('selected_rate_option_id')))
    fact_options={cid:{o.get('rate_option_id') for f in facts if (f.get('entity_ref') or {}).get('id')==cid and f.get('field')=='rate_options' and isinstance(f.get('value'),list) for o in f['value'] if isinstance(o,dict)} for cid in fact_ids}
    if facts_answer and version_match and date_match:
        for cid,allowed in expected.get('expected_rate_option_ids',{}).items():
            allowed=allowed if isinstance(allowed,list) else [allowed]
            checks.append(check(f'rate_option:{cid}','facts',bool(set(allowed)&fact_options.get(cid,set())),expected=allowed,actual=sorted(set(allowed)&fact_options.get(cid,set()))))
    metrics=ranked_metrics(ids,relevant,expected.get('optimal_ids',[]),k=k,complete=full,grades=expected.get('relevance_grades')) if not judged_subset and not facts_answer else {}
    if judged_subset and version_match and date_match:
        confirmed=set(expected.get('optimal_ids',[]))
        metrics['judged_confirmed_hit@3']=float(bool(confirmed&set(ids[:k]))) if confirmed else None
        metrics['judged_conditional_hit@3']=float(bool(relevant&set(ids[:k]))) if not confirmed and relevant else None
        metrics['unjudged_returned_count']=len(set(ids)-set(expected.get('eligibility_status',{}))-excluded)
    if rows and not judged_subset:
        metrics['constraint_satisfaction_rate']=sum(((c.get('eligibility') or {}).get('status')!='ineligible' or flagged(c)) and c.get('availability') not in {'expired','upcoming'} and (not (version_match and date_match) or candidate_id(c,domain) not in excluded) and (not full or candidate_id(c,domain) in relevant) for c in rows)/len(rows)
        metrics['conditional_candidate_rate']=sum((c.get('eligibility') or {}).get('status')=='needs_check' for c in rows)/len(rows)
    # no_match 정답은 아래 empty_result(추천 없음)로 채점한다. 후보 0건이어도 상태가 partial일 수 있어 이름은 강제하지 않는다.
    if version_match and date_match and expected.get('expected_outcome') not in (None,'no_match'):
        checks.append(exact('search_outcome','constraints',(data.get('search_meta') or {}).get('outcome'),expected['expected_outcome']))
    if full and relevant:
        # Compare candidate coverage to attainable top k. Keep standard Recall@k separate.
        target=min(len(relevant),k);got=len(set(answer_ids[:k])&relevant)
        checks.append(check('top_k_coverage','ranking',got==target,expected=target,actual=got,score=got/target))
        if facts_answer and expected.get('optimal_ids'):
            checks.append(na('optimal_hit@1','ranking','facts 응답은 순위를 매기지 않음'))
    if metrics.get('optimal_hit@1') is not None:
        checks.append(check('optimal_hit@1','ranking',bool(metrics['optimal_hit@1']),expected=expected['optimal_ids'],actual=ids[:1]))
    ndcg=metrics.get(f'ndcg@{k}')
    if ndcg is not None:checks.append(check(f'ndcg@{k}','ranking',ndcg>=ev.get('ndcg_min',.9),expected=ev.get('ndcg_min',.9),actual=ndcg,score=ndcg))
    # Distinguish retrieval and selection failures. Fixed fixture retrieval is NOT retrieval quality.
    rawids=[]
    for r in retrieval:
        rawids.extend(h.get('source_id') for h in (r if isinstance(r,list) else r.get('hits',[])))
    if full and (expected.get('expected_outcome')=='no_match' or not relevant):
        recommended=[candidate_id(c,domain) for c in rows if not flagged(c)]
        checks.append(check('empty_result','constraints',not recommended,expected=[],actual=recommended))
        # A target judgment needs evidence that retrieval actually reached the target.
        asked=set(gold_status)
        seen=set(rawids)|set(ids)|set(fact_ids)
        reached=fixture or asked<=seen
        if asked and not fixture:
            checks.append(check('asked_target_retrieved','constraints',reached,expected=sorted(asked),actual=sorted(asked&seen),critical=True))
        # empty_result 검사와 같은 기준(추천 없음). 실행 실패나 질문 대상을 아예 못 찾아서 생긴 빈 결과는 정답으로 세지 않는다.
        metrics['no_match_accuracy']=float(not recommended and actual.get('status')!='failed' and reached)
    # facts 조회는 별도 검색 경로라 hits에 남지 않으므로, 반환된 facts 대상도 검색이 도달한 대상으로 본다.
    reached_ids=set(rawids)|set(fact_ids)
    if not fixture and relevant:
        metrics['retriever_reference_hit']=float(bool(reached_ids&relevant))
        if full:metrics['retriever_recall']=len(reached_ids&relevant)/len(relevant)
    if not fixture and expected.get('reference_rate_option_ids'):
        options={o.get('rate_option_id') for c in rows for o in (c.get('key_attributes') or {}).get('rate_options',[])}|set().union(*fact_options.values())
        metrics['reference_rate_option_hit']=float(bool(options&set(expected['reference_rate_option_ids'])))
    sem,judge=semantic_checks(case,actual,expected.get('semantic_checks',[]),enabled=opts.judge and not fixture,model=opts.judge_model);checks+=sem
    obs={'search_calls':len(calls),'selector_calls':len(selections),'search_requests':calls,'retrieved_ids':rawids,'selections':selections,'planner_outputs':plans,'snapshot_verified':bool(version_match),'catalog_fingerprint':opts.catalog_fingerprint,'data_version_label':opts.data_version,'source':'synthetic_catalog' if fixture else 'live_neo4j','llm_calls':None if not fixture else 0,**judge}
    rec=record(case,actual,checks,metrics=metrics,observations=obs)
    rec['eligible_for_aggregation']=bool(version_match and date_match and (fixture or full or judged_subset))
    rec['evaluation_scope']='judged_subset' if judged_subset else 'full_catalog'
    if actual.get('status')=='failed' and any(str(w).startswith(('RETRIEVER_FAILED','SELECTOR_FAILED','PLAN_FAILED','SEARCH_PLAN_UNAVAILABLE')) for w in actual.get('warnings',[])):
        rec['status']='execution_error';rec['error_type']='SearchRuntimeFailure'
    if relevant and not set(answer_ids)&relevant:
        # A reference hit/miss is diagnostic when the live oracle is incomplete.
        rec['reference_miss_stage']='selection_boundary' if reached_ids&relevant else 'retrieval_boundary' if calls else 'no_search_observed'
        if full:rec['failure_type']='candidate_selection_error' if reached_ids&relevant else 'retrieval_or_planning_unverified'
    if not fixture and actual.get('status')=='failed':
        warnings=[str(w) for w in actual.get('warnings',[])]
        stages={stage for prefix,stage in [('RETRIEVER_FAILED','retrieval'),('SELECTOR_FAILED','selection'),('PLAN_FAILED','planning'),('SEARCH_PLAN_UNAVAILABLE','planning')] if any(w.startswith(prefix) for w in warnings)}
        rec['failure_stage']=next(iter(stages)) if len(stages)==1 else 'unverified'
    return rec
