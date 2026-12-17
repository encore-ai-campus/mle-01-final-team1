"""Pure regression tests. No API keys, network or database required."""
import unittest
from agent.consultation.context import (collect_context, guided_plan, guided_questions, values,
    resolve_questions, parse_money, parse_duration, checked_answer, extract_inputs,
    task_inputs, scoped_question, scoped_quotes, scoped_answers, validate_dispatch_scope)
from agent.node_agents.fund_agent.runtime.arithmetic import savings_principal, deposit_allocation, housing_gap, schedule_goals, termination_estimate
from agent.node_agents.search.amount_limits import explicit_limits
from api.consultation_sessions import ConsultationSessions, SessionError

Q1='취업한 지 얼마 안 됐는데, 앞으로 목돈을 좀 모으고 싶어요. 저한테 맞는 적금 상품을 추천해 줄 수 있나요?'
Q1_ANSWER='매달 50만 원씩 2년 동안 모으고 싶어요. 지금 모아둔 돈은 따로 없어요.'
Q2='취업하고 조금씩 모아서 1,000만 원 정도가 생겼어요. 당분간 쓸 계획은 없는데, 그냥 통장에 두기보다 예금에 넣는 게 좋을까요?'

def pending(kind,context):
    return [dict(q,id='q'+str(i),status='pending',scenario_id=None) for i,q in enumerate(guided_questions(kind,context))]

class Intake(unittest.TestCase):
    def test_q1_first_and_second_turn(self):
        c=collect_context(None,Q1,'t1',first=True)
        self.assertEqual(c['guided_kind'],'savings');self.assertEqual(guided_plan('savings',c)['kind'],'ask_user')
        qs=pending('savings',c);c=collect_context(c,Q1_ANSWER,'t2',resume=True)
        done,partial=resolve_questions(qs,c,Q1_ANSWER,'t2')
        self.assertEqual(len(done),2);self.assertEqual(partial,{})
        self.assertEqual(values(c)['monthly_contribution_krw'],500000);self.assertEqual(values(c)['term_months'],24)
        self.assertEqual(values(c)['initial_savings_krw'],0)
        plan=guided_plan('savings',c)['execution_plan']['tasks']
        self.assertEqual([t['agent'] for t in plan],['product','fund','fund'])
        self.assertEqual(plan[-1]['depends_on'],['guided_product'])
        self.assertEqual(savings_principal(500000,24),12000000)
    def test_q2_three_turns(self):
        c=collect_context(None,Q2,'t1',first=True);self.assertEqual(c['guided_kind'],'deposit')
        self.assertEqual(values(c)['deposit_total_krw'],10000000);qs=pending('deposit',c)
        text='300만 원 정도는 언제든 꺼낼 수 있었으면 좋겠어요.'
        c=collect_context(c,text,'t2',resume=True);done,_=resolve_questions(qs,c,text,'t2');self.assertEqual(len(done),1)
        text='나머지 700만 원은 앞으로 1년 동안 사용할 계획이 없어요.'
        c=collect_context(c,text,'t3',resume=True);self.assertEqual(guided_plan('deposit',c)['kind'],'submit_plan')
        self.assertEqual(deposit_allocation(10000000,3000000),7000000)
    def test_partial_question_id(self):
        qs=[{'id':'q','fields':['monthly_contribution_krw','term_months'],'target':'supervisor','scenario_id':None,'status':'pending'}]
        c={'facts':{}};done,partial=resolve_questions(qs,c,'추가 답변','t1',{'q':{'monthly_contribution_krw':'50만 원'}})
        self.assertEqual(done,{});self.assertEqual(partial['q']['monthly_contribution_krw'],500000)
        done,partial=resolve_questions(qs,c,'추가 답변','t2',{'q':{'term_months':'2년'}},partial)
        self.assertEqual(done['q'],{'monthly_contribution_krw':500000,'term_months':24});self.assertEqual(partial,{})
    def test_explicit_input_validation(self):
        for bad in (True, -1, {}, '1,00원'):
            with self.assertRaises(ValueError):checked_answer('monthly_contribution_krw',bad)
        with self.assertRaises(ValueError):resolve_questions([],{'facts':{}},'x','t',{'forged':{'x':1}})
        self.assertEqual(parse_money('1억 5천만 원'),150000000);self.assertEqual(parse_duration('2년'),24)
    def test_compact_saving_plan_is_extracted(self):
        # "매달 30만원씩 12개월 적금" states both values; asking for them again is the bug.
        got={k:v['value'] for k,v in extract_inputs('매달 30만원씩 12개월 적금 상품 추천해줘.','t').items()}
        self.assertEqual(got,{'monthly_contribution_krw':300000,'term_months':12})
        self.assertEqual(extract_inputs('3년 만기 적금','t')['term_months']['value'],36)
        for text in ('1년 이상 다닌 회사','6개월 뒤에 적금 들고 싶어','12개월 후 이사 예정'):
            self.assertNotIn('term_months',extract_inputs(text,'t'))
    def test_negated_and_conflicting(self):
        self.assertNotIn('monthly_contribution_krw',extract_inputs('매달 50만 원 저축하지 않아요.','t'))
        c=collect_context(None,Q1,'t1',first=True);self.assertIsNone(collect_context(c,'적금 말고 다른 상품 추천','t2',resume=True)['guided_kind'])
        self.assertIsNone(guided_plan('deposit',{'facts':{k:{'value':v} for k,v in {'deposit_total_krw':100,'emergency_reserve_krw':200,'term_months':12}.items()}}))
    def test_q3_housing_gap(self):
        self.assertEqual(housing_gap(150000000,50000000),100000000)
    def test_q7_goal_budget(self):
        goals=[{'goal_ref':'travel','term_months':12,'target_amount_krw':3000000},{'goal_ref':'home','term_months':24,'target_amount_krw':20000000}]
        r=schedule_goals(1000000,goals);a,b=r['roadmap'];self.assertEqual(a['projected_goal_amount_krw'],3000000);self.assertEqual(b['projected_goal_amount_krw'],21000000)
        self.assertEqual(b['additional_liquid_savings_krw'],3000000);self.assertEqual(len(r['schedule']),24)
        self.assertTrue(all(x['monthly_allocation_krw']<=1000000 for x in r['schedule']))
        self.assertEqual(sum(x['monthly_allocation_krw'] for x in r['schedule']),24000000)
    def test_q9_conditional_refund(self):
        self.assertEqual(termination_estimate(300000,12,2.3,'beginning')['estimated_refund_krw'],3644850)
    def test_search_limits(self):
        self.assertEqual(explicit_limits('월 5만 원~100만 원','savings'),{'monthly_limit_krw':1000000})
        self.assertEqual(explicit_limits('월 납입한도 50만 원','savings'),{'monthly_limit_krw':500000})
        self.assertEqual(explicit_limits('우대금리 3.8%, 가입금액 확인 필요','savings'),{})
        self.assertEqual(explicit_limits('월 납입한도 50만 원, 월 납입한도 100만 원','savings'),{})
        # 범위의 하한("1천원 이상")을 한도로 읽지 않고 상한을 쓴다.
        self.assertEqual(explicit_limits('4. 월 적립한도 : 1천원 이상 월 300만원 이하 원단위','savings'),{'monthly_limit_krw':3000000})
        self.assertEqual(explicit_limits('1. 가입한도: 월 1만원 이상 50만원 이하 원단위','savings'),{'monthly_limit_krw':500000})
        self.assertEqual(explicit_limits('1. 가입한도 : 1만원 이상','deposit'),{})

