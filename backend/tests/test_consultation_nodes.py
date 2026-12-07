"""새 노드의 계약/실패 경계. 외부 API, LangGraph, Neo4j 없이 실행 가능."""
from copy import deepcopy
import unittest
from agent.node_agents.final_advice_agent.testing.fixtures import case,ReplayModel
from agent.node_agents.final_advice_agent.testing.fixtures import task, product, policy, state
from agent.node_agents.final_advice_agent.agent import run_final_advice
from agent.nodes.evidence import run_evidence
from agent.node_agents.reflection_agent.agent import run_reflection
from agent.guardrails.output_guard import validate_advice
from agent.shared.routing import general_route
from agent.nodes.renderer import render_response
from agent.nodes.post_delivery import after_delivery
from agent.workflow_input import run_stream,result_view


class ReviewModel:
    def __init__(self,changes=None): self.calls=0;self.context=None;self.changes=changes or {}
    def invoke(self,context,config=None):
        self.calls+=1;self.context=deepcopy(context)
        return {'reviews':[{'task_id':x['task_id'],'target_run_id':x['target_run_id'],'status':'passed','issues':[],**self.changes.get(x['task_id'],{})} for x in context['targets']]}


def reviewed(name,model=None):
    s=case(name);s['review_results']={};s['review_results'],_=run_evidence(s)
    s['review_results'],_=run_reflection(s,model=model or ReviewModel(),replay=lambda _:[])
    return s


def compose(s,general=False):
    capture=[]; r=run_final_advice(s,model=ReplayModel(),general=general,draft_sink=capture.append)
    s['final_advice']=r['final_advice']; return r,capture[0] if capture else None


