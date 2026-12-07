"""Offline regressions for PR #43-compatible production search paths.

The fake adapter replaces only Neo4j I/O and embedding/review calls. No API keys.
"""
from copy import deepcopy
from datetime import date

import pytest

from agent.node_agents.search import neo4j_searcher as n
from agent.node_agents.search.retrieval_stability import region_info, validate_region_codebook
from agent.node_agents.search.validation import enrich_policy_benefits
from agent.node_agents.financial_product_agent.financial_product_agent_main import build_financial_product_agent
from agent.node_agents.policy_agent.policy_agent_main import build_policy_agent
from agent.search_spec import normalize_spec

AS_OF = '2026-12-02'
BOOK = {'source':'test-fixture-only','regions':{'local-a':{'sido':'서울특별시','sigungu':'종로구'},'local-b':{'sido':'부산광역시'}},'nationwide_codes':['all-test']}


def product(pid, kind='savings', rate=4.0, term=12):
    return {'id':pid,'name':pid,'kind':kind,'institution_id':'bank','institution_name':'Fixture Bank',
            'disclosure':{'disclosure_id':pid+':202612','disclosure_month':'202612','disclosure_start_date':'2026-12-01','disclosure_end_date':'2026-12-31'},
            'options':[{'rate_option_id':pid+':'+str(term),'base_rate':rate,'base_rate_basis':'advertised_base_rate','term_months':term}]}


def policy(pid, score, region='local-b', benefit='일반 지원 내용'):
    row={'id':pid,'name':pid,'age_limit_flag':'Y','min_age':19,'max_age':34,
         'application_start_date':'2026-01-01','application_end_date':'2026-12-31','score':score}
    detail={**row,'evidence':[],'benefits':[{'benefit':{'benefit_id':pid+':1','description':benefit},'evidence':[]}],
            'regions':[region],'institutions':['Fixture Institution']}
    return row,detail


class FakeNeo4j(n.Neo4jSearcher):
    def __init__(self, products=(), policies=(), *, missing=(), changed=(), bad_evidence=False, book=None):
        super().__init__(None, embed=self.fake_embed, region_codebook=book)
        self.products=list(products); self.policies=list(policies); self.missing=set(missing); self.changed=set(changed)
        self.bad_evidence=bad_evidence; self.calls=[]; self.embedding_inputs=[]
    def fake_embed(self, text):
        self.embedding_inputs.append(text)
        return [1.0]+[0.0]*(n.DIMENSIONS-1)
    def _run(self, query, **params):
        self.calls.append((query,deepcopy(params))); self.last_query_count+=1
        if query==n.PRODUCT_SCAN:
            return deepcopy([r for r in self.products if r['kind'] in params['kinds'] and (not params['target_id'] or r['id']==params['target_id']) and (not params['target_name'] or r['name']==params['target_name'])])
        if query==n.PRODUCT_DETAILS:
            return [{'id':r['id'],'product':{'product_name':r['name']},'evidence':[]} for r in self.products if r['id'] in params['ids'] and r['id'] not in self.missing]
        if query==n.RATE_DETAILS:
            out=[]
            for r in self.products:
                for o in r['options']:
                    rid=o['rate_option_id']
                    if rid not in params['ids']: continue
                    option=deepcopy(o)
                    if r['id'] in self.changed: option['base_rate']+=1
                    source_id=rid if not self.bad_evidence else 'wrong-option'
                    evidence=[{'evidence_id':n.property_ref('RateOption',source_id,'base_rate'),'source_record_key':source_id,
                               'supports_property':'base_rate','source_field':'base_rate','source_value':o['base_rate']}]
                    out.append({'id':rid,'option':option,'evidence':evidence})
            return out
        if query==n.POLICY_MODEL: return [{'model':n.EMBEDDING_MODEL,'dimensions':n.DIMENSIONS}]
        if query==n.POLICY_VECTOR: return deepcopy([r for r,_ in self.policies][:params['pool']])
        if query==n.POLICY_DETAILS: return deepcopy([d for r,d in self.policies if r['id'] in params['ids'] and r['id'] not in self.missing])
        if query==n.POLICY_TARGET: return deepcopy([r for r,d in self.policies if r['id']==params['target_id'] or r['name']==params['target_name']])
        raise AssertionError('unexpected query')


