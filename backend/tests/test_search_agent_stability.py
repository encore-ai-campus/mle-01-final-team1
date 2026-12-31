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
from agent.contracts.search_spec import normalize_spec

AS_OF = '2026-12-02'
BOOK = {'source':'test-fixture-only','regions':{'local-a':{'sido':'서울특별시','sigungu':'종로구'},'local-b':{'sido':'부산광역시'}},'nationwide_codes':['all-test']}


def product(pid, kind='savings', rate=4.0, term=12):
    return {'id':pid,'name':pid,'kind':kind,'institution_id':'bank','institution_name':'Fixture Bank',
            'disclosure':{'disclosure_id':pid+':202612','disclosure_month':'202612','disclosure_start_date':'2026-12-01','disclosure_end_date':'2026-12-31'},
            'options':[{'rate_option_id':pid+':'+str(term),'base_rate':rate,'base_rate_basis':'advertised_base_rate','term_months':term}]}


# 지역을 지정하지 않은 고정 정책은 전국형(적용 지역 200곳 이상)이다. 사용자 지역을 모르면
# 지역 한정 정책은 추천 후보에서 빠지므로, 지역과 무관한 기능 테스트가 그 규칙에 걸리지 않게 한다.
NATIONWIDE_REGIONS=[f'nation-{i:03d}' for i in range(200)]
# 'local-a'(종로구 1곳) 정책을 쓰는 테스트의 사용자 지역.
JONGNO={'basic_profile':{'age':25,'region_sido':'서울','region_sigungu':'종로구'},'financial_profile':{}}


def policy(pid, score, region=None, benefit='일반 지원 내용'):
    row={'id':pid,'name':pid,'age_limit_flag':'Y','min_age':19,'max_age':34,
         'application_start_date':'2026-01-01','application_end_date':'2026-12-31','score':score}
    detail={**row,'evidence':[],'benefits':[{'benefit':{'benefit_id':pid+':1','description':benefit},'evidence':[]}],
            'regions':NATIONWIDE_REGIONS if region is None else [region],'institutions':['Fixture Institution']}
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
        if query==n.POLICY_NATIONWIDE_VECTOR:
            # 실제 질의와 같은 기준: 지역 코드가 전국형 기준 이상이거나 없거나, 검증된 전국 정책이거나, 전국 코드에 걸린 정책.
            def codes(d): return [x.get('region_code') if isinstance(x,dict) else x for x in (d.get('regions') or [])]
            keep=[r for r,d in self.policies if len(codes(d))>=params['nationwide_min'] or not codes(d)
                  or r['id'] in params['verified_ids'] or set(codes(d))&set(params['nationwide_codes'])]
            return deepcopy(keep[:params['pool']])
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
    result=agent.invoke(payload('policy',{'mode':'recommendations','semantic_query':'주거 지원'},limit=1,profile=JONGNO))
    assert result['status']=='completed',result
    assert len(result['data']['candidates'][0]['evidence_refs'])>3000


def test_unconfirmable_required_constraint_returns_conditional_candidate():
    # 예: 전세대출 '1억 대출 가능'은 공시 자료에 한도가 없어 확인할 수 없다. 전부 버리지 않고 확인 필요로 남긴다.
    db=FakeNeo4j([product('loan-a','savings',4.0),product('loan-b','savings',3.9)])
    spec={'mode':'recommendations','product_types':['savings'],
          'review_constraints':[{'kind':'contract_condition','value':'필요 대출금 1억 원','required':True}]}
    def review(ctx):
        status={'loan-a':'unknown','loan-b':'not_matched'}
        return {'mode':'recommendations','needed_fields':[],'selected':[
            {'source_id':h['source_id'],'reason':'fixture','review_checks':[],
             'constraint_checks':[{'index':0,'status':status[h['source_id']],'quote':'','evidence_ref':h['evidence_refs'][0]}]}
            for h in ctx['hits']]}
    r=fixed_agent(build_financial_product_agent,db,review).invoke(payload('product',spec))
    assert r['status']=='completed',r
    assert [c['product_id'] for c in r['data']['candidates']]==['loan-a']
    e=r['data']['candidates'][0]['eligibility']
    assert e['status']=='needs_check' and '필수 조건 확인 필요: 필요 대출금 1억 원' in e['unverified_conditions']


