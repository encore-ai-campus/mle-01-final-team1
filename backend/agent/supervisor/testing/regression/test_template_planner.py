"""Local deterministic planning regression, no database or LLM API calls."""
import sys
import unittest
from pathlib import Path
from threading import Barrier
from copy import deepcopy
sys.path.insert(0,str(Path(__file__).resolve().parents[4]))
from agent.supervisor.planning.engine import PlanningEngine
from agent.supervisor.context.collector import collect
from agent.supervisor.context.intake import fact,money
from agent.supervisor.planning.tasks.commands import validate
from agent.supervisor.planning.allocation import allocate_goals
from agent.supervisor.planning.tasks.registry import REGISTRY
from agent.supervisor.planning.adapter import decision_from_preview

Q1='취업한 지 얼마 안 됐는데, 앞으로 목돈을 좀 모으고 싶어요. 저한테 맞는 적금 상품을 추천해 줄 수 있나요?'
Q2='취업하고 조금씩 모아서 1,000만 원 정도가 생겼어요. 당분간 쓸 계획은 없는데, 그냥 통장에 두기보다 예금에 넣는 게 좋을까요?'
Q3='취업한 지 1년 정도 됐는데 독립하려고 전세자금대출을 알아보고 있어요. 저도 받을 수 있는 대출이 있을까요?'
Q4='저는 27살이고 영암군에 살아요. 최근에 자격증 시험을 봤는데 응시료 지원을 받을 수 있을까요?'
Q5='저는 아산시에 살고 있고, 아산에 있는 중소기업에 취업한 지 8개월 됐어요. 매달 50만 원씩 2년 동안 모으고 싶은데, 적금이랑 받을 수 있는 청년 지원정책을 함께 추천해 주세요.'
Q6='그럼 우리SUPER주거래적금 최고금리 3.8%는 무조건 받을 수 있고, 청년내일카드 지원금 150만 원도 적금 만기 때 같이 받는 거죠?'
Q7='서울 성동구에 사는 26살 직장인이에요. 취업한 지 8개월 됐고 월 실수령액은 270만 원이에요. 지금 모아둔 돈은 없고 매달 최대 100만 원까지 저축할 수 있어요. 1년 뒤 해외여행을 위해 300만 원을 모으고 싶고, 2년 뒤 독립자금도 2,000만 원 마련하고 싶어요. 두 목표를 함께 달성할 수 있는 저축 계획을 세워주세요.'
Q8='서울 동작구에 사는 28살 직장인이에요. 월 실수령액은 290만 원이에요. 지금 우리SUPER주거래적금에 매달 30만 원씩 6개월째 납입하고 있어요. 계약기간은 2년이고, 이 적금은 해지하거나 납입액을 변경하지 않고 계속 유지하고 싶어요. 추가로 매달 20만 원을 더 저축할 수 있는데, 적합한 상품을 추천해 주세요.'
Q9='서울 송파구에 사는 31살 직장인이에요. 지금 푸른 정기적금에 매달 30만 원씩 1년 동안 납입해서 원금 360만 원을 모았어요. 원래 2년짜리 적금이고, 가입 당시 약정금리는 연 4.2%였어요. 그런데 지금은 더 높은 금리의 적금도 있는 것 같아서 고민이에요. 기존 적금을 계속 유지하는 게 좋을까요? 아니면 중도해지하고 새로운 상품으로 옮기는 게 유리할까요? 앞으로 1년 뒤에 보유하게 될 총자산을 기준으로 두 전략을 비교해 주세요.'

def f(r,k):return r['facts'][k]['value']

