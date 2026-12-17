"""Offline tests of historical identity projection and locked recipe binding."""
from types import SimpleNamespace
import unittest

from agent.supervisor.context.continuity.historical import (
    KEYS, latest_strategy, project_reference_targets, validate_reference_targets,
)
from agent.supervisor.engine.execution.historical_runtime import (
    historical_targets, history_tasks, prepare_bindings, promote_recall, new_discovery,
)
from agent.supervisor.engine.execution.recipe_runtime import blueprint_facts, validate_recipe_plan
from agent.supervisor.engine.semantic_contracts import ContractError, Route, Selection, Turn
from agent.supervisor.planning.semantic.catalog import from_native
from agent.supervisor.planning.semantic.composer import compose
from agent.supervisor.planning.tasks.commands import validate
from agent.supervisor.planning.tasks.compiler import compile_template
from agent.supervisor.planning.adaptive import adapt_draft
from agent.supervisor.context.profile.profile_contract import prepare_request, decode_response
from agent.supervisor.testing.regression.test_profile_prepare_contract import Validator, response


def item(cid='product:old1', name='테스트 자유적금', category='savings', agent='product'):
    return {'candidate_id':cid,'name':name,'institution_name':'테스트은행',
            'agent':agent,'category':category,'eligibility_status':'eligible',
            'availability':'active','evidence_refs':['verified-old'],
            'as_of':'2025-01-01','summary_reason':'old','annual_rate_pct':99}


def memory(*items, source='advice-old', date='2026-01-01T01:00:00+00:00'):
    return {'memory_type':'recommendation','source_ref':source,
            'metadata':{'event_at':date,'recommendations':list(items)},
            'content':'금리 99%, 이전 상담에만 해당'}


def select(ref='지난번 추천한 적금', tid='product_lookup', q=None, records=None, info=None, optout=''):
    q=q or ref+' 알려줘'
    c=Selection(tid,q,tid,reference=ref,info=info,memory_policy='required')
    route=Route('template',(c,),memory_opt_out=optout)
    req=compose(Turn('new-consult','new-turn',q),route,from_native())
    spec=req['memory']['scopes'][0]
    records=[memory(item())] if records is None else records
    targets=project_reference_targets(ref,latest_strategy(ref),records)
    row={'scope':c.scope,'retrieval_status':'found','reference_status':'resolved' if targets else 'unresolved',
         'reference_summary':'과거 대상 확인' if targets else '',
         'items':[{'source_ref':r['source_ref'],'memory_type':'recommendation','content':'old rate 99',
                   'usage':'reference_only','origin':'memory'} for r in records], 'reference_targets':targets}
    return SimpleNamespace(route=route,request=req,prepared_context={'memory':{c.scope:row}},scenario_template=None,template_context=None),spec,row


