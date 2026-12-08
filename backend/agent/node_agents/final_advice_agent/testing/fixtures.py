"""개발 전용 가상 MainState. 실제 고객 데이터/검수 결과가 아니다."""
from __future__ import annotations
from copy import deepcopy

DATE='2026-11-30'


def review(run):
    return {'target_run_id':run,'evidence':{'status':'passed','issues':[]},'reflection':{'status':'passed','issues':[]}}


# Real search tasks always carry a normalized search_spec (Supervisor contract).
SEARCH_SPECS={'product':{'mode':'recommendations','product_types':['savings']},
              'policy':{'mode':'recommendations','semantic_query':'청년 지원 정책'}}


def task(tid,agent,sid=None,depends=(),spec=None):
    t={'task_id':tid,'agent':agent,'objective':'개발 테스트','run_id':'run_'+tid,'status':'completed','scenario_id':sid,'depends_on':list(depends)}
    if agent in SEARCH_SPECS: t['search_spec']=deepcopy(spec or SEARCH_SPECS[agent])
    return t


def envelope(t,data,refs,*,warnings=()):
    return {'task_id':t['task_id'],'run_id':t['run_id'],'scenario_id':t['scenario_id'],'plan_revision':1,'status':'completed',
            'summary':'개발용 결과','data':data,'evidence_refs':list(refs),'warnings':list(warnings),'needed_fields':[]}


def state(question,tasks,outputs,*,mode=None,scenarios=None):
    return {'messages':[{'role':'user','content':question}], 'turn_id':'dev_turn','phase':'composing',
            'intent':{'purpose':question,'operation':'compare' if mode else 'new','analysis_mode':mode,'supplied_values':{},'profile_update_status':'not_needed'},
            'execution_plan':{'revision':1,'tasks':tasks}, 'scenario_state':scenarios,
            'agent_results':{o['task_id']:o for o in outputs},'review_results':{t['task_id']:review(t['run_id']) for t in tasks},'pending_input':[]}


def fund(t, *, amount=13_000_000, horizon=12, start=8_000_000, basis='net', date=DATE, feasible=True, candidate=None):
    alias='projection'; ev=f'calc:{t["task_id"]}:{t["run_id"]}:{alias}'
    identity={'task_id':t['task_id'],'run_id':t['run_id'],'scenario_id':t['scenario_id'],'plan_revision':1}
    source_data={'horizon_months':horizon,'projected_net_worth_krw':amount,'projected_total_assets_krw':amount,'feasible':feasible,'amount_basis':basis,
                 'schedule':[{'month':i,'net_worth_krw':amount if i==horizon else start} for i in range(1,horizon+1)]}
    inputs={'horizon_months':horizon,'total_assets_krw':start,'available_assets_krw':start,'total_debt_krw':0,'amount_basis':basis}
    metrics=[]
    for name in ('projected_net_worth_krw','projected_total_assets_krw'):
        m={**identity,'name':name,'value':amount,'unit':'KRW','value_kind':'assumed','amount_basis':basis,'as_of':date,'feasible':feasible,
           'calculation_alias':alias,'metric_id':f'{t["task_id"]}:{t["run_id"]}:{alias}:{name}','evidence_ref':ev}
        if candidate: m.update(candidate_ref=candidate,candidate_refs=[candidate])
        metrics.append(m)
    series={**identity,'series_id':f'{t["task_id"]}:{t["run_id"]}:{alias}:asset_projection','calculation_id':f'{t["task_id"]}:{t["run_id"]}:{alias}',
            'kind':'asset_projection','source':{'calculation_alias':alias,'field':'schedule'},'evidence_ref':ev,'as_of':date,'value_kind':'assumed','amount_basis':basis,'feasible':feasible,'point_count':horizon}
    if candidate: series['candidate_refs']=[candidate]
    return envelope(t,{'result_schema_version':'fund.v3','as_of':date,'metrics':metrics,
        'calculations':[{'alias':alias,'tool':'project_future_assets','status':'completed','data':source_data,'evidence_ref':ev,'provenance':[]}],
        'calculation_evidence':{ev:{'tool':'project_future_assets','inputs':inputs,'result_alias':alias,'provenance':[]}},
        'series':[series],'asset_snapshots':[],'goal_results':[]},[ev])


