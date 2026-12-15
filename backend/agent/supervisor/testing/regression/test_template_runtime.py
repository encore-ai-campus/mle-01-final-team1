"""Run against staged actual repository contracts; no LLM, DB or network.

These are local checkout acceptance tests, not the standalone preview suite.
"""
import unittest
from copy import deepcopy
from threading import Barrier
from agent.supervisor.supervisor_main import Supervisor
from agent.supervisor.engine.controller import TemplateSupervisor
from agent.supervisor.services.ports import SupervisorPorts
from agent.supervisor.planning.adapter import validate_against_repo
from agent.supervisor.planning.engine import PlanningEngine
from agent.supervisor.engine.nodes.template_gate import direct_decision
from agent.supervisor.engine.nodes.context_load import load
from agent.consultation.context import collect_context
from agent.supervisor.planning.tasks.calculation_catalog import CALCULATIONS
from agent.supervisor.planning.tasks.lookup_catalog import LOOKUPS
from agent.supervisor.context.clarification import resolve_validated_answers
from agent.supervisor.testing.regression.test_template_planner import Q1,Q2,Q7,Q8,Q9


def state(question):
    return {'messages':[{'role':'user','content':question}], 'phase':'planning',
            'consultation_id':'offline_template_test','turn_id':'test_turn_1',
            'consultation_context':collect_context({},question,'test_turn_1',first=True),
            'memory':{}}


def no_llm(_):raise AssertionError('정형 템플릿이 LLM을 재호출했습니다.')


