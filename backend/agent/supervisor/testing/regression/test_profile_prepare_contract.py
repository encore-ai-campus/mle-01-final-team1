"""Contract tests for Profile-Memory v1.0 adapter. No LLM, DB or network calls."""
import unittest
from copy import deepcopy

from agent.supervisor.engine.semantic_contracts import ContractError, Requirement, Route, Selection, Template, Turn
from agent.supervisor.planning.semantic.composer import compose
from agent.supervisor.context.profile.profile_contract import VERSION, prepare_request, decode_response
from agent.supervisor.engine.execution.prepared_runtime import seed_facts

SAVING = 'template:saving_recommendation'
DEPOSIT = 'template:deposit_allocation'
INCOME = 'financial_profile.monthly_net_income_krw'
CAT = {
    'saving_recommendation': Template('saving_recommendation', 'saving', 'saving',
        requirements=(Requirement('monthly_contribution_krw','amount'),Requirement('term_months','term','months')),
        reads=(INCOME,)),
    'deposit_allocation': Template('deposit_allocation','deposit','deposit',
        requirements=(Requirement('term_months','term','months'),),reads=(INCOME,)),
    'policy_eligibility': Template('policy_eligibility','policy','policy',reads=(INCOME,)),
}


class Validator:
    def validate_value(self, field, value):
        if type(value) is not int or value < 0: raise ValueError('invalid')
        return value


def request(*ids, q='월 50만원씩 2년 적금과 정책 추천', reference='', policy='', optout=''):
    choices=tuple(Selection(tid,q,tid,reference=reference,memory_policy=policy) for tid in ids)
    return compose(Turn('c','t',q),Route('template',choices,memory_opt_out=optout),CAT)


def response(req, **kw):
    return {'contract_version':VERSION,'request_id':req['request_id'],'consultation_id':req['consultation_id'],'turn_id':req['turn_id'],
            'status':'ready','resolved_information':[],'missing_information':[],'memory_context':[],'pending_questions':[],'profile_updates':[],**kw}


def row(scope, field, value, source='current_message', ref='t', quote=''):
    return {'scope':scope,'field':field,'value':value,'source':source,'source_ref':ref,**({'quote':quote} if quote else {})}