def test_policy_review_compacts_nationwide_region_labels_but_output_keeps_them():
    # 전국 정책의 대상 지역 이름 수백 개가 판단 입력 크기 초과(SEARCH_CONTEXT_TOO_LARGE)를 일으켰다.
    db=FakeNeo4j(policies=[policy('policy-a',0.9,'local-a')],book=BOOK)
    labels=sorted([f'지역{i:03d} 구' for i in range(250)]+['서울특별시 종로구'])
    def search(req):
        found=db(req)
        found['hits'][0]['key_attributes']['region_match']={'status':'matched_area','region_labels':labels,
            'codebook_source':'test','interpretation':'graph_coverage_only_not_residence_eligibility'}
        return found
    def review(ctx):
        region=ctx['hits'][0]['key_attributes']['region_match']
        assert region['region_labels'][0]=='서울특별시 종로구'
        assert len(region['region_labels'])==5 and region['region_label_count']==251
        assert region['status']=='matched_area'
        return review_all(ctx)
    p={'basic_profile':{'age':25,'region_sido':'서울','region_sigungu':'종로구'},'financial_profile':{}}
    result=fixed_agent(build_policy_agent,search,review).invoke(payload('policy',{'mode':'recommendations','semantic_query':'주거 지원'},limit=1,profile=p))
    assert result['status']=='completed',result
    assert len(result['data']['candidates'][0]['key_attributes']['region_match']['region_labels'])==251


def test_policy_review_trims_lowest_ranked_hits_instead_of_failing_on_size():
    db=FakeNeo4j(policies=[policy('policy-a',0.9,'local-a'),policy('policy-b',0.8,'local-a'),policy('policy-c',0.7,'local-a')],book=BOOK)
    def search(req):
        found=db(req)
        for h in found['hits']: h['key_attributes']['fixture_blob']='x'*30000
        return found
    seen=[]
    def review(ctx):
        seen.append([h['source_id'] for h in ctx['hits']]); assert ctx['review_limit']==len(ctx['hits'])
        return review_all(ctx)
    result=fixed_agent(build_policy_agent,search,review).invoke(payload('policy',{'mode':'recommendations','semantic_query':'주거 지원'},limit=3,profile=JONGNO))
    assert result['status']=='completed',result
    assert seen==[['policy-a','policy-b']]
    assert [c['policy_id'] for c in result['data']['candidates']]==['policy-a','policy-b']
    assert 'REVIEW_POOL_TRIMMED_FOR_SIZE' in result['warnings']
    assert result['data']['search_meta']['reviewed_count']==2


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


def test_policy_vector_compares_relevant_benefits_before_trimming():
    low = policy('low', .99, benefit='매월 본인이 10만 원을 저축하면 정부가 10만 원을 지원')
    high = policy('high', .95, benefit='매월 본인이 10만 원을 저축하면 정부가 30만 원을 지원')
    db = FakeNeo4j(policies=[low, high])
    spec = {'mode': 'recommendations', 'semantic_query': '청년 매칭 지원'}
    result = db(request('policy', spec, limit=1))
    assert [hit['source_id'] for hit in result['hits']] == ['high']
    assert db.last_embedding_calls == 1


@pytest.mark.parametrize('description', ['현금 지원금', '월세 지원금', '이자 지원금'])
def test_policy_ranks_comparable_published_amounts_after_review(description):
    rows = [
        policy('low', .99, benefit=f'{description} 월 10만 원 지급 (12개월)'),
        policy('one-off', .98, benefit=f'{description} 일시금 100만 원 지급'),
        policy('cap', .97, benefit=f'{description} 월 최대 90만 원 지급 (12개월)'),
        policy('longer', .96, benefit=f'{description} 월 95만 원 지급 (24개월)'),
        policy('high', .95, benefit=f'{description} 월 30만 원 지급 (12개월)'),
    ]
    db = FakeNeo4j(policies=rows)
    spec = {'mode': 'recommendations', 'semantic_query': '청년 지원'}
    result = fixed_agent(build_policy_agent, db).invoke(payload('policy', spec))
    assert [item['policy_id'] for item in result['data']['candidates']] == ['high', 'one-off', 'cap']


