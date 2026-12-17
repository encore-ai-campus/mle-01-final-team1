"""Scenario recipes and future Advice handoff. No real LLM/DB calls."""
import unittest
from copy import deepcopy
from types import SimpleNamespace

from agent.supervisor.planning.scenarios.advice_flow import describe_advice_flow, _handoff_from_resolved, prepare_synthesis
from agent.supervisor.planning.scenarios.registry import draft_only
from agent.supervisor.planning.tasks.compiler import compile_template
from agent.supervisor.planning.tasks.registry import REGISTRY
from agent.supervisor.planning.tasks.catalog_view import EXAMPLES
from agent.supervisor.services.scenarios import prepare_scenarios
from agent.supervisor.engine.semantic_contracts import Route, Selection
from agent.supervisor.engine.execution.native_runtime import choose, enforce_exclusions
from agent.supervisor.engine.execution.recipe_runtime import build_blueprints
from agent.supervisor.context.profile.profile_contract import prepare_request
from agent.supervisor.engine.contracts import SupervisorContractError
from agent.supervisor.planning.adapter import decision_from_preview


def task(tid, sid=None, *, deps=(), agent='fund', spec=None):
    return {'task_id':tid, 'scenario_id':sid, 'agent':agent, 'objective':tid,
            'depends_on':list(deps), 'run_id':'run_'+tid, 'status':'completed',
            **({'search_spec':spec} if spec else {})}


def state():
    return {'consultation_id':'c', 'turn_id':'t',
            'scenario_state':{'scenarios':[{'id':s,'label':s,'overrides':{},'assumptions':{'horizon_months':24}} for s in ('keep','switch')]},
            'execution_plan':{'revision':2,'tasks':[task('keep_fund','keep'),task('switch_fund','switch')]}}


def resolved(s):
    accepted={t['task_id']:{'task_id':t['task_id'],'run_id':t['run_id'],'plan_revision':s['execution_plan']['revision'],
                          'scenario_id':t['scenario_id'],'status':'completed','data':{'metric':t['task_id']}}
              for t in s['execution_plan']['tasks']}
    return SimpleNamespace(accepted=accepted, blocked={}, excluded={}, omissions=[], intent={'operation':'compare'}, general=False, question='전략 비교')


def branch_outputs(h):
    return [{'stage_id':x['stage_id'],'scenario_id':x['scenario_id'],'plan_revision':h['plan_revision'],
             'consultation_id':h['consultation_id'],'turn_id':h['turn_id'],'status':'completed',
             'advice':{'summary':x['scenario_id']},'source_runs':deepcopy(x['accepted_runs'])} for x in h['branch_inputs']]


