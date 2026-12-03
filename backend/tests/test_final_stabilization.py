"""Final A-C targeted regressions. No actual DB, LLM, or network access."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace, ModuleType
from unittest.mock import patch
import csv
import sys
import unittest

from agent.reported_contract_state import split_clauses, current_status_quote
from agent.supervisor.tools.contract_intake_phase2 import extract_report
from agent.profile.contract_registration_phase3 import proposal_draft
from agent.consultation_scope import extract_registry, update_context, project_inputs, candidate_quotes_isolated
from agent.partial_fund_phase3 import preserve_terminal_outputs
from agent.partial_followup_final import missing_user_fields
from agent.retrieval_contract import fact_matches_target
from agent.nodes.consultation_presentation_phase3 import build_coverage
from api.consultation_followup_final import prepare_turn, commit_turn, is_optional
from agent.tests.dev_evaluation import api_boundary_final as audit
from agent.tests.dev_evaluation.runtime import invoke_with_evaluation
from test_partial_fund_phase3 import fixture as fund_fixture, current
from test_contract_registration_phase3 import fixture as registration_fixture
from test_consultation_scope_phase1 import GOALS


class IntakeTests(unittest.TestCase):
    def test_negative_past_and_hypothetical_never_suggest(self):
        for text in ('푸른 적금에 가입했지만 현재 가입 중이 아닙니다.',
                     '푸른 적금에 가입해 있지 않습니다.',
                     '푸른 적금에 가입해 있었어요.',
                     '푸른 적금에 가입해 있는데 이미 만기가 지났어요.',
                     '친구가 푸른 적금에 가입해서 납입하고 있습니다.',
                     '만약 푸른 적금에 가입했다면?'):
            with self.subTest(text=text):
                self.assertIsNone(extract_report(text,'t'))
                self.assertIsNone(proposal_draft(registration_fixture(text),text))
    def test_active_and_planned_termination_not_confused(self):
        text='저는 푸른 적금에 가입해서 월 30만원씩 납입하고 있습니다. 해지할지 비교해 주세요.'
        self.assertIsNotNone(current_status_quote('savings',text))
    def test_number_clauses(self):
        text='저는 푸른 적금에 가입해서 월 300,000원씩 납입하고 있습니다, 약정 금리 5.5%입니다.'
        self.assertEqual(len(split_clauses(text)),2)
        f=extract_report(text,'t')['fields'];self.assertEqual(f['monthly_contribution_krw']['value'],300000);self.assertEqual(f['annual_rate_pct']['value'],5.5)
    def test_explicit_new_amount_not_existing(self):
        text='기존 푸른 적금에 가입해서 월 30만원씩 납입하고 있습니다. 신규 적금은 월 20만원씩 넣고 싶어요.'
        r=extract_registry(text,'t');s={'consultation_context':{'scoped_registry':r}};t={'agent':'fund','candidate_source_task_id':'p','scenario_id':None}
        v=project_inputs(s,t,{'monthly_contribution_krw':{'value':300000},'term_months':{'value':24},'annual_rate_pct':{'value':3}})
        self.assertEqual(v['monthly_contribution_krw']['value'],200000);self.assertNotIn('term_months',v);self.assertNotIn('annual_rate_pct',v);self.assertTrue(candidate_quotes_isolated(s,t))
    def test_incomplete_holding_without_new_amount_isolated(self):
        r=extract_registry('푸른 적금에 가입해서 월 30만원씩 납입하고 있습니다. 신규 적금도 추천해주세요.','t')
        s={'consultation_context':{'scoped_registry':r}};t={'agent':'fund','candidate_source_task_id':'p','scenario_id':None}
        self.assertTrue(candidate_quotes_isolated(s,t));self.assertNotIn('monthly_contribution_krw',project_inputs(s,t,{'monthly_contribution_krw':{'value':300000}}))
    def test_natural_resume_preserves_goal_and_provenance(self):
        r=extract_registry(GOALS,'original');s={'phase':'waiting_for_user','turn_id':'next','consultation_context':{'original_query':GOALS,'scoped_registry':r},'pending_input':[{'id':'q','status':'resolved','target':'fund','answers':{'term_months':24}}]}
        new=update_context(s,'독립은 2년 뒤예요.')['scoped_registry'];self.assertEqual(new,r)
    def test_named_goal_update_only_with_resolved_answer(self):
        r=extract_registry(GOALS,'original');s={'phase':'waiting_for_user','turn_id':'next','consultation_context':{'original_query':GOALS,'scoped_registry':r},'pending_input':[{'id':'q','status':'resolved','target':'fund','question':'독립 기간 확인','answers':{'term_months':36}}]}
        new=update_context(s,'독립은 3년 뒤예요.')['scoped_registry'];g=next(g for g in r['goals'] if g['label']=='독립');self.assertEqual(new['goals'],r['goals']);self.assertEqual(new['facts'][g['term_ref']]['value'],36);self.assertEqual(new['facts'][g['term_ref']]['source_turn_id'],'next')
        self.assertEqual(r['facts'][g['term_ref']]['value'],24)
    def test_new_turn_does_not_reuse_old_goal_registry(self):
        s={'phase':'planning','turn_id':'next','consultation_context':{'original_query':GOALS,'scoped_registry':extract_registry(GOALS,'original')}}
        self.assertNotIn('scoped_registry',update_context(s,'안녕하세요.'))


class ExecutionTests(unittest.TestCase):
    def test_partial_followup_keeps_verified_projection_and_required_fields(self):
        s,o=fund_fixture();p,d=preserve_terminal_outputs(s,[o],current_result=current,verify=lambda *args:[])
        self.assertEqual(p[0]['status'],'completed');self.assertEqual(p[0]['needed_fields'],[])
        self.assertEqual(missing_user_fields(s['execution_plan']['tasks'][0],p[0]),['annual_rate_pct'])
        self.assertEqual(p[0]['data']['calculations'][0]['alias'],'good');self.assertEqual(o['status'],'needs_input')
    def test_candidate_catalog_fields_not_reasked(self):
        s,o=fund_fixture();p,_=preserve_terminal_outputs(s,[o],current_result=current,verify=lambda *args:[])
        t={**s['execution_plan']['tasks'][0],'candidate_source_task_id':'p'};self.assertEqual(missing_user_fields(t,p[0]),[])
    def test_failed_internal_sources_not_questions(self):
        s,o=fund_fixture();o['data']['missing_requirements'][0]['source']='supervisor'
        p,_=preserve_terminal_outputs(s,[o],current_result=current,verify=lambda *args:[])
        self.assertEqual(missing_user_fields(s['execution_plan']['tasks'][0],p[0]),[])
    def test_nonterminal_partial_never_promoted(self):
        s,o=fund_fixture();s['execution_plan']['tasks'].append({'task_id':'next','depends_on':['f']});p,d=preserve_terminal_outputs(s,[o],current_result=current,verify=lambda *args:[]);self.assertEqual(p,[o]);self.assertFalse(d)
    def test_exact_normalized_target_and_domain(self):
        t={'kind':'product_name','name':'푸른 정기적금','institution_name':'푸른 은행'};f={'entity_ref':{'kind':'product_id','id':'p1'},'target_name':'푸른정기적금','institution_name':'푸른은행'}
        self.assertTrue(fact_matches_target(t,f));self.assertFalse(fact_matches_target(t,{**f,'institution_name':'다른은행'}));self.assertFalse(fact_matches_target(t,{**f,'entity_ref':{'kind':'policy_id','id':'p1'}}))
        self.assertTrue(fact_matches_target({'kind':'holding_id','id':'h1'},{'entity_ref':{'kind':'holding_id','id':'h1'}}))
    def coverage(self,facts,visible):
        t={'task_id':'p','agent':'product','scenario_id':None,'status':'completed','search_spec':{'mode':'mixed','targets':[{'kind':'product_name','name':'푸른 적금'}],'fact_fields':['rate_options','product_name']}}
        items={'C':{'kind':'C','payload':{'source_task_id':'p'}},'M':{'kind':'M','payload':{'source_task_id':'p'}}}
        for i,f in enumerate(visible):items[f'F{i}']={'kind':'F','payload':{'source_task_id':'p',**f}}
        r=SimpleNamespace(accepted={'p':{'data':{'mode':'mixed','search_meta':{'outcome':'found'},'facts':facts}}},items=items,blocked={},omissions=[],scenarios=[],general=False)
        return build_coverage({'execution_plan':{'tasks':[t]}},r)['status']
    def test_mixed_requires_requested_fact_not_candidate_metric(self):self.assertEqual(self.coverage([],[]),'partial')
    def test_mixed_visible_exact_fields(self):
        facts=[{'fact_id':f,'field':f,'entity_ref':{'kind':'product_id','id':'p1'},'target_name':'푸른적금','status':'verified','value':'verified'} for f in ('rate_options','product_name')]
        self.assertEqual(self.coverage(facts,facts),'covered');self.assertEqual(self.coverage(facts,facts[:1]),'partial')
    def test_mixed_no_cross_entity_field_merge(self):
        facts=[{'fact_id':f,'field':f,'entity_ref':{'kind':'product_id','id':str(i)},'target_name':'푸른적금','status':'verified','value':'verified'} for i,f in enumerate(('rate_options','product_name'))]
        self.assertEqual(self.coverage(facts,facts),'partial')


class FakeSession:
    """Fixture for the existing _Session prepare/commit interface, not actual persistence."""
    def __init__(self):
        self.continuation={'consultation_context':{'original_query':GOALS,'scoped_registry':extract_registry(GOALS,'original'),'scoped_original_turn_id':'original'},'optional_partial_followup':True}
        self.partial_answers={'q':{'term_months':24}};self.snapshot=None;self.calls=[]
    def prepare_turn(self,question,**kw):
        self.calls.append(deepcopy(self.continuation));return {'consultation_context':{'original_query':GOALS if self.continuation else question}},{}
    def commit(self,question,result,response,**kw):
        self.calls.append(deepcopy(result))
        if result['phase']=='waiting_for_user':self.continuation={'pending_input':deepcopy(result.get('pending_input',[]))}
        else:self.continuation=None


class SessionTests(unittest.TestCase):
    def test_explicit_resume_preserves_original_registry(self):
        s=FakeSession();ctx,_=prepare_turn(s,'독립은 2년 뒤예요.',clarification_reply=True);self.assertEqual(ctx['consultation_context']['scoped_registry'],s.continuation['consultation_context']['scoped_registry'])
    def test_new_question_does_not_enter_optional_followup(self):
        s=FakeSession();before=deepcopy(s.continuation);state,_=prepare_turn(s,'다른 상품을 추천해주세요.');self.assertIsNone(s.calls[-1]);self.assertEqual(s.continuation,before);self.assertNotIn('scoped_registry',state['consultation_context'])
    def test_partial_commit_retains_followup_without_replay(self):
        s=FakeSession();r={'phase':'completed','workflow_report':{'status':'partial','partial_followup':'available'},'pending_input':[{'id':'q','status':'pending'}],'final_advice':{'advice_id':'a','summary':'확인된 결과'}}
        commit_turn(s,'질문',r,{'answer':'확인된 결과'});self.assertTrue(is_optional(s));self.assertEqual(s.continuation['pending_input'],r['pending_input']);self.assertNotIn('verified_state',s.snapshot);self.assertEqual(r['phase'],'completed')
    def test_partial_intake_keeps_optional_flag(self):
        s=FakeSession();r={'phase':'waiting_for_user','workflow_report':{'status':'waiting_for_user','intake_only':True},'pending_input':[{'id':'q','status':'pending'}]}
        commit_turn(s,'답변',r,{'answer':'추가 확인'},clarification_reply=True);self.assertTrue(is_optional(s))


class AuditTests(unittest.TestCase):
    def test_event_allowlist_and_no_values(self):
        self.assertEqual(audit.safe_event('profile_registration','suggested',1),{'event':'profile_registration','status':'suggested','count':1});self.assertIsNone(audit.safe_event('profile_registration','private text'));self.assertIsNone(audit.safe_event('secret','approved'))
    def test_sink_defers_single_export(self):
        name='agent.tests.dev_evaluation.collector';m=ModuleType(name);calls=[];m.export_turn=lambda *args:calls.append(args)
        with patch.dict(sys.modules,{name:m}),patch.dict('os.environ',{'APP_ENV':'development'}):
            got=[];state={'turn_id':'t'};r=invoke_with_evaluation(lambda state,config:{'phase':'completed'},state,{},evaluation_sink=lambda *args:got.append(args));self.assertEqual(r,{'phase':'completed'});self.assertEqual(len(got),1);self.assertEqual(calls,[])
    def test_api_events_publish_after_envelope_and_link_approval(self):
        prefix='agent.tests.dev_evaluation.';mod=ModuleType(prefix+'collector');calls=[]
        with TemporaryDirectory() as root:
            path=Path(root)/'turn.xlsx';mod.export_turn=lambda *args:(calls.append(args) or (path,path.with_suffix('.csv')))
            s=SimpleNamespace();result={'workflow_report':{'status':'partial','partial_followup':'available'}};envelope={'status':'partial','response':{'answer':'verified'},'execution':{'profile_registration':{'status':'suggested','count':1}},'profile_registration_suggestions':[{'change_id':'suggestion_test','proposed_value':{'private':'value'}}]}
            with patch.dict(sys.modules,{mod.__name__:mod}),patch.object(audit,'enabled',return_value=True):
                audit.finish_turn(s,[],{},result,envelope);self.assertEqual(len(calls),1);report=calls[0][1]['workflow_report'];self.assertIn({'event':'profile_registration','status':'suggested','count':1},report['api_events']);self.assertNotIn('private',str(report));self.assertNotIn('api_events',result['workflow_report'])
                with patch.object(audit,'_append_summary',return_value=True) as append:
                    audit.approval_event(s,'suggestion_test','contract_approval','approved');audit.approval_event(s,'suggestion_test','contract_approval','approved');self.assertEqual(append.call_count,1)
    def test_csv_append_only_existing_root_and_schema(self):
        prefix='agent.tests.dev_evaluation.';e=ModuleType(prefix+'excel_exporter');m=ModuleType(prefix+'summary_sheet');m.SUMMARY_HEADERS=('a','b','c')
        with TemporaryDirectory() as root,TemporaryDirectory() as outside:
            e.ROOT=Path(root);p=e.ROOT/'turn_summary.csv';p.write_text('a,b,c\noriginal,answer,\n',encoding='utf-8-sig');q=Path(outside)/p.name;q.write_text('a,b,c\n',encoding='utf-8-sig')
            with patch.dict(sys.modules,{e.__name__:e,m.__name__:m}):
                self.assertTrue(audit._append_summary(p,'contract_approval','approved'));self.assertFalse(audit._append_summary(q,'contract_approval','approved'))
            with p.open(encoding='utf-8-sig',newline='') as f:records=list(csv.reader(f))
            self.assertEqual(records[1],['original','answer','']);self.assertEqual(records[2][0],'API contract_approval');self.assertIn('approved',records[2][1])


if __name__=='__main__':unittest.main()
