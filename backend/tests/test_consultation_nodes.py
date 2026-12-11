"""새 노드의 계약/실패 경계. 외부 API, LangGraph, Neo4j 없이 실행 가능."""
from copy import deepcopy
import unittest
from agent.node_agents.final_advice_agent.testing.fixtures import case,ReplayModel
from agent.node_agents.final_advice_agent.testing.fixtures import task, product, policy, state
from agent.node_agents.final_advice_agent.agent import run_final_advice
from agent.nodes.review_common import run_acceptance
# Acceptance is deterministic; no separate review model is used.
from agent.nodes.output_guard import validate_advice
from agent.graph.control import general_route
from agent.nodes.renderer import render_response
from agent.nodes.post_delivery import after_delivery
from agent.graph.cli import run_stream,result_view


def accept(state, *, replay=None):
    # Synthetic Final Advice fixtures do not contain the full real Fund output.
    # Isolate replay here; actual tool replay is covered by workflow/Fund tests.
    return run_acceptance(state, replay=replay if replay is not None else lambda _: [])


def reviewed(name):
    s=case(name);s['review_results']={}
    s['review_results'],_=accept(s)
    return s


def compose(s,general=False):
    capture=[]; r=run_final_advice(s,model=ReplayModel(),general=general,draft_sink=capture.append)
    s['final_advice']=r['final_advice']; return r,capture[0] if capture else None