class Isolation(unittest.TestCase):
    def setUp(self):
        self.s={'scenarios':[{'id':'A'},{'id':'B'}]}
        self.a={'task_id':'a','agent':'product','scenario_id':'A','objective':'월 50만 원 24개월 적금','depends_on':[]}
        self.b={'task_id':'b','agent':'fund','scenario_id':'B','objective':'월 30만 원 12개월 계산','depends_on':['a']}
    def test_reject_cross_branch(self):
        with self.assertRaises(ValueError):validate_dispatch_scope(self.b,{'tasks':[self.a,self.b]},{'a':{'scenario_id':'A'}},self.s)
    def test_branch_inputs_and_quotes(self):
        msg=[{'role':'user','content':'A는 월 50만 원 2년, B는 월 30만 원 1년'}]
        self.assertEqual(task_inputs({'facts':{'amount':100}},self.a,self.s),{})
        self.assertEqual(scoped_question(self.a,self.s,msg[0]['content']),self.a['objective'])
        quotes=scoped_quotes(self.a,self.s,msg);self.assertIn('50만 원',quotes);self.assertIn('2년',quotes);self.assertNotIn('30만 원',quotes);self.assertNotIn('1년',quotes)
    def test_common_only_public_facts(self):
        c={'task_id':'c','agent':'product','scenario_id':None,'depends_on':[],'search_spec':{'mode':'facts','targets':[{'kind':'product_id','id':'p'}]}}
        validate_dispatch_scope(c,{'tasks':[c]}, {},self.s)
        for spec in ({'mode':'recommendations'},{'mode':'facts','targets':[{'kind':'holding_id','id':'h'}]}):
            with self.assertRaises(ValueError):validate_dispatch_scope(dict(c,search_spec=spec),{'tasks':[c]}, {},self.s)
        with self.assertRaises(ValueError):validate_dispatch_scope(dict(c,agent='fund'),{'tasks':[c]}, {},self.s)
    def test_scoped_pending(self):
        qs=[{'id':'a','status':'resolved','scenario_id':'A','target':'supervisor','answers':{'x':50}}, {'id':'b','status':'resolved','scenario_id':'B','target':'supervisor','answers':{'x':30}}]
        self.assertEqual(scoped_answers({'pending_input':qs},self.a,{}),{'a':{'x':50}})
    def test_session_owner_and_busy(self):
        s=ConsultationSessions()
        with s.checkout('one') as c:
            sid=c.consultation_id
            with self.assertRaises(SessionError):
                with s.checkout('one',sid):pass
            with self.assertRaises(SessionError):
                with s.checkout('two',sid):pass
        with s.checkout('one',sid) as c:self.assertEqual(c.owner,'one')

if __name__=='__main__':unittest.main()
