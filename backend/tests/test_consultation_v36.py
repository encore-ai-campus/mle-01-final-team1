"""Regression tests for v36. Run in backend; no API key, DB or network needed."""
import unittest
from copy import deepcopy
from unittest.mock import patch
from agent.consultation.context import collect_context, guided_plan, guided_questions, resolve_questions, checked_answer, values
from agent.consultation.clarification import ClarificationInputError, combined_query, valid_fact, validate_model_quotes
from agent.consultation.resume_search import fingerprint, snapshot, restore

Q='취업하고 조금씩 모아서 1,000만 원 정도가 생겼어요. 당분간 쓸 계획은 없는데, 그냥 통장에 두기보다 예금에 넣는 게 좋을까요?'
REPLY='나머지 700만 원은 앞으로 1년 동안 사용할 계획이 없어요.'

def questions(ctx):
    return [dict(q,id='q'+str(i),scenario_id=None,status='pending') for i,q in enumerate(guided_questions('deposit',ctx))]

class Intake(unittest.TestCase):
    def setUp(self):
        self.ctx=collect_context(None,Q,'t1',first=True)
        self.qs=questions(self.ctx)
        self.ids={q['fields'][0]:q['id'] for q in self.qs}

    def test_two_turn_deposit(self):
        c=collect_context(self.ctx,REPLY,'t2',resume=True)
        with patch('agent.consultation.clarification.model_quotes',side_effect=AssertionError('No LLM for deterministic case')):
            done,partial=resolve_questions(self.qs,c,REPLY,'t2')
        self.assertEqual(len(done),2);self.assertEqual(partial,{})
        self.assertEqual(values(c)['emergency_reserve_krw'],3000000)
        self.assertEqual(values(c)['deposit_principal_krw'],7000000)
        self.assertTrue(valid_fact('emergency_reserve_krw',c['facts']['emergency_reserve_krw'],c['facts']))
        self.assertEqual(c['facts']['emergency_reserve_krw']['source'],'derived')
        self.assertEqual(guided_plan('deposit',c)['intent']['analysis_mode'],'candidate_compare')
        self.assertEqual(c['original_query'],Q)
        self.assertIn(REPLY,combined_query(c,REPLY))

    def test_structured_only(self):
        done,partial=resolve_questions(self.qs,self.ctx,'추가 질문에 대한 답변입니다.','t2',{
            self.ids['emergency_reserve_krw']:{'emergency_reserve_krw':'3,000,000'},
            self.ids['term_months']:{'term_months':'12'}})
        self.assertEqual(len(done),2);self.assertFalse(partial)
        self.assertEqual(values(self.ctx)['emergency_reserve_krw'],3000000)
        self.assertEqual(combined_query(self.ctx,'추가 질문에 대한 답변입니다.'),Q)

    def test_mixed(self):
        text='앞으로 1년 동안 예치할 계획이에요.'
        done,_=resolve_questions(self.qs,self.ctx,text,'t2',{self.ids['emergency_reserve_krw']:{'emergency_reserve_krw':'300만 원'}})
        self.assertEqual(len(done),2)

    def test_conflicting_and_invalid(self):
        with self.assertRaises(ClarificationInputError) as e:
            resolve_questions(self.qs,self.ctx,'비상금으로 400만 원을 남겨요.','t2', {self.ids['emergency_reserve_krw']:{'emergency_reserve_krw':'300만 원'}})
        self.assertEqual(e.exception.code,'CONFLICTING_ANSWERS')
        with self.assertRaises(ClarificationInputError):
            resolve_questions(self.qs,self.ctx,'추가 답변','t2',{'fake':{'term_months':12}})
        for val in ('3,00,000','-1','3.1',True):
            with self.assertRaises(ValueError):checked_answer('emergency_reserve_krw',val)

    def test_partial_and_scope(self):
        q={'id':'q','question':'금액과 기간','target':'supervisor','scenario_id':None,'status':'pending','fields':['emergency_reserve_krw','term_months']}
        done,partial=resolve_questions([q],self.ctx,'추가 답변','t2',{'q':{'emergency_reserve_krw':'300만 원'}})
        self.assertFalse(done);self.assertEqual(partial['q']['emergency_reserve_krw'],3000000)
        done,partial=resolve_questions([q],self.ctx,'추가 답변','t3',{'q':{'term_months':12}},partial)
        self.assertEqual(done['q'],{'emergency_reserve_krw':3000000,'term_months':12});self.assertFalse(partial)
        a=dict(q,id='a',scenario_id='A',fields=['term_months']);b=dict(a,id='b',scenario_id='B')
        done,partial=resolve_questions([a,b],{'facts':{}},'1년 동안 예치할게요.','t4')
        self.assertFalse(done);self.assertFalse(partial)
        done,_=resolve_questions([a,b],{'facts':{}},'추가 답변','t5',{'a':{'term_months':12},'b':{'term_months':24}})
        self.assertEqual(done['a']['term_months'],12);self.assertEqual(done['b']['term_months'],24)

    def test_quote_validation(self):
        allowed={('q','term_months'):{},('q','emergency_reserve_krw'):{}}
        r=validate_model_quotes({'answers':[{'question_id':'q','field':'term_months','quote':'1년'}, {'question_id':'q','field':'emergency_reserve_krw','quote':'300만 원'},{'question_id':'fake','field':'term_months','quote':'1년'}]},'비상금은 300만 원, 1년간 예치할래요.',allowed)
        self.assertEqual(r[('q','term_months')][0],12);self.assertEqual(r[('q','emergency_reserve_krw')][0],3000000)
        forged=validate_model_quotes({'answers':[{'question_id':'q','field':'emergency_reserve_krw','quote':'00만 원'}]},'700만 원',allowed)
        self.assertFalse(forged)

    def test_bad_allocation(self):
        c=collect_context(self.ctx,'나머지 1200만 원은 1년 동안 사용할 계획이 없어요.','t2',resume=True)
        with self.assertRaises(ClarificationInputError):resolve_questions(self.qs,c,'나머지 1200만 원은 1년 동안 사용할 계획이 없어요.','t2')

    def test_invalid_derived_fact(self):
        c=collect_context(self.ctx,REPLY,'t2',resume=True);f=c['facts']['emergency_reserve_krw'];f['value']=1
        self.assertFalse(valid_fact('emergency_reserve_krw',f,c['facts']))

