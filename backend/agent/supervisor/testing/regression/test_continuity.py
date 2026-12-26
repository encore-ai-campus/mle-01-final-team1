"""Offline regression of the new short-term contract; no LLM/DB calls."""
import unittest
from copy import deepcopy
from agent.supervisor.context.continuity.session import (
    KEY, attach_active, active_snapshot, capture_active, decision_view, prior_rows, known_rows)
from agent.supervisor.context.continuity.relation import observe_repairs, validate_relation
from agent.supervisor.engine.decision.selector import schema, validate
from agent.supervisor.engine.semantic_contracts import ContractError
from agent.supervisor.context.profile.profile_contract import decode_response, prepare_request
from agent.supervisor.testing.regression.test_profile_prepare_contract import request, response, row, Validator, CAT, SAVING

S='saving_recommendation'; P='policy_eligibility'; D='deposit_allocation'

def fact(v,q,t='old'):
    return {'value':v,'quote':q,'source':'user_reported','source_turn_id':t}

def snapshot(branches=()):
    return {'version':1,'consultation_id':'c','source_turn_id':'old','advice_ref':'advice_1',
            'template_ids':[S],'objective':'Savings recommendation','scenarios':list(branches),
            'prior_facts':[{'scope':SAVING,'field':'monthly_contribution_krw','fact':fact(500000,'50\ub9cc\uc6d0')},
                           {'scope':SAVING,'field':'term_months','fact':fact(24,'2\ub144')}]}

def state():return {'consultation_id':'c','turn_id':'t','phase':'planning'}

def relation(kind,q='',sid=''):return {'kind':kind,'quote':q,'scenario_id':sid}

