"""실제 팀 저장소/잠금 의존성에서 실행하는 LangGraph 통합 검사.
Supervisor/StateGraph/Fund 순수 계산은 실제 구현, LLM은 테스트 전용 구조화 응답으로 대체.
API/Neo4j는 호출하지 않는다.
"""
from __future__ import annotations
from copy import deepcopy
from datetime import date
import unittest

from agent.supervisor import Supervisor
from agent.supervisor.runtime import make_input
from agent.graph.workflow import AgentBinding,build_workflow
from agent.graph.cli import run_stream
from agent.node_agents.fund_agent import run_calculations
from agent.node_agents.final_advice_agent.testing.fixtures import ReplayModel


def task(tid='fund',objective='월 납입 원금 합계 계산'):
    return {'task_id':tid,'agent':'fund','objective':objective,'depends_on':[],'scenario_id':None}


def decision(*tasks):
    return {'kind':'submit_plan','reason':'원금 계산','intent':{'purpose':'저축 원금 계산','operation':'new','supplied_values':{},'profile_update_status':'not_needed'},'execution_plan':{'tasks':list(tasks)}}


class ReviewModel:
    def __init__(self):self.calls=0
    def invoke(self,context,config=None):
        self.calls+=1
        return {'reviews':[{'task_id':t['task_id'],'target_run_id':t['target_run_id'],'status':'passed','issues':[]} for t in context['targets']]}


def calculate(payload,config):
    return run_calculations(payload,[{'name':'calculate_savings_principal','arguments':{'monthly_contribution_krw':100000,'term_months':12},'alias':'principal'}],trusted=True,as_of=date(2026,11,30))


def binding(invoke=calculate): return AgentBinding(prepare=lambda s,t:{'profile_view':{}},invoke=invoke)


def build(d,*,invoke=calculate,advice_model=None,reflection_model=None,**kwargs):
    return build_workflow(supervisor_factory=lambda:Supervisor(decide=lambda _:deepcopy(d)),agents={'fund':binding(invoke)},complete=True,
                          advice_model=advice_model or ReplayModel(),reflection_model=reflection_model or ReviewModel(),**kwargs)


def run(graph,question='매월 십만원을 일년 저축하면 원금은 얼마인가요?'):
    return graph.invoke(make_input(None,question),config={'recursion_limit':128})


class ConsultationWorkflowTests(unittest.TestCase):
    def test_fund_to_final_and_state(self):
        graph=build(decision(task()));result=run(graph);r=result['workflow_report']
        self.assertEqual(r['status'],'completed');self.assertEqual(result['phase'],'completed')
        self.assertEqual(result['final_advice']['validation'],'passed')
        self.assertEqual(result['review_results']['fund']['reflection']['status'],'passed')
        self.assertTrue(r['response']['answer']);self.assertIsNone(result.get('advice_draft'))
        self.assertIn(1200000,[m['value'] for m in result['agent_results']['fund']['data']['metrics']])
        self.assertNotIn('comparison',[x['stage'] for x in r['stages']])

    def test_general_direct(self):
        d={'kind':'compose','reason':'일반 개념 설명','intent':{'purpose':'적금 개념 설명','operation':'explain'}}
        result=run(build(d),'적금이 무엇인가요?');r=result['workflow_report']
        self.assertEqual(r['status'],'completed');self.assertTrue(r['general_route'])
        self.assertNotIn('dispatcher',[x['stage'] for x in r['stages']]);self.assertEqual(result['final_advice']['validation'],'passed')

    def test_ask_user(self):
        d={'kind':'ask_user','reason':'소득 확인 필요','pending_input':[{'question':'세후 월 소득은 얼마인가요?','fields':['financial_profile.monthly_net_income_krw'],'target':'profile'}]}
        result=run(build(d),'내 자산 계획을 만들어줘')
        self.assertEqual(result['phase'],'waiting_for_user');self.assertIsNone(result['final_advice'])
        self.assertTrue(result['workflow_report']['response']['questions'])

    def test_review_retry_only_once(self):
        calls=[]
        def invoke(payload,config):
            calls.append(payload['run_id']);o=calculate(payload,config)
            if len(calls)==1:o['data']['metrics'][0]['value']=-1
            return o
        result=run(build(decision(task()),invoke=invoke));r=result['workflow_report']
        self.assertEqual(r['status'],'completed');self.assertEqual(len(calls),2);self.assertNotEqual(calls[0],calls[1])
        self.assertEqual(sum(x['reason']=='review_rejected' for x in r['replans']),1)

    def test_failed_review_no_advice(self):
        calls=[]
        def invoke(payload,config):
            calls.append(payload['run_id']);o=calculate(payload,config);o['data']['metrics'][0]['value']=-1;return o
        result=run(build(decision(task()),invoke=invoke));self.assertEqual(len(calls),2)
        self.assertEqual(result['phase'],'failed');self.assertIsNone(result['final_advice'])

    def test_partial_independent_tasks(self):
        def invoke(payload,config):
            if payload['task_id']=='bad':return {**{k:payload[k] for k in ('task_id','run_id','plan_revision','scenario_id')},'status':'failed','summary':'실행 실패','data':{},'evidence_refs':[],'warnings':[],'needed_fields':[]}
            return calculate(payload,config)
        result=run(build(decision(task('good'),task('bad','별도 목표 계산')),invoke=invoke,max_execution_replans=0))
        self.assertEqual(result['workflow_report']['status'],'partial');self.assertEqual(result['final_advice']['validation'],'passed')
        self.assertIn('bad',result['workflow_report']['composition']['blocked_tasks'])

    def test_output_repair_bounded(self):
        class Repair(ReplayModel):
            def invoke(self,context,config=None):
                if self.calls==0:
                    self.calls+=1
                    return {'summary':'원금 9999원','sections':[{'title':'답변','body':'실패','refs':[]}],'warnings':[]}
                assert context.get('repair_feedback')
                return super().invoke(context,config)
        model=Repair();result=run(build(decision(task()),advice_model=model))
        self.assertEqual(model.calls,2);self.assertEqual(result['workflow_report']['advice_attempts'],2)
        self.assertEqual(result['workflow_report']['status'],'completed')

    def test_exhausted_composer_uses_verified_fallback(self):
        model=ReplayModel({'summary':'확인된 결과입니다.','sections':[{'title':'답변','body':'999999원','refs':[]}],'warnings':[]})
        result=run(build(decision(task()),advice_model=model));report=result['workflow_report']
        self.assertEqual(model.calls,2)
        self.assertEqual(report['advice_attempts'],2)
        self.assertEqual(len(report['composition_history']),2)
        self.assertTrue(report['fallback_attempted'])
        self.assertEqual(report['fallback']['model_calls'],0)
        self.assertEqual(report['status'],'partial')
        self.assertEqual(result['final_advice']['validation'],'passed')
        self.assertIn('1,200,000원',report['response']['answer'])
        self.assertNotIn('999999원',report['response']['answer'])
        self.assertEqual(sum(x['stage']=='safe_fallback' for x in report['stages']),1)
        self.assertIsNone(result.get('advice_draft'))

    def test_real_stream(self):
        logs=[];result=run_stream(build(decision(task())),make_input(None,'원금 계산'),emit=logs.append)
        self.assertEqual(result['workflow_report']['status'],'completed');self.assertIn('[NODE] output_guard',logs)


if __name__=='__main__':unittest.main()