class PlanningTests(unittest.TestCase):
    def setUp(self):self.engine=PlanningEngine.from_fixture({'financial_profile':{'monthly_net_income_krw':2500000,'holdings':[]},'basic_profile':{'birth_date':'2000-01-01'}})
    def test_q1_resume(self):
        r,s=self.engine.run(Q1);self.assertEqual(r['template_id'],'saving_recommendation');self.assertEqual(r['context_calls'],{'profile':1,'memory':1});self.assertEqual(len(r['pending_input']),2)
        r,s=self.engine.run('매달 50만 원씩 2년 동안 모으고 싶어요. 지금 모아둔 돈은 따로 없어요.',s)
        self.assertEqual(r['status'],'ready');self.assertEqual(r['context_calls'],{'profile':0,'memory':0});self.assertEqual(f(r,'monthly_contribution_krw'),500000);self.assertEqual(f(r,'term_months'),24);self.assertEqual(f(r,'initial_savings_krw'),0)
        self.assertEqual(decision_from_preview(r)['kind'],'submit_plan')
    def test_q2_partial_resume(self):
        r,s=self.engine.run(Q2);qid=next(q['id'] for q in r['pending_input'] if q['fields']==['term_months'])
        r,s=self.engine.run('300만 원 정도는 언제든 꺼낼 수 있었으면 좋겠어요.',s);self.assertEqual(r['pending_input'][0]['id'],qid)
        r,s=self.engine.run('나머지 700만 원은 앞으로 1년 동안 사용할 계획이 없어요.',s);self.assertEqual(r['status'],'ready');self.assertEqual(f(r,'deposit_principal_krw'),7000000);self.assertEqual(f(r,'emergency_reserve_krw'),3000000);self.assertEqual(f(r,'term_months'),12)
    def test_q3_need_vs_approval(self):
        r,s=self.engine.run(Q3+' 전세 부족액도 계산해 주세요.');self.assertEqual(r['template_id'],'loan_eligibility')
        self.assertEqual({q['fields'][0] for q in r['pending_input']},{'jeonse_deposit_krw','own_funds_krw'})
        r,s=self.engine.run('전세보증금이 1억 5천만 원 정도인데, 대출은 얼마나 받을 수 있을지 모르겠어요.',s)
        r,s=self.engine.run('모아둔 돈은 5천만 원이고, 기존 대출은 없어요. 집은 소유하고 있지 않고, 아직 전세계약은 하지 않았어요.',s)
        self.assertEqual(r['status'],'ready');self.assertEqual(f(r,'loan_amount_krw'),100000000);self.assertEqual(f(r,'basic_profile.owns_home'),False);self.assertEqual(f(r,'financial_profile.liabilities'),[])
    def test_q4_policy_before_eligibility_questions(self):
        r,s=self.engine.run(Q4);self.assertEqual(r['template_id'],'policy_eligibility');self.assertFalse(r['pending_input']);self.assertEqual(r['execution_plan']['tasks'][0]['agent'],'policy');self.assertEqual(f(r,'age'),27)
    def test_q5_q6_context(self):
        r,s=self.engine.run(Q5);self.assertEqual(r['template_id'],'product_policy_combination');self.assertEqual(set(t['agent'] for t in r['execution_plan']['tasks']),{'product','policy','fund'});self.assertIsNone(r['scenario_state']);self.assertEqual(r['status'],'ready')
        r,s=self.engine.run(Q6,s);self.assertEqual(r['template_id'],'context_correction');self.assertEqual(r['control_action'],'load_verified_prior_advice_then_explain');self.assertFalse(r['execution_allowed']);self.assertFalse(r['execution_plan']['tasks'])
    def test_q7_budget(self):
        r,s=self.engine.run(Q7);self.assertEqual(r['status'],'ready');a=r['goal_allocation'];self.assertEqual([g['principal_at_deadline_krw'] for g in a['goals']],[3000000,21000000]);self.assertEqual(a['monthly_used_krw'],[1000000]*24);self.assertEqual(a['goals'][1]['schedule'][1]['separate_topup_krw'],250000);self.assertIsNone(r['scenario_state'])
    def test_q8_keep(self):
        r,s=self.engine.run(Q8);self.assertEqual(r['template_id'],'maintain_and_add');self.assertEqual(r['status'],'ready');self.assertEqual(f(r,'contract_monthly_krw'),300000);self.assertEqual(f(r,'additional_monthly_krw'),200000);self.assertEqual(f(r,'contract_principal_krw'),1800000);self.assertNotIn('term_months',r['facts']);self.assertIsNone(r['scenario_state']);self.assertIn('200000',r['execution_plan']['tasks'][1]['objective'])
    def test_q9_switch(self):
        r,s=self.engine.run(Q9);self.assertEqual(r['status'],'ready');self.assertEqual(r['template_id'],'contract_switch');self.assertEqual(f(r,'contract_rate_pct'),4.2);self.assertEqual(f(r,'contract_principal_krw'),3600000);self.assertEqual([x['assumptions']['horizon_months'] for x in r['scenario_state']['scenarios']],[12,12]);ts=r['execution_plan']['tasks'];self.assertEqual(sum(t['agent']=='fund' for t in ts),2);self.assertEqual(sum(t['agent']=='product' for t in ts),3);self.assertEqual(next(t for t in ts if t['task_id']=='early_terms')['search_spec']['fact_fields'][0],'early_termination_terms');self.assertNotIn('early_termination_terms',r['facts']);self.assertTrue(all('semantic_query' not in t.get('search_spec',{}) for t in ts if t['agent']=='product'))
    def test_public_no_context(self):
        r,s=self.engine.run('금리 높은 적금 3개 추천해줘');self.assertEqual(r['template_id'],'public_rate');self.assertEqual(r['context_calls'],{'profile':0,'memory':0});self.assertFalse(r['pending_input'])
    def test_simple_calc_no_unneeded_profile(self):
        r,s=self.engine.run('700만 원을 1년 예치하면 이자가 얼마야?');self.assertEqual(r['template_id'],'simple_calculation');self.assertEqual(r['context_calls'],{'profile':0,'memory':0});self.assertEqual([q['fields'][0] for q in r['pending_input']],['calculation_rate_pct']);self.assertFalse(r['execution_allowed'])
        r,s=self.engine.run('연 4.2%',s);self.assertEqual(r['status'],'ready');self.assertEqual(f(r,'calculation_rate_pct'),4.2)
    def test_parallel_real_overlap(self):
        barrier=Barrier(2,timeout=2)
        def p(fields):barrier.wait();return {'profile':{'financial_profile':{'monthly_net_income_krw':0}},'field_status':{'financial_profile.monthly_net_income_krw':'available'}}
        def m(query):barrier.wait();return {'retrieval_status':'no_match','retrieved':[]}
        c=collect(p,m,('financial_profile.monthly_net_income_krw',),'적금',3);self.assertEqual(c['profile']['financial_profile.monthly_net_income_krw'],{'status':'available','value':0});self.assertEqual(c['memory']['retrieval_status'],'no_match')
    def test_partial_failure(self):
        def fail(_):raise RuntimeError('private secret')
        c=collect(fail,lambda _: {'retrieval_status':'found','retrieved':[{'memory_id':'test_mem','memory_type':'user_preference','source_ref':'test','content':'기존 선호 정보'}]},('financial_profile.monthly_net_income_krw',),'적금');self.assertEqual(c['profile']['financial_profile.monthly_net_income_krw']['status'],'failed');self.assertEqual(c['memory']['retrieval_status'],'found');self.assertNotIn('secret',str(c))
    def test_profile_declined_and_false(self):
        r,s=self.engine.run(Q1);a={q['id']:None for q in r['pending_input']};r,s=self.engine.run('',s,answers=a);self.assertEqual(r['status'],'conditional');self.assertFalse(r['execution_allowed']);self.assertFalse(r['pending_input'])
    def test_invalid_structured_answer_transactional(self):
        r,s=self.engine.run(Q1);before=deepcopy(s)
        with self.assertRaises(ValueError):self.engine.run('',s,answers={'stale':12})
        self.assertEqual(s,before)
    def test_structured_seed_avoids_question(self):
        r,s=self.engine.run(Q1,seed_facts={'monthly_contribution_krw':fact(500000,'confirmed prior input'),'term_months':fact(24,'confirmed prior input')});self.assertEqual(r['status'],'ready');self.assertFalse(r['pending_input'])
    def test_memory_never_numeric_authority(self):
        eng=PlanningEngine.from_fixture({},[{'memory_id':'old_mem','memory_type':'user_preference','source_ref':'old','content':'월 99만원 저축'}]);r,s=eng.run(Q1);self.assertTrue(r['memory_review_required']);self.assertEqual(len(r['pending_input']),2);self.assertNotIn('monthly_contribution_krw',r['facts'])
    def test_access_denied_cannot_leak(self):
        c=collect(lambda _: {'status':'access_denied','profile':{'financial_profile':{'monthly_net_income_krw':999999}},'field_status':{'financial_profile.monthly_net_income_krw':'available'}},lambda _: {'retrieval_status':'access_denied','retrieved':[{'content':'secret'}]},('financial_profile.monthly_net_income_krw',),'적금');self.assertEqual(c['profile']['financial_profile.monthly_net_income_krw'],{'status':'access_denied','value':None});self.assertEqual(c['memory']['retrieved'],[])
    def test_inactive_memory_not_reused(self):
        eng=PlanningEngine.from_fixture({},[{'memory_id':'old','memory_type':'user_preference','source_ref':'ref','content':'이전 선호','metadata':{'status':'revoked'}}]);r,s=eng.run(Q1);self.assertEqual(r['memory_status'],'no_match');self.assertFalse(r['memory_review_required'])
    def test_conflicting_deposit_reserve(self):
        r,s=self.engine.run(Q2);r,s=self.engine.run('비상금 1200만 원, 1년 동안 예치할 계획입니다.',s);self.assertEqual(r['status'],'waiting_for_user');self.assertIn('conflict',[q['status'] for q in r['requirements']]);self.assertFalse(r['execution_allowed'])
    def test_no_dispatch_with_memory(self):
        eng=PlanningEngine.from_fixture({},[{'memory_id':'m1','memory_type':'user_preference','source_ref':'r1','content':'이전 선호'}]);r,s=eng.run(Q5);self.assertTrue(r['memory_review_required']);self.assertFalse(r['execution_allowed']);self.assertIsNone(decision_from_preview(r));self.assertIsNotNone(decision_from_preview(r,structural_only=True))
    def test_budget_shortfall(self):
        r=allocate_goals([{'label':'A','amount_krw':1000000,'term_months':2},{'label':'B','amount_krw':2000000,'term_months':4}],100000,0);self.assertFalse(r['feasible']);self.assertTrue(all(x<=100000 for x in r['monthly_used_krw']))
    def test_cross_branch_rejected(self):
        r,s=self.engine.run(Q9);tasks=deepcopy(r['execution_plan']['tasks']);tasks[-1]['depends_on'].append('keep_projection')
        with self.assertRaises(ValueError):validate(tasks,r['scenario_state']['scenarios'])
    def test_money_units(self):self.assertEqual(money('1억 5천만 원'),150000000);self.assertIsNone(money('1,00만 원'))
    def test_all_templates_compile(self):
        for tid in REGISTRY:
            with self.subTest(tid=tid):
                r,_=self.engine.run('상담 계획을 점검해주세요',template_id=tid);self.assertEqual(r['template_id'],tid);self.assertTrue(r['preview_only'])
    def test_no_write_and_unknown_safe(self):
        r,_=self.engine.run('이상한 금융문제와 여러 복잡한 조건을 알아서 최적화해줘');self.assertEqual(r['template_id'],'custom');self.assertEqual(r['status'],'adaptive_required');self.assertFalse(r['execution_allowed'])

if __name__=='__main__':unittest.main(verbosity=2)