class HistoricalReferenceTests(unittest.TestCase):
    def test_latest_category_and_identity_only(self):
        ref='지난번 추천한 적금'
        records=[memory(item(),date='2025-01-01T01:00:00+00:00'),
                 memory(item('product:newer'),source='newer'),
                 memory(item('policy:p','청년 지원정책','youth_policy','policy'),date='2026-02-01T01:00:00+00:00')]
        rows=project_reference_targets(ref,latest_strategy(ref),records)
        self.assertEqual([x['candidate_id'] for x in rows],['product:newer'])
        self.assertEqual(set(rows[0]),KEYS)
        self.assertNotIn('99',str(rows))

    def test_named_reference_unique_identity(self):
        records=[memory(item()),memory(item(),source='other')]
        self.assertEqual(len(project_reference_targets('예전 테스트 자유적금',{},records)),1)
        records.append(memory(item('product:different'),source='ambiguous'))
        self.assertEqual(project_reference_targets('예전 테스트 자유적금',{},records),[])

    def test_latest_tied_and_malformed_fail_closed(self):
        ref='지난번 적금'; strategy=latest_strategy(ref)
        self.assertEqual(project_reference_targets(ref,strategy,[memory(item()),memory(item('product:2'))]),[])
        broken=item('product:bad');broken['evidence_refs']=[]
        self.assertEqual(project_reference_targets(ref,strategy,[memory(item(),date='2025-01-01T01:00:00+00:00'),memory(broken)]),[])

    def test_unsupported_date_and_ordinal(self):
        for ref in ('지난주 테스트 자유적금','지난번 첫번째 테스트 자유적금','지난번 테스트 자유적금 말고'):
            self.assertEqual(project_reference_targets(ref,latest_strategy(ref),[memory(item())]),[])

    def test_no_legacy_summary_as_target(self):
        s,_,row=select();row.pop('reference_targets')
        self.assertEqual(historical_targets(s),{})

    def test_wrong_provenance_rejected(self):
        s,spec,row=select();row['reference_targets'][0]['source_ref']='other'
        with self.assertRaises(ContractError):validate_reference_targets(row,spec)

    def test_opt_out_and_wrong_category(self):
        _,spec,row=select()
        with self.assertRaises(ContractError):validate_reference_targets(row,{**spec,'allow_long_term':False})
        with self.assertRaises(ContractError):validate_reference_targets(row,{**spec,'reference':'지난번 추천한 예금'})

    def test_wire_opt_in_and_decode(self):
        s,_,row=select()
        wire=prepare_request(s.request)
        self.assertTrue(wire['memory_scopes'][0]['include_reference_targets'])
        ctx=decode_response(s.request,response(s.request,memory_context=[row]),Validator())
        self.assertEqual(ctx['memory'][row['scope']]['reference_targets'],row['reference_targets'])

    def test_stable_id_lookup_without_old_amounts(self):
        s,_,_=select(); c=s.route.selections[0]
        tasks=history_tasks(c,historical_targets(s)[c.scope]);validate(tasks,[])
        self.assertEqual(tasks[0]['search_spec']['targets'],[{'kind':'product_id','id':'product:old1'}])
        self.assertEqual(tasks[0]['search_spec']['mode'],'facts')
        self.assertNotIn('99',str(tasks))

    def test_policy_domain_and_mismatch(self):
        records=[memory(item('policy:p','청년 지원정책','youth_policy','policy'))]
        s,_,_=select(ref='지난번 정책',tid='policy_lookup',records=records)
        c=s.route.selections[0];tasks=history_tasks(c,historical_targets(s)[c.scope]);validate(tasks,[])
        self.assertEqual(tasks[0]['search_spec']['targets'],[{'kind':'policy_id','id':'policy:p'}])
        s,_,_=select(ref='지난번 정책',tid='product_lookup',records=records)
        self.assertEqual(historical_targets(s),{})

    def test_ambiguous_single_calculation(self):
        s,_,_=select(tid='product_based_calculation',records=[memory(item(),item('product:2','다른 자유적금'))])
        self.assertEqual(historical_targets(s),{})

    def test_calculation_preserves_recipe(self):
        s,_,_=select(tid='product_based_calculation',q='지난번 추천한 적금의 예상 만기액 계산')
        c=s.route.selections[0];self.assertTrue(prepare_bindings(s))
        facts=blueprint_facts(c,s)
        draft=compile_template(c.template_id,c.quote,facts)
        p=adapt_draft(c.template_id,draft,facts,quote=c.quote)
        validate_recipe_plan(s,list(p.tasks))
        self.assertTrue(any(t['agent']=='fund' and t['depends_on'] for t in p.tasks))
        self.assertTrue(any({'kind':'product_id','id':'product:old1'} in t.get('search_spec',{}).get('targets',[]) for t in p.tasks))

    def test_named_comparison_keeps_history_and_current_separate(self):
        s,_,_=select(tid='info_compare',q='지난번 추천한 적금과 현재 다른은행 자유적금 비교',
                     info={'targets':[{'domain':'product','name':'다른은행 자유적금'}]})
        c=s.route.selections[0];tasks=history_tasks(c,historical_targets(s)[c.scope],include_named=True)
        validate(tasks,[])
        self.assertEqual(len(tasks),2)
        self.assertEqual(tasks[0]['search_spec']['targets'][0]['kind'],'product_id')
        self.assertEqual(tasks[1]['search_spec']['targets'][0]['kind'],'product_name')

    def test_new_recommendation_compares_current_recipe_and_historical_facts(self):
        s,_,_=select(tid='saving_recommendation',q='지난번 추천한 적금과 지금 새로 추천하는 적금 비교, 월 50만원 2년')
        c=s.route.selections[0];self.assertTrue(new_discovery(c))
        facts={'monthly_contribution_krw':{'value':500000},'term_months':{'value':24}}
        p=adapt_draft(c.template_id,compile_template(c.template_id,c.quote,facts),facts,quote=c.quote)
        tasks=list(p.tasks)+history_tasks(c,historical_targets(s)[c.scope]);validate(tasks,[])
        self.assertEqual(sum(t.get('search_spec',{}).get('mode')=='recommendations' for t in tasks),1)
        self.assertEqual(sum(t.get('search_spec',{}).get('mode')=='facts' for t in tasks),1)

    def test_promote_only_simple_recall(self):
        r=Route('resolve_reference',reference='지난번 추천한 적금')
        self.assertEqual(promote_recall(r,'지난번 추천한 적금 알려줘').selections[0].template_id,'product_lookup')
        self.assertEqual(promote_recall(r,'지난번 추천한 적금과 새 상품 비교').kind,'resolve_reference')


if __name__=='__main__':unittest.main()
