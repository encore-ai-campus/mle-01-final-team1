import unittest
from hashlib import sha256
from types import SimpleNamespace
from uuid import uuid4
from agent.supervisor.tools.contract_intake import extract_report
from agent.profile.contract_registration import proposal_draft,make_suggestion,_prepare_payload,_same_request
from api.contract_suggestions import resolve_optional,_store,TTL

TEXT='저는 푸른 적금에 가입해서 월 30만원씩 납입하고 있습니다.'

def fixture(text=TEXT):
    r=extract_report(text,'turn1')
    if r:r.update(profile_match={'status':'no_matching_loaded_record','field_status':'available'},public_reference={'status':'not_found','facts':[]})
    return {'turn_id':'turn1','consultation_context':{'reported_contracts_v2':{'source_turn_id':'turn1','source_digest':sha256(text.encode()).hexdigest(),'records':[r] if r else []}},'workflow_report':{'status':'completed'}}

def snapshot(field='holdings',rows=None,version=3):return {'financial_profile':{field:[] if rows is None else rows,'version':version}}
def validator(domain,data):
    # Pure structural fixture. The real Profile validator is also called by the production adapter.
    assert domain=='financial_profile' and isinstance(next(iter(data.values())),list)

def suggestion():return make_suggestion(proposal_draft(fixture(),TEXT),snapshot(),'consultation_x',validate=validator)
def session(owner):return SimpleNamespace(owner=str(owner),consultation_id='consultation_x',continuation=None,snapshot={'advice_ref':'a'})