class PrepareContractTests(unittest.TestCase):
    def setUp(self): self.v=Validator();self.req=request('saving_recommendation')
    def decode(self,raw,**kwargs):return decode_response(self.req,raw,self.v,**kwargs)
    def test_wire_scopes_and_dedup(self):
        r=prepare_request(request('saving_recommendation','policy_eligibility'))
        self.assertEqual(r['operation'],'prepare_context');self.assertEqual(r['contract_version'],VERSION)
        self.assertEqual(len(r['required_fields']),2);self.assertEqual(len(r['optional_fields']),1)
        self.assertEqual(len(r['optional_fields'][0]['consumers']),2)
        self.assertFalse(r['memory_required']);self.assertFalse(r['allow_long_term_memory'])
        self.assertNotIn('allow_persistent_update',r)
    def test_distinct_terms_are_not_flattened(self):
        r=prepare_request(request('saving_recommendation','deposit_allocation'))
        self.assertEqual({f['scope'] for f in r['required_fields'] if f['field']=='term_months'},{SAVING,DEPOSIT})
    def test_history_policies_and_optout(self):
        for policy in ('if_relevant','required'):
            q='지난번 적금과 비교';r=prepare_request(request('saving_recommendation',q=q,reference='지난번 적금',policy=policy))
            self.assertEqual(r['memory_policy'],policy);self.assertEqual(r['memory_required'],policy=='required')
        r=prepare_request(request('saving_recommendation',q='지난번 적금은 기억 쓰지 마',reference='지난번 적금',policy='required',optout='기억 쓰지 마'))
        self.assertFalse(r['allow_long_term_memory'])
    def test_response_identity(self):
        with self.assertRaises(ContractError):self.decode(response(self.req,turn_id='wrong'))
    def test_valid_current_quote(self):
        r=self.decode(response(self.req,resolved_information=[row(SAVING,'term_months',24,quote='2년')]))
        self.assertEqual(r['resolved'][(SAVING,'term_months')]['value'],24)
        self.assertEqual(r['source_quotes'][(SAVING,'term_months')],'2년')
    def test_fabricated_current_quote(self):
        with self.assertRaises(ContractError):self.decode(response(self.req,resolved_information=[row(SAVING,'term_months',24,quote='3년')]))
    def test_no_seed_overwrite(self):
        seed={(SAVING,'term_months'):row(SAVING,'term_months',24,source='validated_session')}
        with self.assertRaises(ContractError):self.decode(response(self.req,resolved_information=[row(SAVING,'term_months',12,quote='2년')]),seed=seed)
    def test_structured_answer_cannot_change(self):
        a=[{'scope':SAVING,'field':'term_months','value':24,'question_id':'q'}]
        with self.assertRaises(ContractError):self.decode(response(self.req,resolved_information=[row(SAVING,'term_months',12,source='user_confirmation',ref='q')]),validated_answers=a)
    def test_committed_profile_update(self):
        key=('authenticated_profile',INCOME);seed={key:row(*key,2500000,source='authenticated_profile')}
        receipt={'field':INCOME,'value':4000000,'status':'updated','source_ref':'commit:1'}
        r=self.decode(response(self.req,resolved_information=[row(*key,4000000,source='authenticated_profile',ref='profile:2')],profile_updates=[receipt]),seed=seed)
        self.assertEqual(r['profile_updates'],{INCOME:4000000});self.assertFalse(r['profile_overlays'])
    def test_unconfirmed_profile_update_rejected(self):
        key=('authenticated_profile',INCOME);seed={key:row(*key,2500000,source='authenticated_profile')}
        with self.assertRaises(ContractError):self.decode(response(self.req,resolved_information=[row(*key,4000000,source='authenticated_profile')]),seed=seed)
    def test_failed_save_can_be_consultation_overlay(self):
        key=('authenticated_profile',INCOME);seed={key:row(*key,2500000,source='authenticated_profile')}
        r=self.decode(response(self.req,resolved_information=[row(*key,4000000,quote='월급 400만원')],profile_updates=[{'field':INCOME,'value':4000000,'status':'failed','source_ref':'write:failed'}]),seed=seed,latest_user_message='월급 400만원이에요')
        self.assertEqual(r['profile_overlays'],{INCOME:4000000});self.assertFalse(r['profile_updates'])
    def test_optional_gap_does_not_authorize_question(self):
        with self.assertRaises(ContractError):self.decode(response(self.req,status='waiting_for_user',missing_information=[{'scope':'authenticated_profile','field':INCOME,'status':'missing'}],pending_questions=[{'scope':'authenticated_profile','fields':[INCOME],'question':'소득?'}]))
    def test_required_gap_questions_get_server_ids(self):
        r=self.decode(response(self.req,status='waiting_for_user',missing_information=[{'scope':SAVING,'field':'term_months','status':'missing'}],pending_questions=[{'id':'agent-id','scope':SAVING,'fields':['term_months'],'question':'기간?'}]))
        self.assertEqual(r['status'],'needs_user_input');self.assertNotEqual(r['questions'][0]['id'],'agent-id')
    def test_old_preference_not_accepted(self):
        req=request('saving_recommendation',q='지난번 적금과 비교',reference='지난번 적금',policy='required')
        mem={'scope':SAVING,'retrieval_status':'found','reference_status':'resolved','reference_summary':'이전 상담',
            'items':[{'source_ref':'m','memory_type':'user_preference','usage':'preference_only','origin':'memory','content':'기본금리'}]}
        with self.assertRaises(ContractError):decode_response(req,response(req,memory_context=[mem]),self.v)
    def test_ambiguous_shared_fact_not_seeded(self):
        req=request('saving_recommendation','deposit_allocation');source={'turn_id':'t','consultation_context':{'facts':{'term_months':{'value':24,'source':'user_reported'}}}}
        seed,_=seed_facts(req,source,self.v)
        self.assertNotIn((SAVING,'term_months'),seed);self.assertNotIn((DEPOSIT,'term_months'),seed)


if __name__=='__main__':unittest.main()