def test_policy_benefit_does_not_override_application_status_or_eligibility():
    active = policy('active', .95, benefit='월세 지원금 월 10만 원 지급 (12개월)')
    unknown = policy('unknown', .99, benefit='월세 지원금 월 50만 원 지급 (12개월)')
    for record in unknown:
        record.pop('application_start_date')
        record.pop('application_end_date')
    ineligible = policy('ineligible', .98, benefit='월세 지원금 월 90만 원 지급 (12개월)')
    for record in ineligible:
        record['min_age'] = 30
        record['max_age'] = 35
    db = FakeNeo4j(policies=[unknown, ineligible, active])
    spec = {'mode': 'recommendations', 'semantic_query': '청년 주거비 지원'}
    view = {'basic_profile': {'age': 24}, 'financial_profile': {}}
    result = db(request('policy', spec, limit=3, profile=view))
    assert [hit['source_id'] for hit in result['hits']] == ['active', 'unknown']


def test_explicit_policy_semantic_sort_overrides_benefit_priority():
    low = policy('low', .99, benefit='월세 지원금 월 10만 원 지급 (12개월)')
    high = policy('high', .95, benefit='월세 지원금 월 30만 원 지급 (12개월)')
    db = FakeNeo4j(policies=[low, high])
    spec = {'mode': 'recommendations', 'semantic_query': '청년 주거비 지원',
            'sort': [{'field': 'semantic_score', 'direction': 'desc'}]}
    result = db(request('policy', spec, limit=2))
    assert [hit['source_id'] for hit in result['hits']] == ['low', 'high']

def test_policy_ranks_fixed_cash_on_a_labeled_line_of_the_source():
    low = policy('low', .99, benefit='○ 사업대상: 보호 종료 청년\n- 지원내용: 매월 30만원 현금 지급(본인 명의 계좌 이체)')
    high = policy('high', .95, benefit='○ 사업대상: 보호 종료 청년\n- 지원내용: 매월 50만원 현금 지급(본인 명의 계좌 이체)')
    db = FakeNeo4j(policies=[low, high])
    spec = {'mode': 'recommendations', 'semantic_query': '청년 자립 지원수당'}
    result = db(request('policy', spec, limit=1))
    assert [hit['source_id'] for hit in result['hits']] == ['high']


def test_policy_parses_labeled_matching_clause_without_adding_other_benefits():
    low = policy('low', .99, benefit='○ 근로소득장려금 지원\n· 매월 10만원 저축 시 정부가 월 10만원 지원')
    high = policy('high', .95, benefit='○ 근로소득장려금 지원\n· 매월 10만원 저축 시 정부가 월 30만원 지원\n○ 정책대상별 추가지원금 (해당자)\n· 근로소득공제금(월 10만원)')
    db = FakeNeo4j(policies=[low, high])
    spec = {'mode': 'recommendations', 'semantic_query': '청년 매칭 지원'}
    result = db(request('policy', spec, limit=1))
    assert [hit['source_id'] for hit in result['hits']] == ['high']

def test_policy_ranks_published_caps_only_against_caps_with_the_same_period():
    low = policy('A 청년 월세 지원', .99, benefit='ㅇ (주요내용) 월 최대 15만원 최대 24개월간 지원')
    fixed = policy('B 청년 월세 지원', .98, benefit='월세 지원금 월 20만원 지급 (24개월)')
    short = policy('C 청년 월세 지원', .97, benefit='ㅇ (주요내용) 월 최대 60만원 최대 12개월간 지원')
    high = policy('D 청년 월세 지원', .96, benefit='ㅇ (주요내용) 월 최대 30만원 최대 24개월간 지원')
    db = FakeNeo4j(policies=[low, fixed, short, high])
    spec = {'mode': 'recommendations', 'semantic_query': '청년 월세 지원'}
    result = db(request('policy', spec, limit=4))
    assert [hit['source_id'][0] for hit in result['hits']] == ['D', 'B', 'C', 'A']

