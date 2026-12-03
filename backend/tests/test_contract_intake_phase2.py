"""Request-local report and authenticated read boundary tests, no LLM/DB."""
import unittest
from copy import deepcopy
from types import SimpleNamespace
from agent.supervisor.tools.contract_intake_phase2 import extract_report, profile_match, prepare_contract_context

PATH='financial_profile.holdings'
TEXT='저는 푸른 적금에 가입해서 월 30만원씩 납입하고 있습니다.'


class Budget:
    def __init__(self,allow=True):self.allow=allow;self.notes=[]
    def can_work(self,**kwargs):return self.allow
    def note(self,code,**kwargs):self.notes.append((code,kwargs))


def make_work(text=TEXT):
    return {'source':{'turn_id':'turn1','financial_profile':{},'consultation_context':{},'text':text},'observations':[],'tool_calls':0}


def make_supervisor(allow=True):return SimpleNamespace(budget=Budget(allow),max_tool_calls=4,ports=SimpleNamespace(get_profile_fields=lambda x:None))


def reader(rows, status='available'):
    return {'field_status':{PATH:status},'profile':{'financial_profile':{'holdings':rows}},'baseline_ref':'b1'}


class ContractIntakeTests(unittest.TestCase):
    def test_actual_report(self):
        r=extract_report(TEXT,'t')
        self.assertEqual(r['reported_name'],'푸른 적금');self.assertEqual(r['fields']['monthly_contribution_krw']['value'],300000)
        self.assertFalse(r['persist']);self.assertNotIn('holding_id',r)

    def test_hypothetical_and_future(self):
        for text in ('만약 푸른 적금에 가입했다면?', '푸른 적금에 가입할 예정입니다.', '푸른 적금 가입을 고민 중이에요.', '푸른 적금에 가입하지 않았어요.'):
            with self.subTest(text=text):self.assertIsNone(extract_report(text,'t'))

    def test_distinct_loan_principal(self):
        r=extract_report('전세대출 8천만원을 받았어요.','t')
        self.assertEqual(r['product_type'],'loan');self.assertEqual(r['fields']['original_principal_krw']['value'],80000000);self.assertNotIn('balance_krw',r['fields'])

    def test_policy_receiving(self):
        r=extract_report('청년내일저축계좌 지원금을 받고 있어요.','t')
        self.assertEqual(r['reported_status'],'receiving');self.assertEqual(r['product_type'],'policy')
        self.assertNotIn('amount_krw',r['fields'])

    def test_multiple_reports_not_auto_linked(self):
        self.assertIsNone(extract_report('A적금에 가입했어요. B적금에 가입했어요.','t'))

    def test_profile_not_loaded_not_missing(self):
        r=extract_report(TEXT,'t');self.assertEqual(profile_match(r,reader(None,'failed'))['status'],'unavailable')
        self.assertEqual(profile_match(r,reader([]))['status'],'no_matching_loaded_record')

    def test_duplicate_accounts(self):
        r=extract_report(TEXT,'t');rows=[{'holding_id':x,'product_name':'푸른적금'} for x in ('h1','h2')]
        match=profile_match(r,reader(rows));self.assertEqual(match['status'],'ambiguous');self.assertEqual(match['candidates'],[])

    def test_unique_name_only_possible(self):
        r=extract_report(TEXT,'t');m=profile_match(r,reader([{'holding_id':'h1','product_name':'푸른적금','monthly_contribution_krw':300000}]))
        self.assertEqual(m['status'],'possible_match');self.assertEqual(m['candidates'][0]['holding_id'],'h1')

    def test_conflicting_contract_not_overwritten(self):
        r=extract_report(TEXT,'t');m=profile_match(r,reader([{'holding_id':'h1','product_name':'푸른적금','monthly_contribution_krw':400000}]))
        self.assertEqual(m['status'],'conflict');self.assertIsNone(m['baseline_ref']);self.assertEqual(r['fields']['monthly_contribution_krw']['value'],300000)

    def test_public_lookup_has_only_public_fields(self):
        calls=[];work=make_work();sup=make_supervisor();before=deepcopy(work['source']['financial_profile'])
        def lookup(domain,target,fields):
            calls.append((domain,target,fields));return {'status':'matched','entity_ref':{'kind':'product_id','id':'p1'},'facts':[{'field':'rate_options','value':[{'base_rate':9.0}]}]}
        result=prepare_contract_context(sup,work,inspect_fn=lambda *a:reader([]),lookup_fn=lookup,latest_text_fn=lambda s:s['text'])
        r=result['records'][0];self.assertEqual(calls[0][1],{'kind':'product_name','name':'푸른 적금'});self.assertEqual(work['tool_calls'],2)
        self.assertEqual(r['profile_match']['status'],'no_matching_loaded_record');self.assertNotIn('annual_rate_pct',r['fields'])
        self.assertEqual(work['source']['financial_profile'],before)
        self.assertEqual(r['public_reference']['entity_ref']['id'],'p1')

    def test_failure_is_nonblocking(self):
        def fail(*args):raise RuntimeError('secret details')
        work=make_work();r=prepare_contract_context(make_supervisor(),work,inspect_fn=fail,lookup_fn=fail,latest_text_fn=lambda s:s['text'])['records'][0]
        self.assertEqual(r['profile_match']['status'],'unavailable');self.assertEqual(r['public_reference']['status'],'unavailable');self.assertEqual(r['fields']['monthly_contribution_krw']['value'],300000)
        self.assertNotIn('secret details',str(r))

    def test_budget_skip(self):
        def unexpected(*args):self.fail('must not call')
        work=make_work();r=prepare_contract_context(make_supervisor(False),work,inspect_fn=unexpected,lookup_fn=unexpected,latest_text_fn=lambda s:s['text'])['records'][0]
        self.assertEqual(work['tool_calls'],0);self.assertEqual(r['public_reference']['status'],'budget_skipped')

    def test_previous_read_reused(self):
        work=make_work();work['observations'].append({'name':'profile_agent','request':{'operation':'inspect','fields':[PATH]},'result':reader(None,'failed')})
        def unexpected(*args):self.fail('must not re-read')
        prepare_contract_context(make_supervisor(),work,inspect_fn=unexpected,lookup_fn=lambda *a:{'status':'not_found'},latest_text_fn=lambda s:s['text'])
        self.assertEqual(work['tool_calls'],1)

    def test_bank_name_separated(self):
        r=extract_report('푸른은행 희망적금에 가입했어요.','t')
        self.assertEqual(r['reported_institution'],'푸른은행');self.assertEqual(r['reported_name'],'희망적금')


if __name__=='__main__':unittest.main()