class AdviceFlowTests(unittest.TestCase):
    def test_default_single_even_with_multiple_agents(self):
        plan={'tasks':[task('p',agent='product'),task('f',deps=('p',)),task('p2',agent='policy')]}
        flow=describe_advice_flow(None,plan)
        self.assertEqual(flow['mode'],'single');self.assertIsNone(flow['synthesis_stage']);self.assertEqual(len(flow['individual_stages']),1)
        self.assertEqual(flow['individual_stages'][0]['task_ids'],['p','f','p2'])

    def test_general_single(self):
        flow=describe_advice_flow(None,None)
        self.assertEqual(flow['individual_stages'][0]['task_ids'],[]);self.assertIsNone(flow['synthesis_stage'])

    def test_one_selected_scenario_has_no_synthesis(self):
        s=state();s['scenario_state']['scenarios'].pop();s['execution_plan']['tasks'].pop()
        f=describe_advice_flow(s['scenario_state'],s['execution_plan'])
        self.assertEqual(f['individual_stages'][0]['scenario_id'],'keep');self.assertIsNone(f['synthesis_stage'])

    def test_two_strategy_then_synthesis(self):
        s=state();f=describe_advice_flow(s['scenario_state'],s['execution_plan'])
        self.assertEqual(f['mode'],'scenario_then_synthesis');self.assertEqual(f['synthesis_stage']['depends_on'],['advice:keep','advice:switch'])
        self.assertEqual([x['task_ids'] for x in f['individual_stages']],[['keep_fund'],['switch_fund']]);self.assertFalse(f['execution_authorized'])

    def test_cross_branch_dependency_rejected(self):
        s=state();s['execution_plan']['tasks'][0]['depends_on']=['switch_fund']
        with self.assertRaisesRegex(ValueError,'CROSS_SCENARIO'):describe_advice_flow(s['scenario_state'],s['execution_plan'])

    def test_public_shared_facts_only_for_consuming_branches(self):
        s=state();common=task('common',agent='product',spec={'mode':'facts','targets':[{'kind':'product_name','name':'A'}]})
        s['execution_plan']['tasks'].insert(0,common)
        for t in s['execution_plan']['tasks'][1:]:t['depends_on']=['common']
        f=describe_advice_flow(s['scenario_state'],s['execution_plan'])
        self.assertTrue(all(x['shared_task_ids']==['common'] for x in f['individual_stages']))
        common['search_spec']['mode']='recommendations'
        with self.assertRaisesRegex(ValueError,'SHARED_TASK_NOT_PUBLIC_FACTS'):describe_advice_flow(s['scenario_state'],s['execution_plan'])

    def test_cycle_and_duplicate_ids(self):
        s=state();t=s['execution_plan']['tasks'];t.append(task('keep_2','keep',deps=('keep_fund',)));t[0]['depends_on']=['keep_2']
        with self.assertRaisesRegex(ValueError,'CYCLIC_PLAN'):describe_advice_flow(s['scenario_state'],s['execution_plan'])
        t[-1]['task_id']='keep_fund'
        with self.assertRaisesRegex(ValueError,'DUPLICATE_TASK'):describe_advice_flow(s['scenario_state'],s['execution_plan'])

    def test_missing_branch_is_not_silently_removed(self):
        s=state();s['execution_plan']['tasks'].pop()
        with self.assertRaisesRegex(ValueError,'SCENARIO_WITHOUT_TASKS'):describe_advice_flow(s['scenario_state'],s['execution_plan'])

    def test_handoff_isolated_and_not_mutating(self):
        s=state();before=deepcopy(s);r=resolved(s);h=_handoff_from_resolved(s,r)
        self.assertEqual(s,before);self.assertEqual([list(x['verified_results']) for x in h['branch_inputs']],[['keep_fund'],['switch_fund']])
        h['branch_inputs'][0]['verified_results']['keep_fund']['data']['metric']='changed'
        self.assertEqual(r.accepted['keep_fund']['data']['metric'],'keep_fund')

    def test_handoff_rejects_stale_run_revision_scope(self):
        for key,value in [('run_id','old'),('plan_revision',1),('scenario_id','switch'),('status','failed')]:
            s=state();r=resolved(s);r.accepted['keep_fund'][key]=value
            with self.subTest(key=key),self.assertRaisesRegex(ValueError,'STALE_ACCEPTED_RESULT'):_handoff_from_resolved(s,r)

    def test_synthesis_not_ranking_authority(self):
        s=state();h=_handoff_from_resolved(s,resolved(s));rows=branch_outputs(h);result=prepare_synthesis(h,rows)
        self.assertEqual(result['coverage'],'all_branch_outputs_present');self.assertFalse(result['ranking_authorized']);self.assertTrue(result['requires_native_comparability_check'])
        self.assertEqual([x['scenario_id'] for x in result['branch_advice']],['keep','switch'])

    def test_synthesis_partial_and_missing(self):
        s=state();r=resolved(s);r.accepted.pop('switch_fund');r.blocked['switch_fund']='TASK_NOT_COMPLETED'
        h=_handoff_from_resolved(s,r);rows=branch_outputs(h);rows[1]['status']='failed';rows[1]['advice']=None
        p=prepare_synthesis(h,rows);self.assertEqual(p['coverage'],'partial');self.assertEqual(p['incomplete_stages'],['advice:switch'])
        p=prepare_synthesis(h,rows[:1]);self.assertEqual(p['missing_stages'],['advice:switch']);self.assertFalse(p['ranking_authorized'])

    def test_synthesis_rejects_stale_identity_and_duplicates(self):
        s=state();h=_handoff_from_resolved(s,resolved(s));rows=branch_outputs(h)
        for key,value in [('turn_id','old'),('plan_revision',1),('scenario_id','switch'),('source_runs',{'other':'run'})]:
            bad=deepcopy(rows);bad[0][key]=value
            with self.subTest(key=key),self.assertRaisesRegex(ValueError,'STALE_OR_MISMATCHED'):prepare_synthesis(h,bad)
        with self.assertRaisesRegex(ValueError,'UNKNOWN_OR_DUPLICATE'):prepare_synthesis(h,[rows[0],rows[0]])

    def test_synthesis_absent_for_single(self):
        self.assertIsNone(prepare_synthesis({'synthesis_stage':None},[]))


