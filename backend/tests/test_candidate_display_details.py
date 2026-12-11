"""Optional candidate catalogue display: pure contracts and real-path offline tests."""
from copy import deepcopy
from types import SimpleNamespace
import json

from agent.node_agents.search.display_details import (
    KEY, HIT_KEY, MAX_OPTIONS, capture_product_display, capture_policy_display,
    public_display_details, optional_display, without_display_details, candidate_details_for_card,
)


def fixture():
    p='p1'; d='d1'; selected='r24'
    options=[{'rate_option_id':'r12','term_months':12,'base_rate':3.2,'max_rate':4.1,'saving_type':'자유적립식'},
             {'rate_option_id':selected,'term_months':24,'base_rate':4.2,'max_rate':4.5,'saving_type':'정액적립식'}]
    row={'id':p,'kind':'savings','disclosure':{'disclosure_id':d,'disclosure_month':'202612'},'options':options}
    detail={'product':{'product_id':p,'product_name':'테스트 적금','special_condition':None,
                       'additional_note':'별도 제한 없음','maturity_interest_note':'만기 지급',
                       'join_method':['모바일','인터넷'],'private_api_key':'NOPE'}}
    candidate={'candidate_id':'product:'+p,'product_id':p,'product_type':'savings',
               'selected_rate_option_id':selected,'disclosure_id':d,
               'key_attributes':{'rate_options':[{'rate_option_id':selected,'disclosure_id':d,
                                                  'term_months':{'value':24},'base_rate':{'value':4.2},'max_rate':{'value':4.5}}]},
               'evidence_refs':['core-ref'],'eligibility':{'status':'eligible'}}
    return row, detail, candidate


def test_public_product_all_options_and_missing_are_display_only():
    row, detail, c=fixture(); before=deepcopy(c)
    raw=capture_product_display(row,detail,c['selected_rate_option_id']); out=public_display_details(raw,c)
    assert out['usage']=='display_only' and c==before and len(c['key_attributes']['rate_options'])==1
    assert [o['rate_option_id'] for o in out['all_rate_options']]==['r12','r24']
    assert [o['selected_for_calculation'] for o in out['all_rate_options']]==[False,True]
    fields={f['field']:f for f in out['fields']}
    assert fields['special_condition']['status']=='not_listed' and fields['special_condition']['value'] is None
    assert 'source_ref' not in fields['special_condition']
    assert fields['maturity_interest_note']['source_ref']=='neo4j:FinancialProduct:p1#maturity_interest_note'
    assert 'private_api_key' not in json.dumps(out)
    assert public_display_details(out,c)==out


def test_identity_and_selected_rate_mismatch_omit_only_optional_details():
    row,detail,c=fixture(); raw=capture_product_display(row,detail,'r24'); before=deepcopy(c)
    for key,val in [('source_id','p2'),('disclosure_id','d2'),('selected_rate_option_id','r12')]:
        broken={**raw,key:val}
        assert public_display_details(broken,c) is None
    for o in raw['all_rate_options']:
        if o['rate_option_id']=='r24':
            next(f for f in o['fields'] if f['field']=='base_rate')['value']=99
    assert public_display_details(raw,c) is None and c==before
    assert optional_display(lambda:1/0) is None


def test_invalid_source_and_unrelated_option_are_filtered():
    row,detail,c=fixture(); row['options'].append({'rate_option_id':'other','product_id':'p2','base_rate':99})
    raw=capture_product_display(row,detail,'r24')
    field=next(f for f in raw['fields'] if f['field']=='maturity_interest_note');field['source_ref']='neo4j:FinancialProduct:other#maturity_interest_note'
    out=public_display_details(raw,c)
    assert 'maturity_interest_note' not in {f['field'] for f in out['fields']}
    assert {o['rate_option_id'] for o in out['all_rate_options']}=={'r12','r24'}