def product(t, *, count=2):
    candidates=[]; refs=[]
    for i in range(1,count+1):
        cid=f'product:fixture{i}'; ev=f'fixture:rate:{i}'; refs.append(ev)
        opt={'rate_option_id':f'option_{i}','base_rate':{'value':3.0+i/2,'unit':'%/year','evidence_ref':ev,'as_of':DATE},'base_rate_basis':'advertised_base_rate',
             'term_months':{'value':12,'unit':'month','evidence_ref':ev,'as_of':DATE},'rate_type_code':'fixed','saving_type_code':'simple'}
        candidates.append({'candidate_id':cid,'name':f'가상 적금 {i}','product_type':'savings','eligibility':{'status':'needs_check','unverified_conditions':['우대조건 확인']},
                            'availability':'active','as_of':DATE,'selected_rate_option_id':opt['rate_option_id'],'summary_reason':'가상 적금 비교용',
                            'key_attributes':{'rate_options':[opt]},'evidence_refs':[ev],'official_url':'https://example.invalid/fixture'})
    return envelope(t,{'mode':'recommendations','search_meta':{'outcome':'found' if count else 'no_match'},'candidates':candidates,'facts':[]},refs)


def policy(t):
    ev='fixture:policy:benefit'; c={'candidate_id':'policy:fixture','name':'가상 지원 정책','policy_category':'youth_policy','eligibility':{'status':'needs_check','unverified_conditions':['소득 조건 확인']},
      'availability':'unknown','as_of':DATE,'evidence_refs':[ev],'summary_reason':'가상 지원 정책','key_attributes':{'benefits':[{'benefit_id':'support','description':'조건부 월 지원','support_amount_krw':{'value':100000,'unit':'KRW/month','evidence_ref':ev,'as_of':DATE}}]}}
    return envelope(t,{'mode':'recommendations','search_meta':{'outcome':'partial'},'candidates':[c],'facts':[]},[ev])


def case(name):
    if name=='general': return {'messages':[{'role':'user','content':'적금이 무엇인지 쉽게 설명해 줘.'}]}
    if name=='scenario':
        a,b=task('keep','fund','keep'),task('switch','fund','switch')
        scenarios={'baseline_ref':'dev_baseline','scenarios':[{'id':'keep','label':'기존 유지','assumptions':{'horizon_months':12}}, {'id':'switch','label':'신규 전환','assumptions':{'horizon_months':12}}]}
        return state('기존 적금 유지와 갈아타기 중 무엇이 나을까?', [a,b],[fund(a),fund(b,amount=13_500_000)],mode='strategy_compare',scenarios=scenarios)
    if name=='candidate':
        t=task('product','product'); return state('두 적금의 금리와 조건을 비교해줘.',[t],[product(t)],mode='candidate_compare')
    if name=='fund':
        t=task('fund','fund'); return state('앞으로의 자산 변화가 궁금해.',[t],[fund(t)])
    if name=='mixed':
        p,y=task('product','product'),task('policy','policy'); f=task('fund','fund',depends=('product','policy'))
        return state('정책과 적금 활용 계획을 종합해줘.',[p,y,f],[product(p),policy(y),fund(f,candidate='product/run_product/product:fixture1')])
    if name=='no_match':
        t=task('product','product'); return state('조건에 맞는 적금 알려줘.',[t],[product(t,count=0)])
    raise KeyError(name)


CASES=('general','candidate','scenario','fund','mixed','no_match')


class ReplayModel:
    """테스트 모델. 정해진 초안만 반환. 실제 답변 평가/LLM 호출 대체가 아니다."""
    def __init__(self, draft=None):
        self.draft=draft; self.calls=0; self.context=None
    def invoke(self,context,config=None):
        self.calls+=1; self.context=deepcopy(context)
        if self.draft is not None: return deepcopy(self.draft)
        refs=[r['ref'] for r in context['references'] if r['kind'] in ('M','C','D','F')][:12]
        body='확인된 범위에서 안내합니다.' + (' '+ ' / '.join(f'[[{r}]]' for r in refs) if refs else '')
        return {'summary':'확인된 정보에 근거한 개발용 답변입니다.','sections':[{'title':'검토 결과','body':body,'refs':refs}], 'warnings':[]}