class ScenarioRecipeTests(unittest.TestCase):
    def test_registry_and_all_compiler_shapes(self):
        self.assertEqual(set(REGISTRY),set(EXAMPLES));self.assertEqual(len(REGISTRY),54)
        for tid in REGISTRY:
            with self.subTest(template=tid):
                draft=compile_template(tid,'상담 계획 검토',{})
                self.assertIn('advice_flow',draft)
                self.assertEqual(bool(draft['advice_flow']['synthesis_stage']),len((draft['scenario_state'] or {}).get('scenarios',[]))>1)

    def test_legacy_comparison_preserved(self):
        p=compile_template('contract_switch','기존 적금 유지 및 해지 비교',{'horizon_months':{'value':12},'contract_name':{'value':'기존 적금'}})
        self.assertEqual([s['id'] for s in p['scenario_state']['scenarios']],['keep','switch'])
        self.assertEqual(p['scenario_execution_policy'],'native_validated');self.assertFalse(draft_only('contract_switch'))
        self.assertEqual(prepare_scenarios(p['scenario_state'])['scenario_state']['scenarios'],p['scenario_state']['scenarios'])
        self.assertTrue(p['advice_flow']['synthesis_stage'])

    def test_goal_debt_draft_three_same_horizon_and_budget(self):
        facts={k:{'value':v} for k,v in {'target_amount_krw':10000000,'horizon_months':24,'initial_savings_krw':2000000,'monthly_budget_krw':500000,'loan_balance_krw':3000000}.items()}
        p=compile_template('goal_debt_allocation','기존 대출 추가상환과 적금 배분 비교',facts)
        self.assertEqual(p['scenario_execution_policy'],'scoped_validated');self.assertEqual(p['execution_blocker'],'SCENARIO_AMOUNT_BINDING_NOT_VERIFIED')
        branches=prepare_scenarios(p['scenario_state'])['scenario_state']['scenarios']
        self.assertEqual([x['assumptions']['allocation_pct']['savings'] for x in branches],[100,50,0])
        self.assertTrue(all(sum(s['assumptions']['allocation_pct'].values())==100 and s['assumptions']['horizon_months']==24 for s in branches))
        self.assertTrue(all(t.get('search_spec',{}).get('product_types')!=['loan'] for t in p['execution_plan']['tasks']))
        self.assertEqual(len(p['advice_flow']['individual_stages']),3)

    def test_expense_funding_loan_depends_on_gap(self):
        p=compile_template('goal_funding_comparison','지출 비용 마련',{})
        tasks={t['task_id']:t for t in p['execution_plan']['tasks']};loan=tasks['loan_gap_loan']
        self.assertEqual(loan['depends_on'],['loan_gap_gap']);self.assertEqual(loan['scenario_id'],'loan_gap')
        self.assertFalse(p['conditional_tasks']['loan_gap_loan']['runtime_verified'])
        self.assertEqual(p['scenario_execution_policy'],'scoped_validated')
        self.assertFalse(any(t['scenario_id']=='self_funded' and t.get('search_spec',{}).get('product_types')==['loan'] for t in tasks.values()))

    def test_complementary_product_policy_and_multi_goal_do_not_branch(self):
        for tid in ('product_policy_combination','multi_goal_planning','financial_goal','maintain_and_add'):
            p=compile_template(tid,'상담',{});self.assertIsNone(p['scenario_state']);self.assertIsNone(p['advice_flow']['synthesis_stage'])

    def test_draft_preview_never_promoted(self):
        p=compile_template('goal_funding_comparison','상담',{})
        p.update(template_id='goal_funding_comparison',template_title='goal',analysis_mode='strategy_compare',pending_input=[],status='ready',execution_allowed=True)
        self.assertIsNone(decision_from_preview(p));self.assertEqual(decision_from_preview(p,structural_only=True)['kind'],'submit_plan')


class FakeSupervisor:
    budget=None
    def __init__(self, ids):self.ids=ids;self.calls=0
    def semantic_selector(self,turn,catalog):
        self.calls+=1
        return Route('template',tuple(Selection(t,turn.question,catalog[t].title) for t in self.ids))
    def _note(self,*a,**k):pass
    def _emit(self,*a,**k):pass