class ContinuityTests(unittest.TestCase):
    def setUp(self):self.v=Validator();self.snap=snapshot();self.req=request(S,q='\uadf8\ub7fc 70\ub9cc\uc6d0\uc73c\ub85c?')
    def prior(self,kind='revise',current=None,req=None,snap=None):
        return prior_rows(snap or self.snap,req or self.req,kind,current or {},self.v)
    def test_attach_without_copying_facts(self):
        ctx={'facts':{'current':fact(1,'1\uc6d0','t')}}; old=deepcopy(ctx)
        attached=attach_active(ctx,self.snap,state())
        self.assertEqual(ctx,old);self.assertEqual(attached['facts'],old['facts']);self.assertIn(KEY,attached)
        self.assertEqual(active_snapshot({**state(),'consultation_context':attached}),self.snap)
    def test_foreign_consultation_rejected(self):
        self.assertNotIn(KEY,attach_active({},self.snap,{**state(),'consultation_id':'other'}))
    def test_same_turn_rejected(self):
        self.assertNotIn(KEY,attach_active({},self.snap,{**state(),'turn_id':'old'}))
    def test_waiting_and_executing_preserved(self):
        for phase in ('waiting_for_user','executing'):
            self.assertNotIn(KEY,attach_active({},self.snap,{**state(),'phase':phase}))
    def test_existing_plan_preserved(self):
        self.assertNotIn(KEY,attach_active({},self.snap,{**state(),'execution_plan':{'tasks':[{}]}}))
    def test_historical_path_preserved(self):
        self.assertNotIn(KEY,attach_active({'historical_advice_ref':'x'},self.snap,state()))
    def test_decision_view_omits_fact_values(self):
        d=decision_view(self.snap);self.assertNotIn('prior_facts',d);self.assertEqual(d['known_field_names'],['monthly_contribution_krw','term_months'])
    def test_fresh_route_no_prior(self):self.assertEqual(self.prior('new'),{})
    def test_revision_prior_only(self):
        self.assertEqual(set(self.prior()),{(SAVING,'monthly_contribution_krw'),(SAVING,'term_months')})
        self.assertEqual({r['source_ref'] for r in known_rows(self.prior())},{'old'})
    def test_current_seed_precedence(self):
        self.assertNotIn((SAVING,'monthly_contribution_krw'),self.prior(current={(SAVING,'monthly_contribution_krw'):{'value':700000}}))
    def test_other_scope_not_inherited(self):self.assertEqual(self.prior(req=request(D)),{})
    def test_multiple_money_scopes_no_shared_term(self):
        self.assertNotIn((SAVING,'term_months'),self.prior(req=request(S,D)))
    def test_branch_no_inheritance(self):
        self.assertEqual(self.prior(snap=snapshot([{'id':'keep','label':'keep'}])),{})
    def test_explicit_revision_and_reused_period(self):
        key=(SAVING,'term_months');prev=self.prior()
        out=decode_response(self.req,response(self.req,resolved_information=[row(SAVING,'monthly_contribution_krw',700000,quote='70\ub9cc\uc6d0'),row(*key,24,source='validated_session',ref='old')]),self.v,prior_information=prev)
        self.assertEqual(out['resolved'][(SAVING,'monthly_contribution_krw')]['value'],700000)
        self.assertEqual(out['reused_session_facts'][key],prev[key]);self.assertEqual(len(out['reused_session_facts']),1)
    def test_omitted_prior_is_not_resolved(self):
        out=decode_response(self.req,response(self.req),self.v,prior_information=self.prior())
        self.assertFalse(out['resolved']);self.assertFalse(out['reused_session_facts'])
    def test_prior_changed_value_rejected(self):
        with self.assertRaises(ContractError):decode_response(self.req,response(self.req,resolved_information=[row(SAVING,'term_months',12,source='validated_session',ref='old')]),self.v,prior_information=self.prior())
    def test_wrong_prior_source_rejected(self):
        with self.assertRaises(ContractError):decode_response(self.req,response(self.req,resolved_information=[row(SAVING,'term_months',24,source='validated_session',ref='other')]),self.v,prior_information=self.prior())
    def test_declined_prior_not_automatically_copied(self):
        out=decode_response(self.req,response(self.req,status='ready_with_gaps',missing_information=[{'scope':SAVING,'field':'term_months','status':'declined'}]),self.v,prior_information=self.prior())
        self.assertNotIn((SAVING,'term_months'),out['resolved'])
    def test_validated_answer_immutable(self):
        with self.assertRaises(ContractError):decode_response(self.req,response(self.req,resolved_information=[row(SAVING,'monthly_contribution_krw',700000,quote='70\ub9cc\uc6d0')]),self.v,prior_information=self.prior(),validated_answers=[{'scope':SAVING,'field':'monthly_contribution_krw','value':500000}])
    def test_wire_uses_existing_known_information(self):
        wire=prepare_request(self.req,known_information=known_rows(self.prior()));self.assertFalse(wire['memory_required']);self.assertEqual(len(wire['known_information']),2)
    def test_relation_continue(self):
        self.assertEqual(validate_relation(relation('continue','why?'),'why?',decision_view(self.snap),[S],'template')['kind'],'continue')
    def test_relation_extend(self):
        self.assertEqual(validate_relation(relation('extend','also policy'),'also policy',decision_view(self.snap),[S,P],'template')['kind'],'extend')
    def test_relation_dropping_template_inherits_nothing(self):
        # A follow-up label cannot carry earlier conditions into different work; the
        # template choice stands and the turn becomes a new consultation.
        for kind in ('continue','revise','extend'):
            with observe_repairs() as log:
                self.assertEqual(validate_relation(relation(kind,'change'),'change',decision_view(self.snap),[P],'template')['kind'],'new')
            self.assertEqual(log,[(kind,'new')])
    def test_relation_label_follows_added_or_same_templates(self):
        view=decision_view(self.snap)
        self.assertEqual(validate_relation(relation('continue','also policy'),'also policy',view,[S,P],'template')['kind'],'extend')
        self.assertEqual(validate_relation(relation('extend','same'),'same',view,[S],'template')['kind'],'continue')
    def test_relation_branch_revision_with_changed_templates_still_rejected(self):
        view=decision_view(snapshot([{'id':'keep','label':'keep'},{'id':'switch','label':'switch'}]))
        with self.assertRaises(ContractError):validate_relation(relation('revise','change','keep'),'change',view,[P],'template')
    def test_relation_fabricated_quote(self):
        with self.assertRaises(ContractError):validate_relation(relation('revise','old words'),'new words',decision_view(self.snap),[S],'template')
    def test_relation_branch_id_validation(self):
        view=decision_view(snapshot([{'id':'keep','label':'keep'},{'id':'switch','label':'switch'}]))
        self.assertEqual(validate_relation(relation('select_scenario','keep','keep'),'keep',view,[],'adaptive')['scenario_id'],'keep')
        with self.assertRaises(ContractError):validate_relation(relation('select_scenario','keep','other'),'keep',view,[],'adaptive')
    def test_schema_backward_compatible(self):
        self.assertNotIn('continuity',schema(CAT)['properties']);self.assertIn('continuity',schema(CAT,decision_view(self.snap))['required'])
    def test_validated_model_relation(self):
        q='\uadf8\ub7fc 70\ub9cc\uc6d0\uc73c\ub85c?'; raw={'route':'template','selections':[{'template_id':S,'quote':q,'purpose':'revise savings','constraints':[],'reference':'','memory_policy':'none','info':{'targets':[],'product_types':[],'institution_name':'','aspects':[],'requested_limit':0}}],'excluded_agents':[],'reference':'','memory_opt_out':'','ambiguity':'','continuity':relation('revise',q)}
        r=validate(raw,q,CAT,decision_view(self.snap));self.assertEqual(r.continuity['kind'],'revise')
    def test_failed_capture_clears(self):self.assertIsNone(capture_active({'phase':'failed'}))
    def test_capture_only_verified_scoped_reported_values(self):
        result={'consultation_id':'c','turn_id':'old','phase':'completed','final_advice':{'validation':'passed','advice_id':'a'},'execution_plan':{'tasks':[{'agent':'product'}]},'workflow_report':{'template_gate':{'continuity_template_ids':[S]}},'intent':{'purpose':'savings'},'consultation_context':{'facts':{'monthly_contribution_krw':fact(500000,'50\ub9cc\uc6d0'),'term_months':fact(24,'2\ub144'),'monthly_net_income_krw':fact(2500000,'250\ub9cc\uc6d0'),'deposit_principal_krw':{'source':'derived','value':9}}}}
        s=capture_active(result);self.assertEqual({r['field'] for r in s['prior_facts']},{'monthly_contribution_krw','term_months'})
        self.assertNotIn('agent_results',s)
        result['scenario_state']={'scenarios':[{'id':'keep','label':'keep'},{'id':'switch','label':'switch'}]}
        self.assertFalse(capture_active(result)['prior_facts'])