def test_user_requested_benefit_order_overrides_planner_relevance_sort():
    low = policy('low', .99, benefit='월세 지원금 월 10만 원 지급 (12개월)')
    high = policy('high', .95, benefit='월세 지원금 월 30만 원 지급 (12개월)')
    db = FakeNeo4j(policies=[low, high])
    spec = {'mode': 'recommendations', 'semantic_query': '청년 월세 지원',
            'sort': [{'field': 'semantic_score', 'direction': 'desc'}]}
    question = '청년 월세 지원 정책을 찾아줘. 지급 기준이 같은 경우 지원 한도가 큰 순으로 정리해줘.'
    agent = fixed_agent(build_policy_agent, db)
    result = agent.invoke({**payload('policy', spec), 'user_query': question})
    assert [c['policy_id'] for c in result['data']['candidates']] == ['high', 'low']

    relevance = agent.invoke({**payload('policy', spec), 'user_query': '청년 월세 정책을 관련도순으로 보여줘.'})
    assert [c['policy_id'] for c in relevance['data']['candidates']] == ['low', 'high']


def test_policy_ranks_explicit_monthly_reimbursement_caps():
    low = policy('A 청년 월세 지원', .99, benefit='○ 지원내용 : 임차료 월 최대 20만원씩 최대 24개월간 지원(실비지급)')
    high = policy('B 청년 월세 지원', .95, benefit='○ 지원내용 : 임차료 월 최대 30만원씩 최대 24개월간 지원(실비 지급)')
    spec = {'mode': 'recommendations', 'semantic_query': '청년 월세 지원'}
    db = FakeNeo4j(policies=[low, high])
    result = db(request('policy', spec, limit=2))
    assert [h['source_id'][0] for h in result['hits']] == ['B', 'A']

def test_policy_recommendation_preserves_cited_catalog_description():
    row, detail = policy('rent-support', .99, benefit='청년 주거비 부담을 완화하는 사업')
    original = '월 임차료 지원(최대 20만원/서울시 12개월, 국토부 24개월)'
    detail['policy_description'] = original
    spec = {'mode': 'recommendations', 'semantic_query': '청년 월세 지원'}
    agent = fixed_agent(build_policy_agent, FakeNeo4j(policies=[(row, detail)]))
    result = agent.invoke(payload('policy', spec))
    candidate, = result['data']['candidates']
    assert candidate['key_attributes']['policy_description'] == original
    assert 'neo4j:YouthPolicy:rent-support#policy_description' in candidate['evidence_refs']


def test_policy_refills_when_first_pool_has_too_few_open_candidates():
    policies = [policy(f'p{i:02}', .99-i/1000) for i in range(60)]
    for index, pair in enumerate(policies):
        if index not in (0, 1, 55):
            for record in pair:
                record.pop('application_start_date')
                record.pop('application_end_date')
    db = FakeNeo4j(policies=policies)
    spec = {'mode': 'recommendations', 'semantic_query': '청년 월세 지원', 'requested_limit': 3}
    result = db(request('policy', spec, limit=3))
    assert [hit['source_id'] for hit in result['hits']] == ['p00', 'p01', 'p55']
    assert db.last_embedding_calls == 1

def test_policy_conditions_use_evidenced_original_when_fields_are_blank_or_conflicting():
    row, detail = policy('monthly-rent', .95, benefit='○ 지원대상 : 19~34세 이하 별도 거주 무주택 청년\n- 청년 본인소득 기준 중위소득 60%이하, 원가구 소득 100%이하')
    for item in (row, detail):
        item['age_limit_flag'] = 'N'
    hit = n.policy_hit(row, AS_OF, detail)
    from agent.node_agents.search.catalog_conditions import catalog_presentation, unresolved_eligibility
    data = {c['field']:c for c in catalog_presentation(hit)['conditions']}
    assert data['age_limit_flag']['status'] == 'ambiguous'
    assert '19~34세' in data['age_limit_flag']['source_text']
    assert '중위소득 60%이하' in data['income_condition_note']['source_text']
    assert data['income_condition_note']['status'] == 'needs_check'
    assert unresolved_eligibility(hit) == ['소득 조건 확인 필요', '연령 조건 확인 필요']