class NodeTests(unittest.TestCase):
    def test_evidence_good_product_and_policy(self):
        s=case('mixed');s['review_results']={};reviews,counts=run_evidence(s)
        self.assertEqual(counts['passed'],3)
        self.assertEqual(reviews['policy']['evidence']['status'],'passed')
        self.assertNotIn('reflection',reviews['policy'])

    def test_current_run_only(self):
        s=case('candidate');s['agent_results']['product']['run_id']='old';r,_=run_evidence(s)
        self.assertEqual(r,{})

    def test_stale_review_replaced(self):
        s=case('candidate');s['review_results']['product']['target_run_id']='old';r,counts=run_evidence(s)
        self.assertEqual(r['product']['target_run_id'],'run_product');self.assertEqual(counts['reused'],0)

    def test_evidence_missing(self):
        s=case('candidate');s['review_results']={};s['agent_results']['product']['evidence_refs']=[];r,_=run_evidence(s)
        self.assertEqual(r['product']['evidence']['status'],'revise')

    def test_bad_rate_reference(self):
        s=case('candidate');s['review_results']={};s['agent_results']['product']['data']['candidates'][0]['key_attributes']['rate_options'][0]['base_rate']['evidence_ref']='missing';r,_=run_evidence(s)
        self.assertEqual(r['product']['evidence']['status'],'revise')

    def test_candidate_eligibility_conditional_is_allowed(self):
        s=case('candidate');s['review_results']={};r,_=run_evidence(s)
        self.assertEqual(r['product']['evidence']['status'],'passed')

    def test_candidate_eligibility_false_pass_rejected(self):
        s=case('candidate');s['review_results']={};s['agent_results']['product']['data']['candidates'][0]['eligibility']['status']='eligible';r,_=run_evidence(s)
        self.assertEqual(r['product']['evidence']['status'],'revise')

    def test_no_match_is_not_failure(self):
        # A draft is still produced; coverage is partial for an empty search (phase3).
        s=reviewed('no_match');r,d=compose(s);self.assertEqual(r['status'],'partial');self.assertTrue(d)

    def test_bad_fund_metric(self):
        s=case('scenario');s['review_results']={};s['agent_results']['keep']['data']['metrics'][0]['value']=1;r,_=run_evidence(s)
        self.assertEqual(r['keep']['evidence']['status'],'revise')

    def test_bad_fund_unit(self):
        s=case('scenario');s['review_results']={};s['agent_results']['keep']['data']['metrics'][0]['unit']='%';r,_=run_evidence(s)
        self.assertEqual(r['keep']['evidence']['status'],'revise')

    def test_fund_value_kind_tamper(self):
        s=case('scenario');s['review_results']={};s['agent_results']['keep']['data']['metrics'][0]['value_kind']='actual';r,_=run_evidence(s)
        self.assertEqual(r['keep']['evidence']['status'],'revise')

    def test_fund_provenance_unknown_candidate(self):
        s=case('mixed');s['review_results']={};out=s['agent_results']['fund']['data'];r=out['calculations'][0];p={'candidate_ref':'product/run_old/wrong'};r['provenance']=[p];out['calculation_evidence'][r['evidence_ref']]['provenance']=[p]
        rev,_=run_evidence(s);self.assertEqual(rev['fund']['evidence']['status'],'revise')

    def test_reflection_one_batched_call(self):
        # Only Fund work is a semantic target; its upstream searches are context.
        model=ReviewModel();s=reviewed('mixed',model);self.assertEqual(model.calls,1)
        self.assertEqual([t['task_id'] for t in model.context['targets']],['fund'])
        self.assertEqual({r['task_id'] for r in model.context['results']},{'product','policy','fund'})
        self.assertNotIn('schedule',str(model.context));self.assertNotIn('financial_profile',model.context)
        self.assertTrue(all(r['reflection']['status']=='passed' for r in s['review_results'].values()))

    def test_search_only_compare_needs_no_semantic_model(self):
        class Unavailable:
            def invoke(self,*args,**kwargs):raise AssertionError('search results are reviewed by Search and Evidence')
        s=reviewed('candidate',Unavailable())
        self.assertEqual(s['review_results']['product']['reflection']['status'],'passed')

    def test_independent_product_and_policy_do_not_block_on_joint_model(self):
        product_task=task('product','product')
        policy_task=task('policy','policy')
        s=state('적금과 주거 정책을 알려줘.',[product_task,policy_task],
                [product(product_task),policy(policy_task)])
        s['review_results']={}
        s['review_results'],_=run_evidence(s)
        class Unavailable:
            def invoke(self,*args,**kwargs):
                raise AssertionError('independent searches need no joint model')
        reviews,stats=run_reflection(s,model=Unavailable())
        self.assertEqual(stats['model_calls'],0)
        self.assertEqual(reviews['product']['reflection']['status'],'passed')
        self.assertEqual(reviews['policy']['reflection']['status'],'passed')
        s['review_results']=reviews
        advice=run_final_advice(s,model=ReplayModel())
        self.assertIn(advice['status'],{'draft_ready','partial'})
        self.assertIsNotNone(advice['final_advice'])

    def test_reflection_bad_replay(self):
        s=case('scenario');s['review_results']={};s['review_results'],_=run_evidence(s);m=ReviewModel();r,stats=run_reflection(s,model=m,replay=lambda _:['재현 실패'])
        self.assertEqual(stats['revise'],2);self.assertEqual(m.calls,0)

    def test_reflection_wrong_run_rejected(self):
        # A verdict for another run is ignored; only that target stays unchecked.
        m=ReviewModel({'keep':{'target_run_id':'other'}});s=reviewed('scenario',m)
        self.assertEqual(s['review_results']['keep']['reflection']['status'],'needs_check')
        self.assertEqual(s['review_results']['switch']['reflection']['status'],'passed')

    def test_reflection_missing_target_is_isolated(self):
        class Omit(ReviewModel):
            def invoke(self,context,config=None):
                out=super().invoke(context,config);out['reviews']=[r for r in out['reviews'] if r['task_id']!='switch'];return out
        s=reviewed('scenario',Omit())
        self.assertEqual(s['review_results']['keep']['reflection']['status'],'passed')
        self.assertEqual(s['review_results']['switch']['reflection']['status'],'needs_check')

    def test_reflection_repairs_malformed_response_once(self):
        class Malformed(ReviewModel):
            def invoke(self,context,config=None):
                out=super().invoke(context,config);return {'bad':True} if self.calls==1 else out
        m=Malformed();s=reviewed('scenario',m)
        self.assertEqual(m.calls,2)
        self.assertTrue(all(r['reflection']['status']=='passed' for r in s['review_results'].values()))

    def test_reflection_semantic_failure(self):
        class Fail:
            def __init__(self):self.calls=0
            def invoke(self,*args,**kwargs):self.calls+=1;raise RuntimeError('private details')
        m=Fail();s=reviewed('mixed',m);self.assertEqual(m.calls,1)
        self.assertNotIn('private details',str(s['review_results']))
        self.assertEqual(s['review_results']['fund']['reflection']['status'],'needs_check')
        # Verified search evidence survives a semantic review outage.
        self.assertEqual(s['review_results']['product']['reflection']['status'],'passed')
        r,_=compose(s);self.assertEqual(r['status'],'partial')
        self.assertIn('product',r['diagnostics']['accepted_task_ids']);self.assertNotIn('fund',r['diagnostics']['accepted_task_ids'])

    def test_reflection_dependency_rejection(self):
        # A search rejected by Evidence blocks its Fund consumer without a semantic call.
        s=case('mixed');s['review_results']={};s['agent_results']['product']['evidence_refs']=[]
        s['review_results'],_=run_evidence(s);m=ReviewModel()
        s['review_results'],_=run_reflection(s,model=m,replay=lambda _:[])
        self.assertEqual(s['review_results']['product']['evidence']['status'],'revise')
        self.assertEqual(s['review_results']['fund']['reflection']['status'],'needs_check');self.assertEqual(m.calls,0)

    def test_reflection_reuse_unchanged_run(self):
        m=ReviewModel();s=reviewed('fund',m);r,stats=run_reflection(s,model=m,replay=lambda _:[])
        self.assertEqual(m.calls,1);self.assertEqual(stats['reused'],1)

    def test_projection_horizon(self):
        s=case('scenario');s['review_results']={};s['scenario_state']['scenarios'][0]['assumptions']['horizon_months']=24;s['review_results'],_=run_evidence(s);r,_=run_reflection(s,model=ReviewModel(),replay=lambda _:[])
        self.assertEqual(r['keep']['reflection']['status'],'revise')

    def test_guard_valid_candidate_and_cards(self):
        s=reviewed('candidate');r,d=compose(s);a,issues=validate_advice(s,d);self.assertEqual(issues,[]);self.assertEqual(a['validation'],'passed');s['final_advice']=a
        view=render_response(s);self.assertEqual(len(view['candidate_cards']),2);self.assertEqual(view['candidate_cards'][0]['official_url'],'https://example.invalid/fixture')

    def test_guard_tampered_text(self):
        s=reviewed('candidate');r,d=compose(s);s['final_advice']['sections'][0]['body']+='999999원';a,issues=validate_advice(s,d);self.assertIsNone(a);self.assertIn('FINAL_ADVICE_SOURCE_MISMATCH',issues)

    def test_guard_stale_review(self):
        s=reviewed('candidate');r,d=compose(s);s['review_results']['product']['reflection']['status']='revise';a,_=validate_advice(s,d);self.assertIsNone(a)

    def test_guard_no_capture(self):
        s=reviewed('candidate');r,d=compose(s);a,_=validate_advice(s,None);self.assertIsNone(a)

    def test_renderer_never_exposes_pending(self):
        s=reviewed('candidate');compose(s)
        with self.assertRaises(ValueError):render_response(s)

    def test_dashboard_original_points(self):
        s=reviewed('scenario');r,d=compose(s);s['final_advice'],_=validate_advice(s,d);view=render_response(s)
        self.assertEqual(len(view['dashboard']['series']),2);self.assertFalse(view['dashboard']['warnings'])
        for item in view['dashboard']['series']:
            tid=item['ref']['source_task_id']; self.assertEqual(item['points'],s['agent_results'][tid]['data']['calculations'][0]['data']['schedule'])
        self.assertEqual(view['comparisons'][0]['status'],'comparable_metrics')

    def test_general_route_requires_explicit_intent(self):
        s=case('general');self.assertFalse(general_route(s));s['intent']={'purpose':'개념 설명','operation':'explain','profile_update_status':'not_needed'};self.assertTrue(general_route(s))
        r,d=compose(s,True);s['final_advice'],_=validate_advice(s,d,general=True);self.assertTrue(render_response(s,general=True)['answer'])

    def test_general_cannot_bypass_failed_work(self):
        s=case('candidate');s['intent'].update(operation='explain',analysis_mode=None);self.assertFalse(general_route(s))

    def test_general_pending_approval(self):
        s=case('general');s['intent']={'purpose':'설명','operation':'explain','profile_update_status':'waiting'};self.assertFalse(general_route(s))

    def test_postdelivery_no_write_before_delivery(self):
        s=reviewed('candidate');called=[];p,r=after_delivery(s,snapshot_writer=called.append);self.assertFalse(called);self.assertEqual(p,{})

    def test_postdelivery_reference_only_on_save(self):
        s=reviewed('candidate');r,d=compose(s);s['final_advice'],_=validate_advice(s,d);s['workflow_report']={'status':'completed'}
        p,report=after_delivery(s,delivered=True,snapshot_writer=lambda x:{'status':'saved','advice_ref':x['advice_ref']})
        self.assertEqual(p['memory']['last_advice_ref'],s['final_advice']['advice_id']);self.assertEqual(report['snapshot'],'saved')

    def test_terminal_one_stream(self):
        class Fixture:
            calls=0
            def stream(self,state,**kwargs):
                self.calls+=1;yield {'ns':(),'type':'updates','data':{'evidence':{'workflow_report':{'evidence':{'passed':1}}}}};yield {'ns':(),'type':'values','data':{'workflow_report':{'status':'completed'},'phase':'completed'}}
        g=Fixture();logs=[];s=run_stream(g,{},emit=logs.append);self.assertEqual(g.calls,1);self.assertIn('[NODE] evidence',logs);self.assertEqual(s['phase'],'completed')

    def test_summary_does_not_include_profile(self):
        view=result_view({'financial_profile':{'private':1},'messages':['private'],'workflow_report':{}},0,langfuse_enabled=False);self.assertNotIn('financial_profile',view);self.assertNotIn('messages',view)

    def test_original_state_unchanged_by_review(self):
        s=case('mixed');s['review_results']={};copy=deepcopy(s);run_evidence(s);self.assertEqual(s,copy)


if __name__=='__main__':unittest.main()