def test_display_caps_keep_selected_option_and_clipping_status():
    row,detail,c=fixture(); row['options'].extend({'rate_option_id':f'option{i}', 'term_months':1,'base_rate':1.0} for i in range(MAX_OPTIONS+8))
    detail['product']['additional_note']='가'*5000
    out=public_display_details(capture_product_display(row,detail,'r24'),c)
    assert len(out['all_rate_options'])<=MAX_OPTIONS and out['options_omitted']>0
    assert any(o['selected_for_calculation'] for o in out['all_rate_options'])
    note=next(f for f in out['fields'] if f['field']=='additional_note')
    assert note['status']=='truncated' and len(note['value'])==4000
    assert public_display_details(out,c)==out


def test_policy_only_public_schema_and_known_benefits_no_eligibility_change():
    c={'candidate_id':'policy:p','policy_id':'p','policy_category':'youth_policy','eligibility':{'status':'eligible'},
       'key_attributes':{'benefits':[{'benefit_id':'b1','description':'지원 원문'}]}}
    raw={'id':'p','application_url':'javascript:alert(1)','income_condition_note':'미기재',
         'display_properties':{'submission_document':'신분증','screening_method':'서류 심사','semantic_embedding':[1,2]},
         'benefits':[{'benefit':{'benefit_id':'b1','description':'지원 원문','condition':'상세 조건','amount_krw':12}},
                     {'benefit':{'benefit_id':'b2','description':'다른 혜택'}}]}
    before=deepcopy(c); out=public_display_details(capture_policy_display(raw),c)
    assert c==before and 'semantic_embedding' not in json.dumps(out)
    fields={f['field']:f for f in out['fields']}
    assert fields['application_url']['value'] is None and fields['application_url']['status']=='unknown'
    assert fields['income_condition_note']['status']=='not_listed' and fields['submission_document']['value']=='신분증'
    assert [b['benefit_id'] for b in out['benefits']]==['b1']
    assert 'unit' not in next(f for f in out['benefits'][0]['fields'] if f['field']=='amount_krw')
    assert public_display_details(out,c)==out


def test_run_candidate_and_scenario_binding_and_dispatch_projection():
    row,detail,c=fixture();snapshot=public_display_details(capture_product_display(row,detail,'r24'),c)
    out={'status':'completed','task_id':'s','run_id':'r','scenario_id':'sc','data':{'candidates':[c],KEY:{c['candidate_id']:snapshot},'facts':[]},'evidence_refs':['core-ref']}
    before=deepcopy(out);ref={'source_task_id':'s','source_run_id':'r','candidate_id':c['candidate_id']}
    assert candidate_details_for_card(out,ref,c,'sc')==snapshot
    assert candidate_details_for_card(out,{**ref,'source_run_id':'old'},c,'sc') is None
    assert candidate_details_for_card(out,ref,c,'other') is None
    assert candidate_details_for_card(out,ref,{**c,'candidate_id':'wrong'},'sc') is None
    projected=without_display_details({'s':out}); assert KEY not in projected['s']['data']
    assert projected['s']['data']['candidates']==[c] and projected['s']['evidence_refs']==['core-ref']
    assert out==before