def test_policy_metadata_uses_only_the_matching_checked_in_snapshot():
    policy_id = '20260409005400212654'
    catalog = n._policy_metadata_catalog()
    snapshot = catalog[policy_id]
    row = {'id': policy_id, 'name': '청년 월세 지원'}
    detail = {**row, 'policy_description': snapshot['policy_description'], 'benefits': [
        {'benefit': {'benefit_id':policy_id+':001','description':snapshot['support_content']}, 'evidence':[]}],
        'evidence':[], 'regions':[], 'institutions':[]}
    hit = n.policy_hit(row, AS_OF, detail)
    attrs = hit['key_attributes']
    assert attrs['source_updated_on'] == '2026-04-09'
    assert attrs['reference_urls'][0].startswith('https://www.ulsan.go.kr/')
    assert 'youth_policy|'+policy_id+'|reference_url_1|processed' in hit['evidence_refs']
    assert 'application_url' not in hit
    detail['benefits'][0]['benefit']['description'] = '다른 공고 버전'
    assert 'source_updated_on' not in n.policy_hit(row, AS_OF, detail)['key_attributes']


def test_same_rate_puts_confirmed_candidate_before_conditional_one():
    # 라이브: 6개월 4.00% 동률에서 '가입플랜별 금액 확인 필요' 상품이 ID 순으로 1위가 되어
    # 조건이 확인된 같은 금리 상품이 밀렸다. 같은 정렬 값이면 '가능'을 앞에 둔다.
    db=FakeNeo4j([product('a-plan',rate=4.0),product('b-confirmed',rate=4.0),product('c-lower',rate=3.9)])
    spec={'mode':'recommendations','product_types':['savings'],'sort':[{'field':'base_rate','direction':'desc'}],
          'review_constraints':[{'kind':'contract_condition','value':'월 50만 원 납입','required':True}]}
    note='월 최대 50만 원까지 납입 가능'
    def search_with(store):
        def search(req):
            found=store(req)
            for h in found['hits']:
                h.setdefault('review_text',[]).append({'field':'additional_note','text':note,'evidence_ref':h['evidence_refs'][0]})
            return found
        return search
    def review(ctx):
        # a-plan만 필수 조건을 공시 자료로 확인할 수 없다 → '확인 필요'
        return {'mode':'recommendations','needed_fields':[],'selected':[
            {'source_id':h['source_id'],'reason':'fixture','review_checks':[],
             'constraint_checks':[{'index':0,'status':'unknown','quote':'','evidence_ref':h['evidence_refs'][0]} if h['source_id']=='a-plan'
                                  else {'index':0,'status':'matched','quote':note,'evidence_ref':h['evidence_refs'][0]}]}
            for h in ctx['hits']]}
    r=fixed_agent(build_financial_product_agent,search_with(db),review).invoke(payload('product',spec))
    assert r['status']=='completed',r
    cands=r['data']['candidates']
    assert [c['product_id'] for c in cands]==['b-confirmed','a-plan','c-lower']
    assert [c['eligibility']['status'] for c in cands[:2]]==['eligible','needs_check']
    # 금리가 더 높으면 '확인 필요'여도 앞에 둔다(동률일 때만 상태로 가른다).
    db=FakeNeo4j([product('a-plan',rate=4.1),product('b-confirmed',rate=4.0)])
    r=fixed_agent(build_financial_product_agent,search_with(db),review).invoke(payload('product',spec))
    assert [c['product_id'] for c in r['data']['candidates']]==['a-plan','b-confirmed']