class NodeTests(unittest.TestCase):
    def test_evidence_good_product_and_policy(self):
        s=case('mixed');s['review_results']={};reviews,counts=accept(s)
        self.assertEqual(counts['passed'],3)
        self.assertEqual(reviews['policy']['acceptance']['status'],'passed')
        self.assertEqual(set(reviews['policy']),{'target_run_id','acceptance'})

    def test_current_run_only(self):
        s=case('candidate');s['agent_results']['product']['run_id']='old';r,_=accept(s)
        self.assertEqual(r,{})

    def test_stale_review_replaced(self):
        s=case('candidate');s['review_results']['product']['target_run_id']='old';r,counts=accept(s)
        self.assertEqual(r['product']['target_run_id'],'run_product');self.assertEqual(counts['reused'],0)

    def test_evidence_missing(self):
        s=case('candidate');s['review_results']={};s['agent_results']['product']['evidence_refs']=[];r,_=accept(s)
        self.assertEqual(r['product']['acceptance']['status'],'revise')

    def test_bad_rate_reference(self):
        s=case('candidate');s['review_results']={};s['agent_results']['product']['data']['candidates'][0]['key_attributes']['rate_options'][0]['base_rate']['evidence_ref']='missing';r,_=accept(s)
        self.assertEqual(r['product']['acceptance']['status'],'revise')

    def test_candidate_eligibility_conditional_is_allowed(self):
        s=case('candidate');s['review_results']={};r,_=accept(s)
        self.assertEqual(r['product']['acceptance']['status'],'passed')

    def test_candidate_eligibility_false_pass_rejected(self):
        s=case('candidate');s['review_results']={};s['agent_results']['product']['data']['candidates'][0]['eligibility']['status']='eligible';r,_=accept(s)
        self.assertEqual(r['product']['acceptance']['status'],'revise')

    def test_no_match_is_not_failure(self):
        # A draft is still produced; coverage is partial for an empty search (phase3).
        s=reviewed('no_match');r,d=compose(s);self.assertEqual(r['status'],'partial');self.assertTrue(d)

    def test_bad_fund_metric(self):
        s=case('scenario');s['review_results']={};s['agent_results']['keep']['data']['metrics'][0]['value']=1;r,_=accept(s)
        self.assertEqual(r['keep']['acceptance']['status'],'revise')

    def test_bad_fund_unit(self):
        s=case('scenario');s['review_results']={};s['agent_results']['keep']['data']['metrics'][0]['unit']='%';r,_=accept(s)
        self.assertEqual(r['keep']['acceptance']['status'],'revise')

    def test_fund_value_kind_tamper(self):
        s=case('scenario');s['review_results']={};s['agent_results']['keep']['data']['metrics'][0]['value_kind']='actual';r,_=accept(s)
        self.assertEqual(r['keep']['acceptance']['status'],'revise')

    def test_fund_provenance_unknown_candidate(self):
        s=case('mixed');s['review_results']={};out=s['agent_results']['fund']['data'];r=out['calculations'][0];p={'candidate_ref':'product/run_old/wrong'};r['provenance']=[p];out['calculation_evidence'][r['evidence_ref']]['provenance']=[p]
        rev,_=accept(s);self.assertEqual(rev['fund']['acceptance']['status'],'revise')

    def test_acceptance_mixed_tasks_replay_only_fund(self):
        s=case('mixed');s['review_results']={};calls=[]
        r,stats=accept(s,replay=lambda out: calls.append(out['task_id']) or [])
        self.assertEqual(calls,['fund'])
        self.assertEqual(stats['passed'],3)
        self.assertEqual(set(r),{'product','policy','fund'})
        self.assertTrue(all(v['acceptance']['status']=='passed' for v in r.values()))
        self.assertTrue(all(set(v)=={'target_run_id','acceptance'} for v in r.values()))

    def test_search_only_acceptance_never_replays_fund(self):
        def unexpected(_):
            self.fail('Search-only result must not replay Fund')
        s=case('candidate');s['review_results']={}
        r,stats=accept(s,replay=unexpected)
        self.assertEqual(stats['passed'],1)
        self.assertEqual(r['product']['acceptance']['status'],'passed')

    def test_independent_product_and_policy_need_no_fund_replay(self):
        product_task=task('product','product');policy_task=task('policy','policy')
        s=state('적금과 주거 정책을 알려줘.',[product_task,policy_task],
                [product(product_task),policy(policy_task)])
        s['review_results']={}
        def unexpected(_):
            self.fail('Independent searches must not replay Fund')
        r,stats=accept(s,replay=unexpected)
        self.assertEqual(stats['passed'],2)
        self.assertEqual(r['product']['acceptance']['status'],'passed')
        self.assertEqual(r['policy']['acceptance']['status'],'passed')
        s['review_results']=r
        advice=run_final_advice(s,model=ReplayModel())
        self.assertIn(advice['status'],{'draft_ready','partial'})
        self.assertIsNotNone(advice['final_advice'])

    def test_acceptance_rejects_failed_replay(self):
        s=case('scenario');s['review_results']={};calls=[]
        def fail(out):
            calls.append(out['task_id']);return ['재현 실패']
        r,stats=accept(s,replay=fail)
        self.assertEqual(stats['revise'],2)
        self.assertEqual(set(calls),{'keep','switch'})
        self.assertTrue(all(v['acceptance']['status']=='revise' for v in r.values()))

    def test_acceptance_does_not_reuse_legacy_review(self):
        s=case('candidate')
        s['review_results']={'product':{'target_run_id':'run_product',
            'evidence':{'status':'passed','issues':[]},'reflection':{'status':'passed','issues':[]}}}
        s['agent_results']['product']['evidence_refs']=[]
        r,stats=accept(s)
        self.assertEqual(stats['reused'],0)
        self.assertEqual(r['product']['acceptance']['status'],'revise')

    def test_acceptance_missing_result_is_isolated(self):
        s=case('scenario');s['review_results']={};s['agent_results'].pop('switch')
        r,stats=accept(s)
        self.assertEqual(r['keep']['acceptance']['status'],'passed')
        self.assertNotIn('switch',r)
        self.assertEqual(stats['passed'],1)


    def test_replay_failure_preserves_independent_searches(self):
        s=case('mixed');s['review_results']={}
        s['review_results'],stats=accept(s,replay=lambda _: ['재현 실패'])
        self.assertEqual(stats['revise'],1)
        self.assertEqual(s['review_results']['fund']['acceptance']['status'],'revise')
        self.assertEqual(s['review_results']['product']['acceptance']['status'],'passed')
        self.assertEqual(s['review_results']['policy']['acceptance']['status'],'passed')
        r,_=compose(s);self.assertEqual(r['status'],'partial')
        self.assertIn('product',r['diagnostics']['accepted_task_ids'])
        self.assertNotIn('fund',r['diagnostics']['accepted_task_ids'])

    def test_acceptance_dependency_rejection(self):
        s=case('mixed');s['review_results']={};s['agent_results']['product']['evidence_refs']=[]
        def unexpected(_):
            self.fail('Rejected upstream must block dependent Fund replay')
        r,stats=accept(s,replay=unexpected)
        self.assertEqual(r['product']['acceptance']['status'],'revise')
        self.assertEqual(r['fund']['acceptance']['status'],'needs_check')
        self.assertEqual(r['policy']['acceptance']['status'],'passed')
        self.assertEqual(stats['needs_check'],1)

    def test_acceptance_reuse_unchanged_run(self):
        s=case('fund');s['review_results']={};calls=[]
        replay=lambda out: calls.append(out['task_id']) or []
        s['review_results'],_=accept(s,replay=replay)
        r,stats=accept(s,replay=replay)
        self.assertEqual(calls,['fund']);self.assertEqual(stats['reused'],1)
        self.assertEqual(r['fund']['acceptance']['status'],'passed')

    def test_projection_horizon(self):
        s=case('scenario');s['review_results']={};s['scenario_state']['scenarios'][0]['assumptions']['horizon_months']=24
        r,_=accept(s)
        self.assertEqual(r['keep']['acceptance']['status'],'revise')
        self.assertEqual(r['switch']['acceptance']['status'],'passed')

    def test_guard_valid_candidate_and_cards(self):
        s=reviewed('candidate');r,d=compose(s);a,issues=validate_advice(s,d);self.assertEqual(issues,[]);self.assertEqual(a['validation'],'passed');s['final_advice']=a
        view=render_response(s);self.assertEqual(len(view['candidate_cards']),2);self.assertEqual(view['candidate_cards'][0]['official_url'],'https://example.invalid/fixture')

    def test_guard_tampered_text(self):
        s=reviewed('candidate');r,d=compose(s);s['final_advice']['sections'][0]['body']+='999999원';a,issues=validate_advice(s,d);self.assertIsNone(a);self.assertIn('FINAL_ADVICE_SOURCE_MISMATCH',issues)

    def test_guard_stale_review(self):
        s=reviewed('candidate');r,d=compose(s);s['review_results']['product']['acceptance']['status']='revise';a,_=validate_advice(s,d);self.assertIsNone(a)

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
                self.calls+=1
                yield {'ns':(),'type':'updates','data':{'collector':{'workflow_report':{'acceptance':{'passed':1}}}}}
                yield {'ns':(),'type':'values','data':{'workflow_report':{'status':'completed'},'phase':'completed'}}
        g=Fixture();logs=[];s=run_stream(g,{},emit=logs.append)
        self.assertEqual(g.calls,1);self.assertIn('[NODE] collector',logs)
        self.assertTrue(any('"passed": 1' in line for line in logs))
        self.assertEqual(s['phase'],'completed')

    def test_summary_does_not_include_profile(self):
        view=result_view({'financial_profile':{'private':1},'messages':['private'],'workflow_report':{}},0,langfuse_enabled=False);self.assertNotIn('financial_profile',view);self.assertNotIn('messages',view)

    def test_original_state_unchanged_by_review(self):
        s=case('mixed');s['review_results']={};copy=deepcopy(s);accept(s);self.assertEqual(s,copy)


if __name__=='__main__':unittest.main()
