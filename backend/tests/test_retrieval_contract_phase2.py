"""SearchSpec compatibility and v2 boundary regressions (no network)."""
import unittest
from agent.contracts.search_spec import normalize_spec, SearchSpecError
from agent.contracts.retrieval import normal_name, name_matches, route_for
from agent.supervisor.llm.schema_constraints import search_schema


class RetrievalContractTests(unittest.TestCase):
    def test_legacy_product(self):
        s={'mode':'recommendations','product_types':['savings'],'filters':[{'field':'term_months','op':'eq','value':12}]}
        self.assertEqual(normalize_spec('product',s),s)
        self.assertEqual(route_for('product',s),'structured')

    def test_legacy_policy(self):
        s={'mode':'recommendations','semantic_query':'청년 자격시험 응시료'}
        self.assertEqual(normalize_spec('policy',s),s)
        self.assertEqual(route_for('policy',s),'semantic')

    def test_policy_history(self):
        s=normalize_spec('policy',{'mode':'facts','semantic_query':'자격시험 응시료 지원','fact_fields':['policy_name','application_period'],
            'retrieval':{'strategy':'hybrid','purpose':'regional_history','target_regions':['전남 영암군'],'keywords':{'required':['응시료']}}})
        self.assertEqual(s['retrieval']['temporal_scope'],'include_expired')
        self.assertEqual(route_for('policy',s),'hybrid')

    def test_keyword_policy_without_embedding(self):
        s=normalize_spec('policy',{'mode':'recommendations','retrieval':{'strategy':'keyword','keywords':{'required':['응시료']}}})
        self.assertEqual(route_for('policy',s),'keyword')

    def test_product_keyword_facts(self):
        s=normalize_spec('product',{'mode':'facts','fact_fields':['product_name'],'retrieval':{'strategy':'keyword','keywords':{'required':['푸른적금']}}})
        self.assertEqual(route_for('product',s),'keyword')

    def test_exact_target(self):
        s=normalize_spec('product',{'mode':'facts','targets':[{'kind':'product_id','id':'p1'}],'fact_fields':['rate_options'],'retrieval':{'strategy':'exact'}})
        self.assertEqual(route_for('product',s),'exact')

    def test_product_semantic_rejected(self):
        for x in (None,'','적금'):
            with self.subTest(x=x),self.assertRaises(SearchSpecError):normalize_spec('product',{'mode':'recommendations','product_types':['savings'],'semantic_query':x})

    def test_historical_recommendation_rejected(self):
        with self.assertRaises(SearchSpecError):normalize_spec('policy',{'mode':'recommendations','semantic_query':'시험','retrieval':{'temporal_scope':'include_expired'}})

    def test_exact_lexical_conflict(self):
        with self.assertRaises(SearchSpecError):normalize_spec('policy',{'mode':'facts','targets':[{'kind':'policy_id','id':'1'}],'fact_fields':['policy_name'],'retrieval':{'strategy':'keyword','keywords':{'required':['응시료']}}})

    def test_fact_limits(self):
        with self.assertRaises(SearchSpecError):normalize_spec('product',{'mode':'facts','requested_limit':2,'fact_fields':['product_name'],'retrieval':{'strategy':'keyword','keywords':{'required':['적금']}}})

    def test_keyword_private_text_rejected(self):
        for x in ('01012345678','someone@example.com','https://example.com'):
            with self.subTest(x=x),self.assertRaises(SearchSpecError):normalize_spec('policy',{'mode':'recommendations','retrieval':{'strategy':'keyword','keywords':{'required':[x]}}})

    def test_normalization_not_fuzzy_identity(self):
        self.assertEqual(normal_name('푸른 (정기) 적금'),normal_name('푸른정기적금'))
        self.assertFalse(name_matches({'name':'푸른적금'},{'target_name':'푸른플러스적금'}))
        self.assertFalse(name_matches({'name':'푸른적금','institution_name':'A은행'},{'target_name':'푸른적금','institution_name':'B은행'}))

    def test_catalogue_names_with_institution_prefix_and_legal_form(self):
        # The catalogue stores "주식회사 카카오뱅크" / "카카오뱅크 자유적금"; people say
        # "카카오뱅크 자유적금" or split it into institution + "자유적금".
        db={'target_name':'카카오뱅크 자유적금','institution_name':'주식회사 카카오뱅크'}
        for target in ({'name':'자유적금','institution_name':'카카오뱅크'},{'name':'카카오뱅크 자유적금'},
                       {'name':'카카오뱅크 자유적금','institution_name':'(주)카카오뱅크'}):
            with self.subTest(target=target):self.assertTrue(name_matches(target,db))
        self.assertFalse(name_matches({'name':'자유적금','institution_name':'토스뱅크'},db))
        self.assertFalse(name_matches({'name':'적금','institution_name':'카카오뱅크'},db))
        self.assertFalse(name_matches({'name':'자유','institution_name':'카카오뱅크'},db))

    def test_short_institution_prefix_matches_catalogue_institution(self):
        # P-026: "애큐온 청년플랜적금"은 애큐온저축은행의 "청년플랜적금"이다.
        db={'target_name':'청년플랜적금','institution_name':'애큐온저축은행'}
        self.assertTrue(name_matches({'name':'애큐온 청년플랜적금'},db))
        self.assertTrue(name_matches({'name':'카카오 자유적금'},{'target_name':'카카오뱅크 자유적금','institution_name':'주식회사 카카오뱅크'}))
        # 다른 기관 이름, 한 글자 줄임말, 상품명 일부만 같은 경우는 인정하지 않는다.
        self.assertFalse(name_matches({'name':'토스 청년플랜적금'},db))
        self.assertFalse(name_matches({'name':'애 청년플랜적금'},db))
        self.assertFalse(name_matches({'name':'애큐온 플랜적금'},db))
        self.assertFalse(name_matches({'name':'애큐온 청년플랜적금'},{'target_name':'청년플랜적금','institution_name':''}))

    def test_trailing_catalogue_note_may_be_left_out(self):
        # P-041: "애큐온 처음만난예금"은 애큐온저축은행의 "처음만난예금(모바일전용)"이다.
        db={'target_name':'처음만난예금(모바일전용)','institution_name':'애큐온저축은행'}
        self.assertTrue(name_matches({'name':'애큐온 처음만난예금'},db))
        self.assertTrue(name_matches({'name':'처음만난예금','institution_name':'애큐온저축은행'},db))
        self.assertTrue(name_matches({'name':'처음만난예금(모바일전용)'},db))
        self.assertFalse(name_matches({'name':'처음만난예금'},db,strict=True))
        # 사용자가 다른 괄호 표기를 말했거나, 괄호 앞 이름이 다르면 같은 상품이 아니다.
        self.assertFalse(name_matches({'name':'처음만난예금(영업점)'},db))
        self.assertFalse(name_matches({'name':'처음만난'},db))
        self.assertFalse(name_matches({'name':'다시만난예금','institution_name':'애큐온저축은행'},db))
        # 이름 중간의 괄호는 그대로 둔다("플러스회전식(6M)정기예금(영업점)" → "플러스회전식(6M)정기예금").
        mid={'target_name':'플러스회전식(6M)정기예금(영업점)','institution_name':'애큐온저축은행'}
        self.assertTrue(name_matches({'name':'플러스회전식(6M)정기예금'},mid))
        self.assertFalse(name_matches({'name':'플러스회전식'},mid))

    def test_identify_prefers_exact_name_over_note_stripped_name(self):
        from agent.node_agents.search.retrieval import Phase2Neo4jSearcher
        searcher=Phase2Neo4jSearcher.__new__(Phase2Neo4jSearcher)
        def identify(rows,name):
            searcher._run=lambda query,**params:[{'scanned':len(rows),'rows':rows}]
            found,status=searcher._identify('product',{'kind':'product_name','name':name,'institution_name':'애큐온저축은행'})
            return status,[r['id'] for r in found]
        inst='애큐온저축은행'
        three=[{'id':'up','name':'3-UP정기예금','institution_name':inst},{'id':'up-m','name':'3-UP정기예금(모바일)','institution_name':inst}]
        self.assertEqual(identify(three,'3-UP정기예금'),('matched',['up']))
        first=[{'id':'first','name':'처음만난예금(모바일전용)','institution_name':inst}]
        self.assertEqual(identify(first,'처음만난예금'),('matched',['first']))
        # 괄호 표기만 다른 두 상품(영업점용·모바일용)은 하나로 고르지 않는다.
        plus=[{'id':'branch','name':'플러스회전식정기예금(영업점)','institution_name':inst},{'id':'mobile','name':'플러스회전식정기예금(모바일)','institution_name':inst}]
        self.assertEqual(identify(plus,'플러스회전식정기예금')[0],'ambiguous')

    def test_identify_finds_split_target_in_catalogue_naming(self):
        from agent.node_agents.search.retrieval import Phase2Neo4jSearcher
        rows=[{'id':'kb-free','name':'카카오뱅크 자유적금','institution_name':'주식회사 카카오뱅크'}]
        seen={}
        searcher=Phase2Neo4jSearcher.__new__(Phase2Neo4jSearcher)
        searcher._run=lambda query,**params:(seen.update(params),[{'scanned':1,'rows':rows}])[1]
        found,status=searcher._identify('product',{'kind':'product_name','name':'자유적금','institution_name':'카카오뱅크'})
        self.assertEqual((status,[r['id'] for r in found]),('matched',['kb-free']))
        self.assertEqual(seen['institution'],'카카오뱅크')  # legal form dropped before the containment test

    def test_schema_product_no_semantic(self):
        for branch in search_schema('product')['anyOf']:
            self.assertNotIn('semantic_query',branch['properties'])

    def test_schema_discovery_branch(self):
        # Discovery (no named target) is a facts request without targets; the agent plans retrieval.
        branches=search_schema('policy')['anyOf']
        facts=[b for b in branches if b['properties']['mode']['enum']==['facts']]
        self.assertTrue(facts and all(b['required']==['mode'] and 'retrieval' not in b['properties'] for b in facts))

    def test_no_new_private_target_in_identify(self):
        with self.assertRaises(SearchSpecError):normalize_spec('product',{'mode':'facts','targets':[{'kind':'holding_id','id':'h1'}],'fact_fields':['annual_rate_pct'],'retrieval':{'purpose':'identify_reported_contract'}})


if __name__=='__main__':unittest.main()