class ScenarioSelectionTests(unittest.TestCase):
    def select(self,ids,rule='custom',**overrides):
        sup=FakeSupervisor(ids);q=overrides.pop('question','목표금액 1000만원을 모으고 기존 대출 추가상환 비중도 비교해줘')
        s={'consultation_id':'c','turn_id':'t','phase':'planning','consultation_context':{},'messages':[{'type':'human','content':q}]}
        s.update(overrides.pop('source',{}));selected=choose(sup,s,q,rule,busy=overrides.get('busy',False),continuing=False,fast=None,scenario_aware=True)
        return sup,selected,s

    def test_selected_once_and_common_profile_request(self):
        sup,sel,s=self.select(['goal_debt_allocation'],'financial_goal')
        self.assertIsNotNone(sel);self.assertEqual(sup.calls,1);self.assertEqual(sel.scenario_template,'goal_debt_allocation')
        request=prepare_request(sel.request);self.assertFalse(request['memory_required']);self.assertNotIn('financial_profile.liabilities',{r['field'] for r in request['optional_fields']})
        self.assertTrue({'scoped_goaldebt_target_amount_krw','scoped_goaldebt_horizon_months','scoped_goaldebt_monthly_free_budget_krw','scoped_goaldebt_initial_goal_assets_krw','scoped_goaldebt_loan_balance_krw'}<={r['field'] for r in request['required_fields']})
        self.assertEqual(len({r['scope'] for r in request['required_fields']}),1)
        sel.blueprints=build_blueprints(sel,s);self.assertEqual(sel.guidance()['scenario_execution_policy'],'scoped_validated');self.assertEqual(len(sel.blueprints[0]['scenario_state']['scenarios']),3)

    def test_existing_rule_scenario_selection_and_no_protected_changes(self):
        sup,sel,_=self.select(['contract_switch'],'contract_switch');self.assertIsNotNone(sel);self.assertEqual(sel.scenario_template,'contract_switch')
        sup,sel,_=self.select(['goal_debt_allocation'],'profile_update');self.assertIsNone(sel);self.assertEqual(sup.calls,0)
        sup,sel,_=self.select(['goal_debt_allocation'],'financial_goal',busy=True);self.assertIsNone(sel);self.assertEqual(sup.calls,0)

    def test_no_cartesian_product_or_mismatched_contract(self):
        with self.assertRaisesRegex(SupervisorContractError, 'DECISION_SELECTION_REJECTED:SCENARIO_SELECTION_CONFLICT'):
            self.select(['goal_debt_allocation','contract_switch'])
        # On a fresh turn the grounded Decision, not the legacy keyword hint,
        # owns template identity. This is selection, not execution authority.
        sup,sel,_=self.select(['loan_refinance'],'contract_switch',
                              question='기존 대출을 유지할지 다른 대출로 대환할지 비교해줘')
        self.assertEqual(sup.calls,1)
        self.assertEqual(sel.scenario_template,'loan_refinance')
        self.assertTrue(sel.locked)
        self.assertEqual(sel.request['template_ids'],['loan_refinance'])
        # Keep the existing protected-contract compatibility path guarded.
        sup,sel,_=self.select(['loan_refinance'],'contract_switch',
                              source={'consultation_context':{'reported_contracts_v2':{'existing':True}}})
        self.assertIsNone(sel)
        self.assertEqual(sup.calls,0)

    def test_new_strategy_cannot_publish_unverified_branches(self):
        _,sel,_=self.select(['goal_debt_allocation'])
        p=compile_template('goal_debt_allocation','상담',{})
        with self.assertRaisesRegex(SupervisorContractError,'SCOPED_MANIFEST_REQUIRED'):
            enforce_exclusions(sel,{'kind':'submit_plan','scenario_state':p['scenario_state'],'execution_plan':p['execution_plan']})
        # Removing the branches must not bypass the locked scoped contract.
        single={'kind':'submit_plan','execution_plan':{'tasks':[task('f')]}}
        with self.assertRaisesRegex(SupervisorContractError,'SCOPED_MANIFEST_REQUIRED'):
            enforce_exclusions(sel,single)
        # A real server-generated manifest, not a fabricated task ID, is valid.
        from agent.supervisor.testing.regression.test_scoped_jobs import build, CASES
        source,tasks=build('goal_debt_allocation')
        _,verified,_=self.select(['goal_debt_allocation'],source=source,
                                 question=CASES['goal_debt_allocation'][0])
        verified.scoped_context=source['consultation_context']
        plan={'kind':'submit_plan','scenario_state':source['scenario_state'],
              'execution_plan':source['execution_plan']}
        self.assertEqual(enforce_exclusions(verified,plan),plan)
        invalid=deepcopy(plan)
        invalid['execution_plan']['tasks']=tasks[:-1]
        with self.assertRaisesRegex(SupervisorContractError,'SCOPED_MANIFEST_REQUIRED'):
            enforce_exclusions(verified,invalid)


if __name__=='__main__':unittest.main()