class Reuse(unittest.TestCase):
    def test_fingerprint_and_scope(self):
        task={'task_id':'p','agent':'product','scenario_id':None,'depends_on':[]}
        p={'task_id':'p','run_id':'r','plan_revision':1,'scenario_id':None,'objective':'search','search_spec':{'mode':'recommendations'},'profile_view':{'basic_profile':{'age':26}},'candidate_limit':3}
        sig=fingerprint(task,p);self.assertTrue(sig)
        self.assertEqual(sig,fingerprint(task,{**p,'run_id':'r2','source_quotes':['different']}))
        self.assertNotEqual(sig,fingerprint(task,{**p,'candidate_limit':2}))
        self.assertNotEqual(sig,fingerprint(task,{**p,'profile_view':{'basic_profile':{'age':27}}}))
        self.assertIsNone(fingerprint({**task,'scenario_id':'A'},p))
        task.update(status='completed',run_id='r',search_spec=p['search_spec'])
        out={'task_id':'p','run_id':'r','plan_revision':1,'scenario_id':None,'status':'completed','data':{'facts':[]}}
        state={'execution_plan':{'revision':1,'tasks':[task]},'agent_results':{'p':out},'workflow_report':{'search_input_hashes':{'p':sig}}}
        saved=snapshot(state);self.assertTrue(saved)
        resumed={'execution_plan':deepcopy(state['execution_plan']),'pending_input':[{'id':'q','target':'fund','status':'resolved','scenario_id':None}]};ctx={'facts':{}}
        restore(saved,resumed,{'q':{'amount':1}},{'facts':{}},ctx)
        self.assertEqual(resumed['agent_results']['p']['run_id'],'r');self.assertEqual(ctx['resume_search']['hashes']['p'],sig)
        wrong={'execution_plan':deepcopy(state['execution_plan']),'pending_input':[{'id':'q','target':'supervisor','status':'resolved','scenario_id':None}]};ctx={'facts':{}}
        restore(saved,wrong,{'q':{'amount':1}},{'facts':{}},ctx);self.assertNotIn('agent_results',wrong)

