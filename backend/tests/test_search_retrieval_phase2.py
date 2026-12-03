"""Read-only search routing and fact cache tests. Live driver is never called."""
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from copy import deepcopy
from agent.node_agents.search import retrieval_phase2 as r
from agent.node_agents.search.validation import filter_and_order, validate_facts
from agent.node_agents.search.retrieval_stability import policy_priority
from agent.search_spec import normalize_spec


def request(target=None,fields=None):
    spec={'mode':'facts','targets':[target or {'kind':'product_name','name':'푸른적금'}],'fact_fields':fields or ['product_name']}
    return {'domain':'product','objective':'identity','user_query':'','profile_view':{},'as_of':'2026-12-03','limit':0,'search_spec':normalize_spec('product',spec),'search_criteria':{},'fact_limit':{'max_targets':10,'max_records':30}}


def fact(pid='p1',name='푸른 적금',field='product_name',value=None):
    return {'fact_id':f'product_id:{pid}:{field}','entity_ref':{'kind':'product_id','id':pid},'field':field,'status':'verified','value':name if value is None else value,'source_kind':'catalog','evidence_ref':'neo4j:FinancialProduct:'+pid+'#'+field,'target_name':name,'institution_name':'푸른은행'}


class SearchRetrievalTests(unittest.TestCase):
    def test_rrf_identity_dedup(self):self.assertEqual(r.fuse_rankings(['a','b','a'],['b','c']),['b','a','c'])

    def test_region_scope_from_book(self):
        terms,codes,national=r.region_terms(['전남 영암군'],{'regions':{'a':{'sido':'전남','sigungu':'영암군'},'b':{'sido':'전남','sigungu':'목포시'}},'nationwide_codes':['n']})
        self.assertIn('영암군',terms);self.assertEqual(codes,['a']);self.assertEqual(national,['n'])

    def test_region_does_not_guess_numeric_codes(self):self.assertEqual(r.region_terms(['영암군'],None)[1:],([],[]))

    def test_normalized_identity_single_match(self):
        s=r.Phase2Neo4jSearcher(None)
        with patch.object(s,'_run',return_value=[{'scanned':30,'rows':[{'id':'p1','name':'푸른 적금'}]}]):
            candidates,status=s._identify('product',{'name':'푸른적금'})
        self.assertEqual(status,'matched');self.assertEqual(candidates[0]['id'],'p1')

    def test_ambiguous_name(self):
        s=r.Phase2Neo4jSearcher(None)
        with patch.object(s,'_run',return_value=[{'scanned':30,'rows':[{'id':'p1','name':'푸른 적금'},{'id':'p2','name':'푸른적금'}]}]):
            self.assertEqual(s._identify('product',{'name':'푸른적금'})[1],'ambiguous')

    def test_capped_scan_no_auto_match(self):
        s=r.Phase2Neo4jSearcher(None)
        with patch.object(s,'_run',return_value=[{'scanned':r.SCAN_CAP,'rows':[{'id':'p1','name':'푸른 적금'}]}]):
            self.assertEqual(s._identify('product',{'name':'푸른적금'})[1],'unavailable')

    def test_short_lookup_does_not_verify_contract(self):
        s=lambda req:{'hits':[],'facts':[fact()],'outcome':'found','warnings':[]}
        out=r.lookup_contract_reference('product',{'kind':'product_name','name':'푸른적금'},[],searcher=s)
        self.assertEqual(out['status'],'matched');self.assertEqual(out['source_kind'],'public_catalog_only');self.assertEqual(out['entity_ref']['id'],'p1')
        with self.assertRaises(ValueError):r.lookup_contract_reference('product',{'kind':'product_name','name':'푸른적금'},['annual_rate_pct'],searcher=s)

    def test_short_lookup_multiple_ids_not_linked(self):
        s=lambda req:{'hits':[],'facts':[fact(),fact('p2')],'outcome':'found','warnings':[]}
        out=r.lookup_contract_reference('product',{'kind':'product_name','name':'푸른적금'},[],searcher=s)
        self.assertEqual(out['status'],'ambiguous');self.assertEqual(out['facts'],[])

    def test_short_lookup_error(self):
        def fail(req):raise RuntimeError('private error')
        out=r.lookup_contract_reference('product',{'kind':'product_name','name':'푸른적금'},[],searcher=fail)
        self.assertEqual(out['status'],'unavailable');self.assertNotIn('private error',str(out))

    def test_public_cache_scope(self):
        a=request();b=deepcopy(a);b['search_spec']['retrieval']={'strategy':'auto','purpose':'identify_reported_contract','temporal_scope':'include_expired'}
        self.assertEqual(r._request_key(a),r._request_key(b))
        b['as_of']='2026-12-04';self.assertNotEqual(r._request_key(a),r._request_key(b))
        private=request({'kind':'holding_id','id':'h1'},['annual_rate_pct']);self.assertIsNone(r._request_key(private))

    def test_public_cache_isolated_by_budget(self):
        class Budget:pass
        a,b=Budget(),Budget();key=r._request_key(request());value={'facts':[fact()]}
        with patch.object(r,'_budget',return_value=a):
            r._cache_put(key,value);x=r._cache_get(key);x['facts'].clear();self.assertEqual(len(r._cache_get(key)['facts']),1)
        with patch.object(r,'_budget',return_value=b):self.assertIsNone(r._cache_get(key))

    def test_validated_public_source(self):
        s=request()['search_spec'];self.assertEqual(validate_facts([fact()],s,{},'product')[0]['entity_ref']['id'],'p1')
        forged={**fact(),'source_kind':'policy_record'}
        with self.assertRaises(ValueError):validate_facts([forged],s,{},'product')

    def test_discovery_does_not_exclude_expired(self):
        hit={'category':'youth_policy','source_id':'a','key_attributes':{'benefits':[]},'availability':'expired','eligibility':{'status':'ineligible'}}
        s=normalize_spec('policy',{'mode':'facts','fact_fields':['policy_name'],'retrieval':{'strategy':'keyword','keywords':{'required':['응시료']}}})
        self.assertEqual(len(filter_and_order([hit],s,'policy')[0]),1)
        s['retrieval']['temporal_scope']='current';self.assertEqual(filter_and_order([hit],s,'policy')[0],[])

    def test_target_region_rank_not_residence(self):
        def h(pid,rank,target,residence):return {'source_id':pid,'key_attributes':{'benefits':[],'retrieval_rank':rank,'retrieval_target_area':target,'region_match':{'status':residence}}}
        self.assertLess(policy_priority(h('local',2,'graph_local','different_area'),{}),policy_priority(h('national',0,'graph_nationwide','matched_area'),{}))

    def test_exact_id_no_name_fallback(self):
        s=r.Phase2Neo4jSearcher(None);req=request({'kind':'product_id','id':'p1'})
        with patch.object(r.base.Neo4jSearcher,'_facts',return_value=([fact()],False,[])) as base_facts,patch.object(s,'_identify') as identify:
            self.assertEqual(s._facts(req)[0],[fact()]);base_facts.assert_called_once();identify.assert_not_called()

    def test_name_fallback_revalidates_identity(self):
        s=r.Phase2Neo4jSearcher(None);req=request()
        with patch.object(r.base.Neo4jSearcher,'_facts',side_effect=[([],True,['FACT_TARGET_MISSING_OR_AMBIGUOUS']),([fact()],False,[])]) as base_facts,patch.object(s,'_identify',return_value=([{'id':'p1','name':'푸른 적금'}],'matched')):
            out=s._facts(req);self.assertEqual(out[0],[fact()]);self.assertIn('FACT_TARGET_NORMALIZED_MATCH',out[2]);self.assertEqual(base_facts.call_count,2)

    def test_product_default_no_extra_channel(self):
        s=r.Phase2Neo4jSearcher(None)
        req={'search_spec':{'mode':'recommendations','product_types':['savings']}}
        with patch.object(r.base.Neo4jSearcher,'_products',return_value=([],False,False,[])) as original,patch.object(s,'_lexical_rows') as lexical:
            s._products(req);original.assert_called_once_with(req);lexical.assert_not_called()


if __name__=='__main__':unittest.main()