def test_named_policy_facts_always_include_name_and_catalog_eligibility_fields():
    # Y-023/024: 계획이 'eligibility_conditions'만 요청하면 카탈로그에 그 값이 없어 사실이 0건이 되고
    # 대상을 못 찾은 것으로 처리됐다. 같은 계획에 policy_name이 있으면 통과했다.
    row,detail=policy('academy',.9)
    db=FakeNeo4j(policies=[(row,detail)],book=BOOK)
    # 에이전트가 세운 계획(위임 경로)에만 적용한다. 호출자가 필드를 지정한 직접 요청은 그대로 실행한다.
    spec={'planning':'agent','mode':'facts','targets':[{'kind':'policy_name','name':'academy'}],'fact_fields':['eligibility_conditions']}
    r=fixed_agent(build_policy_agent,db).invoke(payload('policy',spec,limit=0))
    assert r['status']=='completed',r
    fields={f['field'] for f in r['data']['facts'] if f['status']=='verified'}
    assert {'policy_name','min_age','max_age'} <= fields
    assert r['data']['search_meta']['executed_spec']['fact_fields'][0]=='eligibility_conditions'


def test_fact_field_completion_leaves_id_and_record_targets_unchanged():
    from agent.node_agents.search.engine import _complete_fact_fields
    spec={'mode':'facts','targets':[{'kind':'product_id','id':'p1'}],'fact_fields':['rate_options']}
    assert _complete_fact_fields(spec) is spec
    named={'mode':'facts','targets':[{'kind':'product_name','name':'A'}],'fact_fields':['rate_options']}
    assert _complete_fact_fields(named)['fact_fields']==['rate_options','product_name']
    rec={'mode':'recommendations','product_types':['savings']}
    assert _complete_fact_fields(rec) is rec


def test_policy_for_organizations_is_dropped_only_with_grounded_quote():
    # 채용 기업에 지급하는 지원금, 기관 설치·운영 사업은 개인 추천이 아니다(2·3차 평가에서 반복 선택).
    # 선택기가 기업·기관으로 판단해도 근거 인용이 원문에 없으면 쓰지 않고 후보를 유지한다.
    db=FakeNeo4j(policies=[policy('policy-a',0.9,'local-a','중소기업에 신규채용시 1인당 월 70만원 지급'),
                           policy('policy-b',0.8,'local-a','청년 본인에게 월세 20만원 지원'),
                           policy('policy-c',0.7,'local-a','청년 취업 상담 제공')],book=BOOK)
    def review(ctx):
        def applicant(h):
            ref=next(t['evidence_ref'] for t in h['review_text'] if '지급' in t['text'] or '지원' in t['text'] or '제공' in t['text'])
            return {'policy-a':{'type':'organization','quote':'중소기업에 신규채용시','evidence_ref':ref},
                    'policy-b':{'type':'individual','quote':'청년 본인에게','evidence_ref':ref},
                    'policy-c':{'type':'organization','quote':'원문에 없는 문구','evidence_ref':ref}}[h['source_id']]
        return {'mode':'recommendations','needed_fields':[],'selected':[
            {'source_id':h['source_id'],'reason':'fixture','review_checks':[],'constraint_checks':[],'applicant':applicant(h)}
            for h in ctx['hits']]}
    result=fixed_agent(build_policy_agent,db,review).invoke(payload('policy',{'mode':'recommendations','semantic_query':'청년 지원'},limit=3,profile=JONGNO))
    assert result['status']=='completed',result
    assert [c['policy_id'] for c in result['data']['candidates']]==['policy-b','policy-c']
    assert 'APPLICANT_NOT_INDIVIDUAL' in result['warnings']


def test_policy_selector_schema_requires_applicant_but_product_schema_does_not():
    from agent.node_agents.search.selector import POLICY_SCHEMA, SCHEMA
    policy_item=POLICY_SCHEMA['properties']['selected']['items']; product_item=SCHEMA['properties']['selected']['items']
    assert 'applicant' in policy_item['required'] and policy_item['properties']['applicant']['properties']['type']['enum']==['individual','organization','unclear']
    assert 'applicant' not in product_item['properties'] and 'applicant' not in product_item['required']


