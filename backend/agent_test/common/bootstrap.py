"""One-time import of the repository's existing golden sets, without moving them."""
from __future__ import annotations
import csv
from copy import deepcopy
from .schema import ROOT, BACKEND, REPO, read, write, digest


def _pair(agent, pairs, provenance):
    folder=ROOT/agent/'golden_set'; q=folder/'imported_questions.json'; a=folder/'imported_answers.json'
    if q.exists() or a.exists():
        if not (q.exists() and a.exists()): raise ValueError(f'{agent}: incomplete imported golden pair; inspect before repairing')
        return {'status':'preserved','count':len(read(q))}
    if not pairs: return {'status':'no_source_cases','count':0}
    qs,ans=zip(*pairs)
    write(q,list(qs));write(a,list(ans));write(folder/'imported_manifest.json',{'source':provenance,'source_hash':digest(pairs),'count':len(pairs),'note':'One-time import; subsequent runs never overwrite this pair.'})
    return {'status':'imported','count':len(pairs)}


def _native_supervisor(path):
    out=[]
    for src in read(path):
        turns=src['turns']
        # Existing E-01 uses three alternative strategies; exclude the entire multi-turn chain.
        if len(turns)!=1 or any(n>1 for t in turns for n in t.get('branch_count',[])):continue
        cid='SUP-NATIVE-'+src['id']; t=turns[0]; base={k:deepcopy(v) for k,v in src.items() if k!='turns'}
        q={'case_id':cid,'question':t['question'],'kind':'native','modes':['fixture','live'],'input':{'native_case':base}}
        exp={'native_turn':{k:deepcopy(v) for k,v in t.items() if k!='question'},'max_scenarios':1}
        a={'case_id':cid,'expected':exp,'gold_status':'approved','data_version':'legacy_supervisor_golden','forbidden':['multiple_scenarios']}
        out.append((q,a))
    return out


def _native_fund(path):
    out=[]
    for src in read(path):
        if src['id']=='F-02':continue  # identical starter case already shipped
        cid='FUND-NATIVE-'+src['id']; req=src['request']
        q={'case_id':cid,'question':req['user_query'],'kind':'native','modes':['fixture','live'],'input':{k:deepcopy(v) for k,v in src.items() if k!='expected'}}
        a={'case_id':cid,'expected':deepcopy(src['expected']),'gold_status':'approved','data_version':'legacy_fund_golden','evaluation_as_of':src['as_of']}
        out.append((q,a))
    return out


def _arr(row, field):return json.loads(row.get(field) or '[]')
import json


def _e2e(path):
    with path.open(encoding='utf-8-sig',newline='') as f:rows=list(csv.DictReader(f))
    out=[]
    for row in rows:
        cid='E2E-'+row['test_id']; exp={'reference_product_ids':_arr(row,'reference_product_ids_json'),'reference_rate_option_ids':_arr(row,'reference_rate_option_ids_json'),'reference_policy_ids':_arr(row,'reference_policy_ids_json'),'reference_benefit_ids':_arr(row,'reference_benefit_ids_json'),'expected_calculations':json.loads(row.get('expected_calculations_json') or '{}'),'expected_outcomes':_arr(row,'required_outcomes_json'),'critical_errors':_arr(row,'fatal_errors_json'),'acceptable_alternatives':row.get('acceptable_alternative_products',''),'expected_status':['completed','partial']}
        # Existing Q1-Q9 references are examples and not a frozen exhaustive ranking.
        a={'case_id':cid,'expected':exp,'gold_status':'review_required','evaluation_as_of':row.get('evaluation_as_of') or None,'data_version':row.get('disclosure_month') or None,'forbidden':exp['critical_errors'],'evaluation':{'reference_only':True}}
        q={'case_id':cid,'question':row['first_user_message'],'kind':'api','category':'multi_scenario' if row['test_id']=='Q9' else 'single_scenario','modes':['live'],'input':{'test_id':row['test_id'],'session_group':row['session_group'],'depends_on':row.get('depends_on',''),'followup_messages':_arr(row,'followup_user_messages_json'),'seed_code':row.get('profile_seed_code','')}}
        out.append((q,a))
    return out


def _search_reference(agent, e2e_pairs):
    domain='product' if agent=='financial_product_agent' else 'policy'; out=[]
    for q,a in e2e_pairs:
        if q['input']['test_id'] not in (('Q1','Q2') if domain=='product' else ('Q3','Q4','Q7','Q8','Q9')):continue
        ids=a['expected']['reference_'+domain+'_ids']
        if not ids:continue
        cid=agent.upper()+'-REF-'+q['input']['test_id']
        # Only the two explicit and independently understandable product questions get live seeds.
        # Policy scenarios with missing synthetic profiles must be authored/reviewed first.
        if domain=='product':
            if q['input']['test_id']=='Q1':question='월 50만원을 24개월 동안 납입할 수 있는 기본금리 높은 적금을 추천해 줘.'; spec={'mode':'recommendations','product_types':['savings'],'filters':[{'field':'term_months','op':'eq','value':24},{'field':'monthly_limit_krw','op':'gte','value':500000}],'sort':[{'field':'base_rate','direction':'desc'}]}
            else:question='700만원을 12개월 동안 예치할 기본금리 높은 정기예금을 추천해 줘.';spec={'mode':'recommendations','product_types':['deposit'],'filters':[{'field':'term_months','op':'eq','value':12},{'field':'principal_limit_krw','op':'gte','value':7000000}],'sort':[{'field':'base_rate','direction':'desc'}]}
            inp={'profile_view':{},'search_spec':spec,'candidate_limit':3,'delegate':True}
        else:continue
        out.append(({'case_id':cid,'question':question,'kind':'live_reference','modes':['live'],'input':inp},{'case_id':cid,'expected':{'relevant_ids':ids,'reference_rate_option_ids':a['expected']['reference_rate_option_ids'],'optimal_ids':[],'expected_status':'completed'},'gold_status':'review_required','data_version':a['data_version'],'evaluation_as_of':a['evaluation_as_of'],'evaluation':{'relevance_set_complete':False,'top_k':3}}))
    return out


def initialize():
    s=BACKEND/'agent/supervisor/testing/eval_cases.json'; f=BACKEND/'agent/node_agents/fund_agent/testing/eval_cases.json'
    e=REPO/'data/evaluation/e2e_golden_cases.csv'
    if not e.exists():e=BACKEND/'data/evaluation/e2e_golden_cases.csv'
    results={}
    for agent,path,fn in [('supervisor',s,_native_supervisor),('fund_agent',f,_native_fund),('e2e',e,_e2e)]:
        try:results[agent]=_pair(agent,fn(path),str(path.relative_to(REPO))) if path.exists() else {'status':'source_missing','count':0}
        except (ValueError,KeyError,TypeError,OSError) as exc:results[agent]={'status':'import_error','error_type':type(exc).__name__}
    if e.exists():
        try:results['financial_product_agent']=_pair('financial_product_agent',_search_reference('financial_product_agent',_e2e(e)),str(e.relative_to(REPO)))
        except (ValueError,KeyError,TypeError,OSError) as exc:results['financial_product_agent']={'status':'import_error','error_type':type(exc).__name__}
    return results