class SelectionConnectionTests(unittest.TestCase):
    def choose(self, ids, rel, *, snap=None, port=True, busy=False, continuing=False, rule='custom'):
        from types import SimpleNamespace
        from agent.supervisor.engine.semantic_contracts import Route, Selection
        from agent.supervisor.engine.execution.native_runtime import choose
        q=rel['quote'] or 'new request';snap=snap or snapshot();seen=[];notes=[]
        def decide(turn, catalog):
            seen.append(turn)
            return Route('adaptive' if rel['kind']=='select_scenario' else 'template',
                         tuple(Selection(t,q,catalog[t].title) for t in ids),continuity=rel)
        sup=SimpleNamespace(semantic_selector=decide,budget=None,ports=SimpleNamespace(prepare_context=(lambda x:None) if port else None),
                            _note=lambda *a,**kw: notes.append(a),_emit=lambda *a,**kw:None,continuity_guidance=None)
        source={**state(),'messages':[],'consultation_context':attach_active({},snap,state())}
        selected=choose(sup,source,q,rule,busy=busy,continuing=continuing,fast=None,scenario_aware=True)
        return selected,sup,seen,notes
    def test_real_choose_revise(self):
        result,sup,seen,notes=self.choose([S],relation('revise','70\ub9cc\uc6d0\uc73c\ub85c'))
        self.assertIsNotNone(result,notes);self.assertEqual(result.active_context['template_ids'],[S]);self.assertEqual(result.request['memory']['policy'],'none');self.assertEqual(len(seen),1)
    def test_real_choose_extend(self):
        result,sup,seen,notes=self.choose([S,P],relation('extend','also policy'))
        self.assertIsNotNone(result,notes);self.assertEqual(result.request['template_ids'],[S,P]);self.assertEqual(result.request['memory']['policy'],'none')
    def test_real_choose_new_no_old_facts(self):
        result,sup,seen,notes=self.choose([D],relation('new','new deposit'))
        self.assertIsNotNone(result,notes);self.assertIsNone(result.active_context);self.assertNotIn('active',sup.continuity_guidance)
    def test_real_choose_without_unified_port_defers(self):
        result,sup,seen,notes=self.choose([S],relation('revise','change'),port=False)
        self.assertIsNone(result);self.assertIn(('CONTINUITY_PROFILE_PORT_REQUIRED',),notes)
    def test_real_choose_branch_defers_to_native(self):
        snap=snapshot([{'id':'keep','label':'keep'},{'id':'switch','label':'switch'}])
        snap['template_ids']=['contract_switch'];snap['prior_facts']=[]
        result,sup,seen,notes=self.choose([],relation('select_scenario','keep','keep'),snap=snap)
        self.assertIsNone(result);self.assertEqual(sup.continuity_guidance['relation']['scenario_id'],'keep')
    def test_real_choose_pending_or_busy_never_reclassifies(self):
        for busy,continuing in ((True,False),(False,True)):
            result,sup,seen,notes=self.choose([S],relation('revise','change'),busy=busy,continuing=continuing)
            self.assertIsNone(result);self.assertFalse(seen)

if __name__=='__main__':unittest.main()