def payload(domain, spec, *, limit=3, profile=None):
    return {'task_id':'test-task','run_id':'test-run','plan_revision':1,'scenario_id':None,
            'objective':'fixture objective','user_query':'fixture question','profile_view':profile or {'basic_profile':{},'financial_profile':{}},
            'candidate_limit':limit,'search_spec':normalize_spec(domain,spec), 'fact_limit':{'max_targets':10,'max_records':30}}


def request(domain,spec,*,limit=10,profile=None):
    return {'domain':domain,'objective':'test','user_query':'','profile_view':profile or {},'as_of':AS_OF,
            'limit':limit,'search_spec':normalize_spec(domain,spec),'search_criteria':{},'fact_limit':{'max_targets':10,'max_records':30}}


def review_all(context):
    # Reversed model order tests deterministic server-side candidate ranking.
    return {'mode':'recommendations','selected':[{'source_id':h['source_id'],'reason':'fixture reason','review_checks':[],'constraint_checks':[]} for h in reversed(context['hits'])],'needed_fields':[]}


def fixed_agent(factory, searcher, selector=review_all):
    agent=factory(searcher,selector=selector); agent.today=lambda:date.fromisoformat(AS_OF)
    return agent


def test_product_agent_balances_two_types_without_more_review_calls():
    db=FakeNeo4j([product(f'd{i:02}','deposit',5-i/100) for i in range(15)]+[product(f's{i:02}','savings',3-i/100) for i in range(5)])
    calls=[]
    def review(ctx):
        calls.append(ctx); assert len(ctx['hits'])==10
        assert {h['category'] for h in ctx['hits']}=={'deposit','savings'}
        return review_all(ctx)
    agent=fixed_agent(build_financial_product_agent,db,review)
    result=agent.invoke(payload('product',{'mode':'recommendations','product_types':['deposit','savings']}))
    assert result['status']=='completed',result
    assert [c['product_type'] for c in result['data']['candidates']]==['deposit','savings','deposit']
    assert len(calls)==1 and db.last_query_count==3 and db.last_embedding_calls==0


def test_explicit_rate_sort_overrides_type_balance():
    db=FakeNeo4j([product('deposit','deposit',5),product('saving','savings',3)])
    spec={'mode':'recommendations','product_types':['savings','deposit'],'sort':[{'field':'base_rate','direction':'desc'}]}
    r=db(request('product',spec))
    assert [h['source_id'] for h in r['hits']]==['deposit','saving']


def test_refill_missing_or_changed_detail_without_unbounded_reads():
    db=FakeNeo4j([product(f'p{i:02}',rate=5-i/100) for i in range(15)],missing={'p00'},changed={'p01'})
    r=db(request('product',{'mode':'recommendations','product_types':['savings']},limit=5))
    assert r['outcome']=='partial' and len(r['hits'])==5 and db.last_query_count==5
    assert {h['source_id'] for h in r['hits']}.isdisjoint({'p00','p01'})
    assert 'CATALOG_CHANGED_DURING_READ' in r['warnings']


def test_same_option_and_rate_evidence_are_preserved():
    a=product('A',rate=3); a['options'].append({'rate_option_id':'A:24','base_rate':5,'base_rate_basis':'advertised_base_rate','term_months':24})
    db=FakeNeo4j([a,product('B',rate=4)],bad_evidence=True)
    spec={'mode':'recommendations','product_types':['savings'],'filters':[{'field':'term_months','op':'eq','value':12},{'field':'base_rate','op':'gte','value':4}]}
    r=fixed_agent(build_financial_product_agent,db).invoke(payload('product',spec))
    (candidate,)=r['data']['candidates']; (option,)=candidate['key_attributes']['rate_options']
    assert candidate['selected_rate_option_id']==option['rate_option_id']=='B:12'
    assert option['base_rate']['evidence_ref']==n.property_ref('RateOption','B:12','base_rate')
    assert option['base_rate']['evidence_ref'] in r['evidence_refs']


def test_fact_query_retains_all_options_and_nested_rate_evidence_no_llm():
    a=product('A'); a['options'].append({'rate_option_id':'A:24','base_rate':5,'base_rate_basis':'advertised_base_rate','term_months':24})
    db=FakeNeo4j([a]); spec={'mode':'facts','targets':[{'kind':'product_id','id':'A'}],'fact_fields':['rate_options']}
    def never(_): raise AssertionError('facts must not review')
    r=fixed_agent(build_financial_product_agent,db,never).invoke(payload('product',spec,limit=0))
    assert r['status']=='completed' and r['data']['search_meta']['outcome']=='found',r
    options=r['data']['facts'][0]['value']; assert len(options)==2
    assert all(o['base_rate']['evidence_ref'] in r['evidence_refs'] for o in options)
    assert db.last_embedding_calls==0