class Integration(unittest.TestCase):
    def test_session_natural_resume(self):
        from api.consultation_sessions import ConsultationSessions
        store=ConsultationSessions()
        with store.checkout('test-owner') as session:
            state,_=session.prepare_turn(Q)
            state.update(phase='waiting_for_user',pending_input=questions(state['consultation_context']))
            session.commit(Q,state,{'answer':'추가 질문입니다.'})
            resumed,partial=session.prepare_turn(REPLY)
            self.assertEqual([q['status'] for q in resumed['pending_input']],['resolved','resolved'])
            self.assertEqual(resumed['consultation_context']['original_query'],Q)
            self.assertFalse(partial)

    def test_guided_independent_candidates_and_replay(self):
        from agent.node_agents.fund_agent.guided import run_guided
        from agent.node_agents.reflection_agent import replay_fund
        c=collect_context(None,Q,'t1',first=True);c=collect_context(c,REPLY,'t2',resume=True)
        candidates=[];refs=[]
        for i,rate in enumerate([4.21,4.2,4.15]):
            oid=f'option-{i}'; disclosure=f'disclosure-{i}'; er=f'rate:{i}'; tr=f'term:{i}'
            refs.extend([er,tr]); candidates.append({'candidate_id':f'c{i}','product_id':f'p{i}','name':f'예금 {i}', 'product_type':'deposit','selected_rate_option_id':oid,'disclosure_id':disclosure,'availability':'unknown','eligibility':{'status':'needs_check'},'evidence_refs':[er,tr], 'key_attributes':{'rate_options':[{'rate_option_id':oid,'disclosure_id':disclosure,'rate_type':'복리','rate_type_code':'M','base_rate_basis':'advertised_base_rate','base_rate':{'value':rate,'unit':'%/year','evidence_ref':er},'term_months':{'value':12,'unit':'month','evidence_ref':tr}}]}})
        req={'task_id':'guided_interest','run_id':'f','plan_revision':1,'scenario_id':None,'objective':'후보별 예상 이자','user_query':Q,'profile_view':{'basic_profile':{},'financial_profile':{}},'consultation_inputs':c['facts'],'upstream_results':{'guided_product':{'task_id':'guided_product','run_id':'p','plan_revision':1,'scenario_id':None,'status':'completed','data':{'candidates':candidates,'facts':[],'search_meta':{}},'evidence_refs':refs}}}
        from agent.candidates.fanout import expand_ready, project_candidate_input, SCOPE
        from agent.graph.control import is_current_result, candidate_issue
        from agent.supervisor.candidate_budget import validate_candidate_limits
        parent={'task_id':'guided_product','agent':'product','objective':'정기예금 추천','scenario_id':None,
                'depends_on':[],'status':'completed','run_id':'p','candidate_limit':3,
                'search_spec':{'mode':'recommendations','product_types':['deposit'],'requested_limit':3}}
        template={'task_id':'guided_interest','agent':'fund','objective':'후보별 예상 이자','scenario_id':None,
                  'depends_on':['guided_product'],'status':'pending','run_id':None,'candidate_source_task_id':'guided_product'}
        search=req['upstream_results']['guided_product'];search.update(summary='검색 완료',warnings=[],needed_fields=[])
        search['data'].update(mode='recommendations',search_meta={'candidate_limit':3,'selected_count':3,'outcome':'found'})
        plan={'revision':1,'review_retry_count':0,'tasks':[parent,template]}
        plan,results,_,events=expand_ready(plan,{'guided_product':search},{},None,current_result=is_current_result,
                                             candidate_issue=candidate_issue,validate=validate_candidate_limits)
        children=[t for t in plan['tasks'] if t.get(SCOPE)]
        self.assertEqual(len(children),3);self.assertEqual(len({t['task_id'] for t in children}),3)
        from agent.candidates.fanout import scope_issues
        for i,task in enumerate(children):
            payload={**req,'task_id':task['task_id'],'run_id':f'fund-{i}','candidate_scope':task[SCOPE],
                     'upstream_results':project_candidate_input(task,results,1)}
            out=run_guided(payload,False)
            self.assertEqual(out['status'],'completed',out)
            self.assertEqual(len([r for r in out['data']['calculations'] if r['tool']=='calculate_deposit_maturity']),1)
            self.assertFalse(replay_fund(out));self.assertFalse(scope_issues(task,results,out,1))
            for m in out['data']['metrics']:
                if m['name']=='gross_interest_krw':self.assertEqual(m['value_kind'],'assumed')
            if i==1:
                # Corrupt only this worker's projected option, never sibling state.
                payload['upstream_results']['guided_product']['data']['candidates'][0]['selected_rate_option_id']='bad'
                self.assertEqual(run_guided(payload,False)['status'],'failed')
        self.assertEqual(len(results['guided_product']['data']['candidates']),3)
        self.assertEqual(results['guided_product']['data']['candidates'][1]['selected_rate_option_id'],'option-1')

if __name__=='__main__':unittest.main()
