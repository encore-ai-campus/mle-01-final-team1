"""Actual Supervisor with read-only synthetic services, one scenario at most."""
from copy import deepcopy
import json
from ..common.metrics import check, exact, set_metrics, matches_any, na
from ..common.report import record
from ..common.judge import semantic_checks
from ..common.options import NeedsLive

class OfflineDecider:
    model='offline_no_model'
    def __init__(self):self.calls=0;self.usage=[];self.input_sizes=[]
    def __call__(self,context):
        self.calls+=1
        raise NeedsLive('This plan needs a real LLM; no synthetic answer substituted')


def run(case,opts):
    from agent.supervisor.testing.evaluator import profile_fixture, FixtureServices, initial_source, new_turn, evaluate
    from agent.supervisor.runtime import as_jsonable
    from agent.supervisor.supervisor_main import Supervisor
    from agent.supervisor.llm.openai_api import OpenAIDecider
    from agent.supervisor.tools.ports import SupervisorPorts
    inp=deepcopy(case['input']);exp=case['expected']
    if case['kind']=='native':
        native=deepcopy(inp['native_case']);turn={'question':case['question'],**deepcopy(exp['native_turn'])}
        native['turns']=[turn];profile=profile_fixture(native)
    else:
        profile=deepcopy(inp.get('profile',{'basic_profile':{},'financial_profile':{}}))
        turn={'question':case['question'],'routes':exp.get('routes',['plan_validator']),'required_agents':exp.get('required_agents',[]),'allowed_agents':exp.get('allowed_agents',[]),'branch_count':[0,1],'requirements':exp.get('requirements',[]),'review':exp.get('review','단일 시나리오에서 질문 목적에 맞는 계획을 수립한다.'),'no_save':True}
    class Services(FixtureServices):
        def memory(self,request):
            self.memory_queries.append(deepcopy(request))
            # A fixture is a simulated authenticated retrieval service, NOT Profile memory accuracy.
            # It returns a supplied corpus only for matching query patterns, never expected output.
            query=request.get('query','')
            found=[]
            for item in inp.get('memory_fixtures',[]):
                if matches_any(query,item['query_patterns']):
                    m=item['memory'];allowed=request.get('memory_types')
                    if not allowed or m['memory_type'] in allowed:found.append(deepcopy(m))
            found=found[:request.get('limit',10)]
            return {'retrieval_status':'found' if found else 'no_match','retrieved':found}
    services=Services(profile,with_profile_prepare=True)
    # Use the current public Profile prepare port, including supported required fields.
    ports=SupervisorPorts.with_profile_mvp(get_profile_fields=services.read,retrieve_memory=services.memory,load_memory_context=services.memory,load_advice_snapshot=services.advice)
    base=initial_source(profile)
    if 'state' in inp:base.update(deepcopy(inp['state']))
    source=new_turn(base,case['question'],True)
    original=as_jsonable(source);trace=[];contexts=[];model=OpenAIDecider.from_env() if opts.mode=='live' else OfflineDecider()
    def decide(context):
        guide=context.get('template_guidance') or {}
        contexts.append({'minimum_intake_fields':guide.get('minimum_intake_fields'),'optional_profile_read_fields':guide.get('optional_profile_read_fields')})
        return model(context)
    # No context classifier/network in fixture; do not replace planner output.
    kw={'adaptive':True,'max_reason_calls':opts.max_reason_calls,'trace_sink':lambda e:trace.append(as_jsonable(e))}
    if opts.mode=='fixture':kw['context_model']=lambda **kwargs:None
    else:
        from agent.supervisor.node_planning.info_catalog import live_info_classifier
        kw['info_classifier']=live_info_classifier()
    supervisor=Supervisor(decide,ports,**kw)
    try: outcome=supervisor.run(source,use_graph=True)
    except Exception:
        if opts.mode=='fixture' and model.calls:raise NeedsLive('Template path delegated to LLM; use live mode') from None
        raise
    if opts.mode=='fixture' and model.calls:raise NeedsLive('LLM required; fixture score unavailable')
    result=evaluate(turn,source,original,outcome,profile,services.snapshot)
    actual={'next_node':outcome.next_node,'state_patch':as_jsonable(outcome.update),'trace':trace,'profile_reads':services.reads,'memory_requests':services.memory_queries}
    patch=actual['state_patch'];plan=patch.get('execution_plan') or {};tasks=plan.get('tasks',[]);agents=result['agents'];checks=[];metrics={}
    for c in result['checks']:
        name=c['name'];detail=c.get('detail');group='profile' if name in {'profile_read_only','approval_boundary','hypothetical_no_save','clarification_contract','no_new_work_while_waiting'} else 'plan'
        checks.append(check(name,group,c['passed'],actual=detail,critical=name in {'required_agents','dag_and_intent_contract','approval_boundary','profile_read_only'}))
    if outcome.next_node=='plan_validator':
        sm=set_metrics(agents,turn.get('required_agents',[]),turn.get('allowed_agents',[]));metrics.update(agent_selection_f1=sm['f1'],agent_selection_precision=sm['precision'],agent_selection_recall=sm['recall']);checks.append(check('agent_selection_f1','plan',not sm['missing'] and not sm['unexpected'],expected=turn.get('required_agents',[]),actual=agents,score=sm['f1']))
    checks.append(check('single_scenario','plan',result['scenario_count']<=exp.get('max_scenarios',1),expected=exp.get('max_scenarios',1),actual=result['scenario_count'],critical=True))
    metrics['plan_accuracy']=float(result['structural_pass'] and result['scenario_count']<=1)
    # Real target-agent objective/structured task only (not user question copied into judge input).
    for agent,patterns in exp.get('instruction_patterns',{}).items():
        text=json.dumps([t for t in tasks if t.get('agent')==agent],ensure_ascii=False)
        for i,alternatives in enumerate(patterns):checks.append(check(f'instruction:{agent}:{i}','instruction',matches_any(text,alternatives),expected=alternatives,actual=text))
    sem=list(exp.get('semantic_checks',[]));ev_rows=result.get('requirement_evidence',{}).get('items',[])
    for row in ev_rows:
        if row['status']!='not_applicable':sem.append({'id':'req_'+row['id'],'group':'instruction','description':row['description']})
    metrics['requirement_pattern_match_pct']=result.get('requirement_evidence',{}).get('match_pct')
    # Template intake fields are not Profile request fields. Only score the actual
    # explicit classifications when observed; otherwise use separate semantic review.
    requests=[e.get('output',{}).get('observation',{}).get('request',{}) for e in trace]
    actual['profile_requests']=requests
    actual['template_guidance_observed']=contexts
    for key,source_key in [('required_profile_fields','required_fields'),('optional_profile_fields','optional_fields')]:
        if key not in exp:continue
        seen=[r[source_key] for r in requests if isinstance(r.get(source_key),list)]
        if seen:
            fields=sorted(set(x for v in seen for x in v));sm=set_metrics(fields,exp[key],exp.get(key+'_allowed',[]));metrics[key+'_f1']=sm['f1'];checks.append(check(key,'profile',not sm['missing'] and not sm['unexpected'],expected=exp[key],actual=fields,score=sm['f1']))
        else:
            sem.append({'id':key,'group':'profile','description':f'실제 요청/추가 질문 및 작업 계획을 확인하여 {key} 기대값 {exp[key]}를 올바르게 구분했는지 판단한다. 단순 조회 범위나 템플릿 지침은 필수/부가 구분의 증거가 아니다. 명시적 관찰 근거가 없다면 만점을 부여하지 않는다.'})
    if 'memory_request_required' in exp:
        required=exp['memory_request_required'];got=bool(services.memory_queries)
        checks.append(exact('memory_request_presence','memory',got,required));metrics['memory_request_accuracy']=float(got==required)
        if required and exp.get('memory_query_patterns'):
            found=any(matches_any(str(r.get('query','')),exp['memory_query_patterns']) for r in services.memory_queries)
            checks.append(check('memory_request_relevance','memory',found,expected=exp['memory_query_patterns'],actual=services.memory_queries));metrics['memory_request_relevance']=float(found)
        if exp.get('expected_memory_usage'):
            sem.append({'id':'memory_utilization','group':'memory','description':'; '.join(exp['expected_memory_usage'])})
    sem_checks,judge=semantic_checks(case,actual,sem,enabled=opts.judge and opts.mode=='live',model=opts.judge_model);checks+=sem_checks
    total_tokens=[u.get('total_tokens') for u in model.usage if type(u.get('total_tokens')) is int]
    obs={'llm_calls':model.calls,'total_tokens':sum(total_tokens) if total_tokens else (0 if opts.mode=='fixture' else None),'model':model.model,'model_calls_scope':'planner_only','profile_reads':services.reads,'memory_requests':services.memory_queries,'template':supervisor.last_template_id,**judge}
    for c in sem_checks:
        if c['name']=='memory_utilization' and c['score'] is not None:metrics['memory_utilization_accuracy']=c['score']
    return record(case,actual,checks,metrics=metrics,observations=obs)
