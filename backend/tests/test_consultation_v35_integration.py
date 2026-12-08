"""Run inside the actual backend after applying v35. No live credentials needed."""
import unittest
from agent.contracts.search_spec import normalize_spec
from agent.node_agents.search.validation import validate_facts
from agent.node_agents.fund_agent.tools import discover_tools
from agent.node_agents.fund_agent.runtime.agent import run_calculations
from api.consultation_sessions import ConsultationSessions

class Contracts(unittest.TestCase):
    def test_policy_semantic_facts(self):
        spec=normalize_spec('policy',{'mode':'facts','semantic_query':'영암 청년 자격증 응시료 지원 모집 여부','fact_fields':['application_status','min_age','max_age']})
        row={'fact_id':'policy_id:p:application_status','entity_ref':{'kind':'policy_id','id':'p'},'field':'application_status','status':'verified','source_kind':'policy_record','value':'expired','evidence_ref':'neo4j:YouthPolicy:p#application_end_date','target_name':'응시료 지원'}
        self.assertEqual(validate_facts([row],spec,{},'policy')[0]['value'],'expired')
        self.assertEqual(validate_facts([dict(row,source_kind='user_report')],spec,{},'policy'),[])
    def test_tools_registered_and_principal(self):
        self.assertTrue({'calculate_savings_principal','calculate_deposit_allocation','calculate_housing_funding_gap','allocate_goal_schedule','estimate_savings_termination'}<=set(discover_tools()))
        req={'task_id':'fund','run_id':'r','plan_revision':1,'scenario_id':None,'objective':'저축 원금','user_query':'매달 50만 원씩 2년','profile_view':{'basic_profile':{},'financial_profile':{}},'consultation_inputs':{'monthly_contribution_krw':{'value':500000,'source':'user_reported','source_turn_id':'t'},'term_months':{'value':24,'source':'user_reported','source_turn_id':'t'}}}
        result=run_calculations(req,[{'name':'calculate_savings_principal','alias':'principal','arguments':{'monthly_contribution_krw':{'ref':'consultation.monthly_contribution_krw.value'},'term_months':{'ref':'consultation.term_months.value'}}}])
        self.assertEqual(result['status'],'completed',result)
        self.assertEqual(result['data']['calculations'][0]['data']['principal_krw'],12000000)
    def test_omitted_arguments_use_stated_consultation_facts(self):
        # The user already said the amount and term: the Fund call need not restate them,
        # and the server never asks again for a validated consultation fact.
        facts={'monthly_contribution_krw':{'value':300000,'source':'user_reported','source_turn_id':'t'},
               'term_months':{'value':12,'source':'user_reported','source_turn_id':'t'}}
        req={'task_id':'fund','run_id':'r','plan_revision':1,'scenario_id':None,'objective':'저축 원금','user_query':'매달 30만 원씩 1년',
             'profile_view':{'basic_profile':{},'financial_profile':{}},'consultation_inputs':facts}
        result=run_calculations(req,[{'name':'calculate_savings_principal','alias':'principal','arguments':{}}])
        self.assertEqual(result['status'],'completed',result)
        self.assertEqual(result['data']['calculations'][0]['data']['principal_krw'],3600000)
        # An unvalidated fact is not evidence: the field stays missing.
        req['consultation_inputs']={**facts,'term_months':{'value':12,'source':'model_guess'}}
        self.assertEqual(run_calculations(req,[{'name':'calculate_savings_principal','alias':'principal','arguments':{}}])['status'],'needs_input')
    def test_session_resume(self):
        store=ConsultationSessions()
        with store.checkout('test') as s:
            state,_=s.prepare_turn('취업한 지 얼마 안 됐는데, 앞으로 목돈을 좀 모으고 싶어요. 저한테 맞는 적금 상품을 추천해 줄 수 있나요?')
            state.update(phase='waiting_for_user',pending_input=[{'id':'q1','question':'월 저축액','fields':['monthly_contribution_krw'],'target':'supervisor','scenario_id':None,'status':'pending'},{'id':'q2','question':'기간','fields':['term_months'],'target':'supervisor','scenario_id':None,'status':'pending'}])
            s.commit('적금 추천',state,{'answer':'금액과 기간을 확인해 주세요.'})
            resumed,_=s.prepare_turn('매달 50만 원씩 2년 동안 모으고 싶어요. 지금 모아둔 돈은 따로 없어요.')
            self.assertEqual(resumed['phase'],'waiting_for_user')
            self.assertEqual([q['status'] for q in resumed['pending_input']],['resolved','resolved'])
            self.assertEqual(resumed['consultation_context']['facts']['monthly_contribution_krw']['value'],500000)

if __name__=='__main__':unittest.main()