class RegistrationTests(unittest.TestCase):
    def test_named_active_user_report(self):
        d=proposal_draft(fixture(),TEXT);self.assertEqual(d['proposed_value']['monthly_contribution_krw'],300000);self.assertEqual(d['proposed_value']['status'],'active');self.assertNotIn('holding_id',d['proposed_value']);self.assertEqual(set(d['proposed_value']),set(d['field_source_refs']))
    def test_future_or_hypothetical(self):
        for t in ['만약 푸른 적금에 가입했다면?', '푸른 적금 가입을 고민 중이에요.', '푸른 적금에 가입했어요.']:
            with self.subTest(t=t):self.assertIsNone(proposal_draft(fixture(t),t))
    def test_source_digest_mismatch(self):self.assertIsNone(proposal_draft(fixture(),TEXT+' 다른 내용'))
    def test_private_match_ambiguous_or_unavailable(self):
        for status in ('possible_match','ambiguous','conflict','unavailable'):
            r=fixture();r['consultation_context']['reported_contracts_v2']['records'][0]['profile_match']['status']=status;self.assertIsNone(proposal_draft(r,TEXT))
    def test_catalog_rate_never_copied(self):
        r=fixture();r['consultation_context']['reported_contracts_v2']['records'][0]['public_reference']={'status':'matched','entity_ref':{'kind':'product_id','id':'p'},'facts':[{'field':'rate_options','value':[{'base_rate':9.9}]}]};d=proposal_draft(r,TEXT);self.assertNotIn('annual_rate_pct',d['proposed_value']);self.assertNotIn('product_ref',d['proposed_value'])
    def test_verified_identity_only(self):
        r=fixture();e={'kind':'product_id','id':'p'};r['consultation_context']['reported_contracts_v2']['records'][0]['public_reference']={'status':'matched','entity_ref':e,'facts':[{'field':'product_name','value':'푸른 적금','entity_ref':e,'status':'verified','source_kind':'catalog','evidence_ref':'pub'}]};d=proposal_draft(r,TEXT);self.assertEqual(d['proposed_value']['product_ref'],'p');self.assertEqual(d['field_source_refs']['product_ref']['source'],'catalog_identity_hint')
    def test_unknown_collection_not_empty(self):
        d=proposal_draft(fixture(),TEXT)
        for unknown in (None,{'financial_profile':None},{'financial_profile':{'version':3}},{'financial_profile':{'holdings':None}},{'financial_profile':{'version':3,'holdings':{}}}):
            with self.subTest(unknown=unknown):self.assertIsNone(make_suggestion(d,unknown,'c',validate=validator))
    def test_existing_same_name_or_unidentified_blocks(self):
        d=proposal_draft(fixture(),TEXT)
        for r in ({'product_name':'푸른적금'},{'product_name':None}):self.assertIsNone(make_suggestion(d,snapshot(rows=[r]),'c',validate=validator))
    def test_version_and_idempotent_server_id(self):
        s=suggestion();u=uuid4();a=_prepare_payload(u,s);b=_prepare_payload(u,s);self.assertEqual(a,b);self.assertEqual(a[2],3);self.assertTrue(a[4]['holding_id'].startswith('holding_'));self.assertNotEqual(a[4]['holding_id'],_prepare_payload(uuid4(),s)[4]['holding_id'])
    def test_forbidden_client_id_or_missing_source(self):
        s=suggestion();s['proposed_value']['holding_id']='injected';s['field_source_refs']['holding_id']={'source':'user_reported','quote':'id','turn_id':'t'}
        with self.assertRaises(ValueError):_prepare_payload(uuid4(),s)
        s=suggestion();s['field_source_refs'].pop('status')
        with self.assertRaises(ValueError):_prepare_payload(uuid4(),s)
    def test_same_request_checks_operation_payload_and_version(self):
        f,op,v,ref,p=_prepare_payload(uuid4(),suggestion());r={'domain':'financial','field_name':f,'operation':op,'expected_version':v,'proposed_value':p};self.assertTrue(_same_request(r,f,op,v,p));self.assertFalse(_same_request(r,f,'update',v,p));self.assertFalse(_same_request(r,f,op,v+1,p));self.assertFalse(_same_request(r,f,op,v,{**p,'status':'closed'}))
    def test_no_db_write_on_reject_and_no_continuation(self):
        u=uuid4();ss=session(u);s=suggestion();ref=s['suggestion_ref'];_store(ss)[ref]={'created_at':__import__('time').monotonic(),'suggestion':s,'registered_id':None,'receipt':None}
        def prohibited(*a,**k):raise AssertionError('must not call db')
        a=resolve_optional(ss,u,ref,'reject',register=prohibited,service_factory=prohibited);self.assertEqual(a['status'],'rejected');self.assertEqual(resolve_optional(ss,u,ref,'reject'),a);self.assertIsNone(ss.continuation);self.assertEqual(ss.snapshot,{'advice_ref':'a'})
    def test_owner_and_expiry(self):
        u=uuid4();ss=session(u);s=suggestion();ref=s['suggestion_ref'];_store(ss)[ref]={'created_at':__import__('time').monotonic()-TTL-1,'suggestion':s,'registered_id':None,'receipt':None}
        with self.assertRaises(ValueError):resolve_optional(ss,uuid4(),ref,'approve')
        with self.assertRaises(ValueError):resolve_optional(ss,u,ref,'approve')
    def test_approval_replay_and_failure_nonblocking(self):
        u=uuid4();ss=session(u);s=suggestion();ref=s['suggestion_ref'];_store(ss)[ref]={'created_at':__import__('time').monotonic(),'suggestion':s,'registered_id':None,'receipt':None};calls=[]
        def register(user,proposal):calls.append('register');self.assertEqual(proposal['expected_version'],3);return {'change_id':'db1','status':'pending'}
        class Service:
            def __init__(self,authenticated_user_id):self.user=authenticated_user_id
            def approve_change_request(self,change):calls.append('approve');return {'status':'approved','new_version':4}
        a=resolve_optional(ss,u,ref,'approve',register=register,service_factory=Service);b=resolve_optional(ss,u,ref,'approve',register=register,service_factory=Service);self.assertEqual(a,b);self.assertEqual(calls,['register','approve']);self.assertIsNone(ss.continuation)
    def test_registration_error_does_not_clear_advice(self):
        u=uuid4();ss=session(u);s=suggestion();ref=s['suggestion_ref'];_store(ss)[ref]={'created_at':__import__('time').monotonic(),'suggestion':s,'registered_id':None,'receipt':None}
        def register(*a):raise ValueError('PROFILE_VERSION_CONFLICT')
        with self.assertRaises(ValueError):resolve_optional(ss,u,ref,'approve',register=register,service_factory=lambda **k:object())
        self.assertEqual(ss.snapshot,{'advice_ref':'a'});self.assertIsNone(ss.continuation);self.assertIsNone(_store(ss)[ref]['receipt'])

if __name__=='__main__':unittest.main()