def test_local_policies_are_skipped_only_when_residence_is_unknown():
    # 사는 곳을 모르면 지역 한정 정책(적용 지역 200곳 미만)은 신청 가능 여부를 알 수 없어 후보에서 뺀다.
    # 지역을 알면 지금처럼 지역 정책도 후보에 남는다.
    db=FakeNeo4j(policies=[policy('local',0.99,'local-a'),policy('nationwide',0.9)],book=BOOK)
    spec={'mode':'recommendations','semantic_query':'청년 지원'}
    unknown=db(request('policy',spec))
    assert [h['source_id'] for h in unknown['hits']]==['nationwide']
    assert 'POLICY_LOCAL_SKIPPED_RESIDENCE_UNKNOWN' in unknown['warnings']
    known=db(request('policy',spec,profile=JONGNO))
    assert {h['source_id'] for h in known['hits']}=={'local','nationwide'}
    assert 'POLICY_LOCAL_SKIPPED_RESIDENCE_UNKNOWN' not in known['warnings']


def test_recovery_merges_new_candidates_instead_of_dropping_the_first_result():
    # 재계획 전후 결과 중 하나만 고르면, 버린 쪽에만 있던 후보(정답 포함)를 잃었다.
    # 추천 모드에서는 첫 결과를 앞에 두고 재계획에서 새로 찾은 후보만 한도까지 붙인다.
    from agent.supervisor.candidate_budget import validate_candidate_output
    from agent.contracts.search_spec import delegate_spec
    db=FakeNeo4j(policies=[policy('policy-a',0.9),policy('policy-b',0.8),policy('policy-c',0.7)])
    def search(req):
        found=db(req); found['outcome']='partial'  # 검토 후보가 잘려 후보가 모자란 상황
        return found
    picks=iter([['policy-a'],['policy-a','policy-b']])
    def review(ctx):
        chosen=next(picks)
        return {'mode':'recommendations','needed_fields':[],'selected':[
            {'source_id':h['source_id'],'reason':'fixture','review_checks':[],'constraint_checks':[]} for h in ctx['hits'] if h['source_id'] in chosen]}
    def planner(domain,question,*,objective=None,request=None,feedback=None):
        query='청년 지원' if feedback is None else '청년 지원 정책'
        return {'search_specs':[{'mode':'recommendations','semantic_query':query}],'supplied_profile':{},'clarification':''}
    agent=build_policy_agent(search,selector=review,planner=planner); agent.today=lambda:date.fromisoformat(AS_OF)
    request=delegate_spec('policy',{'mode':'recommendations'})
    out=agent.invoke({**payload('policy',{'mode':'recommendations','semantic_query':'청년 지원'}),'search_spec':request})
    assert out['status']=='completed',out
    assert [c['policy_id'] for c in out['data']['candidates']]==['policy-a','policy-b']
    assert [c['rank'] for c in out['data']['candidates']]==[1,2]
    meta=out['data']['search_meta']
    assert meta['selected_count']==2 and meta['plan_source']=='agent_model' and meta['recovery_spec']['semantic_query']=='청년 지원 정책'
    assert 'SEARCH_SELF_RECOVERY_MERGED' in out['warnings'] and 'SEARCH_SELF_RECOVERED' not in out['warnings']
    assert set(out['data']['candidates'][1]['evidence_refs'])<=set(out['evidence_refs'])
    task={'task_id':'test-task','run_id':'test-run','scenario_id':None,'agent':'policy','depends_on':[],
          'search_spec':request,'candidate_limit':3,'fact_limit':None}
    validate_candidate_output(task,out)


def test_policy_area_mismatch_filtered_only_for_personal_recommendations():
    from agent.node_agents.search.validation import filter_and_order
    hit = {'source_id': 'local', 'category': 'policy', 'availability': 'active',
           'eligibility': {'status': 'needs_check'}, 'key_attributes': {'region_match': {'status': 'different_area'}}}
    spec = {'mode': 'recommendations', 'semantic_query': '지원'}
    assert filter_and_order([hit], spec, 'policy') == ([], 0, 1)
    spec['retrieval'] = {'target_regions': ['부산']}
    assert len(filter_and_order([hit], spec, 'policy')[0]) == 1