def test_integration_product_search_candidate_only_same_core_and_db_llm_counts(monkeypatch):
    # Reuse the repository's existing fake Neo4j and real SearchAgent path.
    from test_search_agent_stability import FakeNeo4j, product, payload, fixed_agent, review_all, build_financial_product_agent
    from agent.node_agents.search import neo4j_searcher as n
    from agent.nodes.review_common import search_issues
    a=product('A',rate=4.0); a['options'].append({'rate_option_id':'A:24','term_months':24,'base_rate':4.5,'base_rate_basis':'advertised_base_rate'})
    b=product('B',rate=3.0); calls=[]
    spec={'mode':'recommendations','product_types':['savings'],'filters':[{'field':'term_months','op':'eq','value':12}]}
    def review(ctx):
        calls.append(deepcopy(ctx)); assert all(HIT_KEY not in h and KEY not in h for h in ctx['hits'])
        return review_all(ctx)
    db=FakeNeo4j([a,b]); result=fixed_agent(build_financial_product_agent,db,review).invoke(payload('product',spec,limit=1))
    assert result['status']=='completed',result
    assert len(result['data']['candidates'])==1 and len(result['data'][KEY])==1
    c=result['data']['candidates'][0]; assert c['product_id']=='A' and len(c['key_attributes']['rate_options'])==1
    assert len(result['data'][KEY][c['candidate_id']]['all_rate_options'])==2
    assert not search_issues(result)
    assert len(calls)==1 and db.last_query_count==3 and db.last_embedding_calls==0
    baseline_db=FakeNeo4j([a,b]); monkeypatch.setattr(n,'capture_product_display',lambda *args:None)
    baseline=fixed_agent(build_financial_product_agent,baseline_db,review).invoke(payload('product',spec,limit=1))
    comparable=deepcopy(result);comparable['data'].pop(KEY)
    assert comparable==baseline
    assert len(calls)==2 and calls[0]==calls[1] and baseline_db.last_query_count==db.last_query_count


def test_integration_policy_search_same_review_scope_and_display_fields():
    from test_search_agent_stability import FakeNeo4j, policy, payload, fixed_agent, review_all, build_policy_agent
    row,detail=policy('policy-a',0.9,'local-a');detail['display_properties']={'submission_document':'신분증','screening_method':'서류 심사'}
    calls=[]
    def review(ctx):
        calls.append(ctx); assert all(HIT_KEY not in h for h in ctx['hits']);return review_all(ctx)
    db=FakeNeo4j(policies=[(row,detail)])
    result=fixed_agent(build_policy_agent,db,review).invoke(payload('policy',{'mode':'recommendations','semantic_query':'청년 정책'},limit=1))
    assert result['status']=='completed',result
    c=result['data']['candidates'][0]; fields=result['data'][KEY][c['candidate_id']]['fields']
    assert next(f for f in fields if f['field']=='submission_document')['value']=='신분증'
    assert db.last_query_count==3 and db.last_embedding_calls==1 and len(calls)==1


def test_integration_dashboard_uses_exact_reviewed_candidate_without_changing_core():
    from agent.nodes.dashboard_builder import build_dashboard
    row,detail,c=fixture();snapshot=public_display_details(capture_product_display(row,detail,'r24'),c)
    ref={'source_task_id':'s','source_run_id':'r','candidate_id':c['candidate_id']}
    result={'status':'completed','task_id':'s','run_id':'r','scenario_id':None,'data':{'candidates':[c],KEY:{c['candidate_id']:snapshot}}}
    item={'kind':'C','payload':ref,'context':{'name':'fixture','agent':'product','scenario_id':None,'eligibility':{'status':'eligible'}},'internal':{'candidate':c}}
    r=SimpleNamespace(scenarios=[],items={'C1':item},accepted={'s':result},blocked={},omissions=[])
    before=deepcopy(r.accepted);view=build_dashboard(r)
    assert view['candidate_catalog'][0]['display_details']==snapshot
    assert view['candidate_catalog'][0]['key_attributes']==c['key_attributes'] and r.accepted==before
    assert view['metrics']==view['calculations']==[]
    r.accepted['s']['run_id']='old';assert 'display_details' not in build_dashboard(r)['candidate_catalog'][0]


def test_payload_byte_budget_keeps_selected_and_reports_omissions():
    from agent.node_agents.search.display_details import MAX_DETAILS_BYTES
    row,detail,c=fixture()
    row['options'].extend({'rate_option_id':f'wide{i}', 'term_months':6, 'base_rate':2.0,
                           'rate_type':'가'*4000, 'saving_type':'나'*4000} for i in range(40))
    out=public_display_details(capture_product_display(row,detail,'r24'),c)
    assert len(json.dumps(out,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode())<=MAX_DETAILS_BYTES
    assert any(o['selected_for_calculation'] for o in out['all_rate_options']) and out['options_omitted']>0
    assert public_display_details(out,c)==out