def test_policy_agent_expands_for_matching_benefit_and_region_once():
    rows=[policy(f'p{i:02}',1-i/1000) for i in range(50)]
    rows[25]=policy('p25',0.975,'local-a','매월 본인이 10만 원을 저축하면 정부가 30만 원을 지원')
    db=FakeNeo4j(policies=rows,book=BOOK)
    spec={'mode':'recommendations','semantic_query':'정부 매칭 지원','review_constraints':[{'kind':'require_benefit_type','value':'matching_contribution','required':True}]}
    p={'basic_profile':{'age':25,'region_sido':'서울','region_sigungu':'종로구'},'financial_profile':{}}
    calls=[]
    def review(ctx):
        calls.append(ctx); assert len(ctx['hits'])<=10
        assert ctx['hits'][0]['source_id']=='p25'
        assert 'region_codes' not in ctx['hits'][0]['key_attributes']
        return review_all(ctx)
    r=fixed_agent(build_policy_agent,db,review).invoke(payload('policy',spec,profile=p))
    assert r['status']=='completed',r
    assert r['data']['candidates'][0]['policy_id']=='p25'
    assert r['data']['candidates'][0]['key_attributes']['benefits'][0]['support_amount_krw']['value']==300000
    assert db.embedding_inputs==['정부 매칭 지원'] and db.last_embedding_calls==1 and len(calls)==1
    assert sum(len(params['ids']) for q,params in db.calls if q==n.POLICY_DETAILS)<=40
    assert db.last_query_count<=5


def test_policy_review_uses_citable_refs_without_losing_output_provenance():
    db=FakeNeo4j(policies=[policy('policy-a',0.9,'local-a')],book=BOOK)
    extra=[f'neo4j:Region:district-{i:04d}#region_code' for i in range(3000)]
    def search(req):
        found=db(req)
        found['hits'][0]['evidence_refs'].extend(extra)
        return found
    def review(ctx):
        assert len(ctx['hits'][0]['evidence_refs'])<100
        return review_all(ctx)
    agent=fixed_agent(build_policy_agent,search,review)
    result=agent.invoke(payload('policy',{'mode':'recommendations','semantic_query':'주거 지원'},limit=1))
    assert result['status']=='completed',result
    assert len(result['data']['candidates'][0]['evidence_refs'])>3000


def test_policy_simple_retrieval_stays_ranked_and_cheap():
    db=FakeNeo4j(policies=[policy(f'p{i:02}',1-i/1000) for i in range(20)])
    r=db(request('policy',{'mode':'recommendations','semantic_query':'청년 정책'},limit=5))
    assert [h['source_id'] for h in r['hits']]==[f'p{i:02}' for i in range(5)]
    assert db.last_embedding_calls==1 and db.last_query_count==3


def test_unknown_region_is_not_a_disqualification():
    book=validate_region_codebook(BOOK); p={'basic_profile':{'region_sido':'서울','region_sigungu':'종로구'}}
    assert region_info(['missing'],p,book)['status']=='unverified'
    assert region_info(['local-b','missing'],p,book)['status']=='unverified'
    assert region_info(['local-b'],p,book)['status']=='different_area'
    assert region_info(['all-test'],p,book)['status']=='matched_area'
    assert region_info(['local-a'],p,None) is None
    with pytest.raises(ValueError): validate_region_codebook({**BOOK,'nationwide_codes':['local-a']})


def test_ambiguous_benefit_amount_is_not_inferred():
    row,detail=policy('p',0.9,benefit='매월 본인이 10만 원을 저축하면 정부가 최대 30만 원을 지원')
    h=n.policy_hit(row,AS_OF,detail); enrich_policy_benefits(h)
    assert 'support_amount_krw' not in h['key_attributes']['benefits'][0]


def test_review_pool_exhaustion_is_partial_not_global_no_match():
    db=FakeNeo4j([product(f'p{i:02}') for i in range(15)])
    r=fixed_agent(build_financial_product_agent,db,lambda _: {'mode':'no_match','selected':[],'needed_fields':[]}).invoke(payload('product',{'mode':'recommendations','product_types':['savings']}))
    assert r['data']['search_meta']['outcome']=='partial' and 'REVIEW_POOL_EXHAUSTED' in r['warnings']