class RuntimeContractTests(unittest.TestCase):
    def test_public_aliases(self):
        # The public Supervisor path is the template-first controller.
        self.assertIs(Supervisor,TemplateSupervisor)
    def test_preview_structural_native_validation(self):
        engine=PlanningEngine.from_fixture()
        # The actual main validator must accept both the template-generated
        # simple plans and the complex strategy DAG shapes (not execution).
        for q in (Q1,Q2,Q7,Q8,Q9,'금리 높은 적금 3개 추천해줘'):
            with self.subTest(q=q):
                preview,_=engine.run(q)
                result=validate_against_repo(preview)
                self.assertIn(result['status'],{'passed','not_applicable'})
                if q in (Q7,Q8,Q9):self.assertEqual(result['status'],'passed')
    def test_direct_missing_inputs(self):
        s=state('저한테 맞는 적금 추천해줘');self.assertEqual(s['consultation_context']['guided_kind'],'savings')
        original=deepcopy(s)
        ports=SupervisorPorts(get_profile_fields=lambda fields:{},retrieve_memory=lambda req:{'retrieval_status':'no_match','retrieved':[]})
        sup=Supervisor(no_llm,ports,adaptive=True)
        out=sup.run(s,use_graph=False)
        self.assertEqual(out.next_node,'ask_user')
        self.assertEqual(s,original)
        self.assertEqual({f for q in out.update['pending_input'] for f in q['fields']},{'monthly_contribution_krw','term_months'})
    def test_ready_actual_native_decision(self):
        s=state('저한테 맞는 적금 추천해줘');ctx=s['consultation_context'];ctx['facts']={'monthly_contribution_krw':{'value':500000,'source':'user_reported','quote':'50만 원','source_turn_id':'test_turn_1'},'term_months':{'value':24,'source':'user_reported','quote':'2년','source_turn_id':'test_turn_1'}}
        d=direct_decision('saving_recommendation','저한테 맞는 적금 추천해줘',s,simple_proven=True)
        self.assertEqual(d['kind'],'submit_plan');self.assertEqual(d['execution_plan']['tasks'][-1]['candidate_source_task_id'],'product_search')
        out=Supervisor(no_llm,SupervisorPorts(retrieve_memory=lambda _: {'retrieval_status':'no_match','retrieved':[]}),adaptive=True).run(s,use_graph=False)
        self.assertEqual(out.next_node,'plan_validator');self.assertTrue(out.update['execution_plan']['tasks'])
    def test_parallel_native_ports(self):
        barrier=Barrier(2,timeout=3)
        def profile(fields):barrier.wait();return {'financial_profile':{'monthly_net_income_krw':0}}
        def memory(args):barrier.wait();return {'retrieval_status':'no_match','retrieved':[]}
        sup=Supervisor(no_llm,SupervisorPorts(get_profile_fields=profile,retrieve_memory=memory),adaptive=True)
        s=state('내게 맞는 적금 추천해줘')
        work=load(sup,s,['financial_profile.monthly_net_income_krw'],'적금',timeout=5)
        result=work['observations'][0]['result'];self.assertEqual(result['field_status']['financial_profile.monthly_net_income_krw'],'available');self.assertEqual(result['profile']['financial_profile']['monthly_net_income_krw'],0)
        self.assertEqual(work['source']['memory']['retrieval_status'],'no_match')
    def test_memory_denial_and_failure_isolation(self):
        def bad(fields):raise RuntimeError('secret detail')
        sup=Supervisor(no_llm,SupervisorPorts(get_profile_fields=bad,retrieve_memory=lambda _:{'retrieval_status':'access_denied','retrieved':[]}),adaptive=True)
        work=load(sup,state('적금'),['financial_profile.monthly_net_income_krw'],'적금')
        self.assertEqual(work['source']['memory']['retrieval_status'],'access_denied');self.assertEqual(work['source']['memory']['retrieved'],[])
        self.assertNotIn('secret detail',str(work));self.assertEqual(work['observations'][0]['result']['field_status']['financial_profile.monthly_net_income_krw'],'failed')
    def test_approval_and_scope_blocked(self):
        s=state('저한테 맞는 적금 추천해줘');s['intent']={'profile_update_status':'waiting'}
        self.assertIsNone(direct_decision('saving_recommendation','적금',s,simple_proven=True))
        s.pop('intent');s['memory']={'retrieval_status':'found','retrieved':[{'content':'이전 선호'}]}
        self.assertIsNone(direct_decision('saving_recommendation','적금',s,simple_proven=True))
    def test_scoped_q9_never_publishes_without_proof(self):
        self.assertIsNone(direct_decision('contract_switch',Q9,state(Q9)))

    def test_all_exact_standalone_native_plans_no_model_or_io(self):
        calls=[]
        def no_io(*_):calls.append('unexpected I/O');raise AssertionError('direct route read external context')
        for tid,recipe in {**CALCULATIONS,**LOOKUPS}.items():
            with self.subTest(tid=tid):
                sup=Supervisor(no_llm,SupervisorPorts(get_profile_fields=no_io,retrieve_memory=no_io,load_advice_snapshot=no_io),adaptive=True)
                initial=state(recipe.example);original=deepcopy(initial)
                # Same native Plan/Finalize boundary as production; no downstream execution.
                out=sup.run(initial,use_graph=False)
                self.assertEqual(out.next_node,'plan_validator');self.assertEqual(initial,original)
                expected=recipe.agent if tid in LOOKUPS else 'fund'
                tasks=out.update['execution_plan']['tasks']
                self.assertEqual({t['agent'] for t in tasks},{expected})
                self.assertEqual(len(tasks),2 if tid=='fixed_rate_comparison' else 1)
                self.assertEqual(out.tool_calls,0);self.assertEqual(sup.last_template_id,tid)
        self.assertEqual(calls,[])
    def test_native_calculation_ask_resume_same_question_no_model(self):
        question='5만원씩 3%에 적금하면';s=state(question)
        sup=Supervisor(no_llm,SupervisorPorts(),adaptive=True)
        out=sup.run(s,use_graph=False);self.assertEqual(out.next_node,'ask_user')
        self.assertEqual(len(out.update['pending_input']),1);q=out.update['pending_input'][0]
        self.assertEqual(q['fields'],['term_months'])
        resumed={**deepcopy(s),**deepcopy(out.update)};resumed['turn_id']='test_turn_2'
        resumed['messages']=[*resumed['messages'],{'role':'user','content':'1년이요'}]
        resumed['consultation_context']=collect_context(s['consultation_context'],'1년이요','test_turn_2',resume=True)
        resumed.update(resolve_validated_answers(resumed,{q['id']:{'term_months':12}}))
        out=sup.run(resumed,use_graph=False);self.assertEqual(out.next_node,'plan_validator')
        task=out.update['execution_plan']['tasks'][0];self.assertEqual(task['agent'],'fund')
        self.assertIn('extra_answers.'+q['id']+'.term_months',task['objective']);self.assertEqual(out.tool_calls,0)
    def test_direct_path_actual_langgraph_supervisor(self):
        sup=Supervisor(no_llm,SupervisorPorts(),adaptive=True)
        out=sup.run(state('5만원씩 3%에 1년 적금하면 얼마야?'),use_graph=True)
        self.assertEqual(out.next_node,'plan_validator');self.assertEqual(len(out.update['execution_plan']['tasks']),1)
        self.assertEqual(out.update['execution_plan']['tasks'][0]['agent'],'fund')
    def test_direct_known_comparison_does_not_mix_scopes(self):
        sup=Supervisor(no_llm,SupervisorPorts(),adaptive=True)
        out=sup.run(state(CALCULATIONS['fixed_rate_comparison'].example),use_graph=False)
        self.assertEqual(out.next_node,'plan_validator');tasks=out.update['execution_plan']['tasks']
        self.assertEqual({t['scenario_id'] for t in tasks},{'rate_a','rate_b'})
        self.assertTrue(all(not t['depends_on'] for t in tasks));self.assertNotIn('4%',tasks[0]['objective']);self.assertNotIn('3%',tasks[1]['objective'])
    def test_native_calculation_preview_matches_structural_contract(self):
        engine=PlanningEngine.from_fixture()
        for tid,recipe in {**CALCULATIONS,**LOOKUPS}.items():
            with self.subTest(tid=tid):
                result=validate_against_repo(engine.run(recipe.example)[0]);self.assertEqual(result['status'],'passed')
                self.assertEqual(result['kind'],'submit_plan')

if __name__=='__main__':unittest.main(verbosity=2)
