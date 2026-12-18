"""Synthetic recovery regression tests; no live services or financial profile writes."""
import unittest
from copy import deepcopy

from agent.consultation.recovery import (
    bind_maturity_candidate, blocked_fund_tasks, catalog_period_not_user_input,
    diagnostic_code, execution_diagnostics, resolved_answers,
    selected_option_period, shared_question_applies, task_diagnostics, task_index,
)


def fixture():
    parent = {'task_id': 'new', 'agent': 'product', 'scenario_id': 'switch', 'status': 'completed', 'run_id': 'run_search',
              'depends_on': [], 'search_spec': {'mode': 'recommendations'}}
    a = {'task_id': 'candidate_a', 'agent': 'fund', 'scenario_id': 'switch', 'status': 'needs_input',
         'objective': 'same monthly amount for alternatives', 'depends_on': ['new'], 'candidate_source_task_id': 'new',
         'candidate_scope': {'template_task_id': 'maturity', 'source_task_id': 'new', 'source_run_id': 'run_search',
                             'plan_revision': 2, 'candidate_id': 'a', 'rate_option_id': 'rate_a'}}
    b = deepcopy(a)
    b['task_id'] = 'candidate_b'; b['candidate_scope'].update(candidate_id='b', rate_option_id='rate_b')
    c = deepcopy(b); c['task_id'] = 'candidate_other'; c['scenario_id'] = 'keep'
    candidate = {'candidate_id': 'a', 'product_type': 'savings', 'selected_rate_option_id': 'rate_a', 'disclosure_id': 'd',
                 'evidence_refs': ['public_ref'], 'availability': 'unknown',
                 'key_attributes': {'rate_options': [{'rate_option_id': 'rate_a', 'disclosure_id': 'd',
                                      'term_months': {'value': 12, 'unit': 'month', 'evidence_ref': 'public_ref'}}]}}
    out = {'task_id': 'new', 'scenario_id': 'switch', 'run_id': 'run_search', 'status': 'completed', 'plan_revision': 2,
           'data': {'candidates': [candidate]}, 'evidence_refs': ['public_ref']}
    q = {'id': 'q1', 'target': 'candidate_a', 'scenario_id': 'switch', 'status': 'resolved',
         'question': '월 저축 가능액 정보를 확인해 주세요.', 'fields': ['monthly_contribution_krw'],
         'answers': {'monthly_contribution_krw': 200000}}
    state = {'execution_plan': {'revision': 2, 'tasks': [parent, a, b, c]}, 'agent_results': {'new': out}, 'pending_input': [q]}
    return state, a, b, c, candidate, q


def valid_current(out, parent, revision):
    return bool(out and out['task_id'] == parent['task_id'] and out['run_id'] == parent['run_id']
                and out['plan_revision'] == revision and out['scenario_id'] == parent['scenario_id'])


def no_issue(parent, out):
    return None


class RecoveryTests(unittest.TestCase):
    def test_siblings_receive_one_resolved_generic_answer(self):
        s,a,b,c,_,q = fixture()
        self.assertTrue(shared_question_applies(q,b,task_index(s)))
        self.assertEqual(resolved_answers(s,b), {'q1': {'monthly_contribution_krw': 200000}})
        self.assertEqual(resolved_answers(s,c), {})

    def test_manual_question_not_broadcast(self):
        s,a,b,c,_,q = fixture()
        q['question'] = 'How much will you contribute specifically to product A?'
        self.assertFalse(shared_question_applies(q,b,task_index(s)))
        self.assertEqual(resolved_answers(s,b), {})
        self.assertIn('q1',resolved_answers(s,a))

    def test_no_term_or_mixed_field_sharing(self):
        s,a,b,c,_,q = fixture()
        q.update(fields=['term_months'], question='희망 저축 또는 예치 기간 정보를 확인해 주세요.', answers={'term_months':12})
        self.assertFalse(shared_question_applies(q,b,task_index(s)))
        q.update(fields=['monthly_contribution_krw','term_months'], answers={'monthly_contribution_krw': 200000,'term_months':12})
        self.assertFalse(shared_question_applies(q,b,task_index(s)))

    def test_no_reuse_when_template_or_source_run_changes(self):
        s,a,b,c,_,q = fixture()
        b['candidate_scope']['source_run_id'] = 'other_run'
        self.assertEqual(resolved_answers(s,b), {})
        b['candidate_scope']['source_run_id'] = 'run_search'
        b['objective'] = 'different budget'
        self.assertEqual(resolved_answers(s,b), {})

    def test_selected_option_period(self):
        s,a,*_ = fixture()
        self.assertEqual(selected_option_period(a,s,current_result=valid_current,candidate_issue=no_issue),12)
        output = {'data': {'missing_requirements': [{'field':'term_months','tool':'calculate_savings_maturity','source':'input'}]}}
        self.assertTrue(catalog_period_not_user_input('term_months',output,a,s,current_result=valid_current,candidate_issue=no_issue))
        self.assertFalse(catalog_period_not_user_input('horizon_months',output,a,s,current_result=valid_current,candidate_issue=no_issue))
        output['data']['missing_requirements'][0]['tool'] = 'allocate_goal_schedule'
        self.assertFalse(catalog_period_not_user_input('term_months',output,a,s,current_result=valid_current,candidate_issue=no_issue))

    def test_stale_or_unverified_term_never_recognized(self):
        s,a,_,_,candidate,_ = fixture()
        s['agent_results']['new']['run_id'] = 'stale'
        self.assertIsNone(selected_option_period(a,s,current_result=valid_current,candidate_issue=no_issue))
        s['agent_results']['new']['run_id'] = 'run_search'
        candidate['key_attributes']['rate_options'][0]['term_months']['evidence_ref'] = 'unverified'
        self.assertIsNone(selected_option_period(a,s,current_result=valid_current,candidate_issue=no_issue))
        candidate['key_attributes']['rate_options'][0]['term_months']['evidence_ref'] = 'public_ref'
        self.assertIsNone(selected_option_period(a,s,current_result=valid_current,candidate_issue=lambda *_:'invalid'))

    def test_public_fact_failure_recovery_hint_without_mutation(self):
        s,a,b,c,_,_ = fixture()
        facts={'task_id':'facts','agent':'product','status':'failed','scenario_id':None,'depends_on':[],
               'search_spec':{'mode':'facts','targets':[{'kind':'product_name','name':'fixture'}]}}
        s['execution_plan']['tasks'].append(facts)
        a['status']='skipped'; a['depends_on'].append('facts')
        before=deepcopy(s)
        self.assertEqual(blocked_fund_tasks(s),[{'task_id':'candidate_a','scenario_id':'switch','failed_public_facts':['facts']}])
        self.assertEqual(s,before)
        facts['search_spec']['targets']=[{'kind':'holding_id','id':'private'}]
        self.assertEqual(blocked_fund_tasks(s),[])
        facts['search_spec']={'mode':'recommendations'}
        self.assertEqual(blocked_fund_tasks(s),[])

    def test_no_recommendation_failure_recovery_hint(self):
        s,a,*_ = fixture()
        a['status']='skipped'; s['execution_plan']['tasks'][0]['status']='failed'
        self.assertEqual(blocked_fund_tasks(s),[])

    def test_maturity_repair_with_exact_candidate(self):
        s,a,_,_,candidate,_ = fixture()
        req={'candidate_scope': a['candidate_scope'], 'plan_revision':2}
        entry={'candidate':candidate,'current_search':True,'source_task_id':'new','source_run_id':'run_search','issue':None}
        args={'monthly_contribution_krw':{'quote':'20만원'},'contribution_timing':'end'}
        before=deepcopy(args)
        repaired,changed=bind_maturity_candidate(req,{'new/run_search/a':entry},'calculate_savings_maturity',args)
        self.assertTrue(changed)
        self.assertEqual(repaired['candidate_terms']['candidate_ref'],'new/run_search/a')
        self.assertEqual(repaired['candidate_terms']['rate_option_id'],'rate_a')
        self.assertEqual(repaired['candidate_terms']['monthly_contribution_krw'],before['monthly_contribution_krw'])
        self.assertNotIn('term_months',repaired['candidate_terms'])
        self.assertNotIn('tax_rate_pct',repaired['candidate_terms'])
        self.assertEqual(args,before)

    def test_maturity_repair_keeps_option_terms_and_never_guesses_amount(self):
        s,a,_,_,candidate,_ = fixture()
        req={'candidate_scope': a['candidate_scope'], 'plan_revision':2}
        entry={'candidate':candidate,'current_search':True,'source_task_id':'new','source_run_id':'run_search','issue':None}
        # Never guess an amount, another candidate, or an unknown argument.
        for args in [{'contribution_timing':'end'}, {'candidate_terms':{'candidate_ref':'other'}},
                     {'monthly_contribution_krw':{'quote':'20만원'},'candidate_ref':'new/run_search/b'},
                     {'monthly_contribution_krw':{'quote':'20만원'},'rate_option_id':'other-option'},
                     {'monthly_contribution_krw':{'quote':'20만원'},'goal_amount_krw':{'quote':'1000만원'}},
                     {'monthly_contribution_krw':{'quote':'20만원'},'contribution_timing':'sometime'}]:
            self.assertEqual(bind_maturity_candidate(req,{'new/run_search/a':entry},'calculate_savings_maturity',args),(args,False))
        # The assigned option is the evidence for rate/interest: a model copy is dropped,
        # restated identity is accepted when it matches the scope, and nulls are ignored.
        args={'monthly_contribution_krw':{'quote':'20만원'},'annual_rate_pct':{'quote':'5%'},'interest_type':'compound',
              'candidate_ref':'new/run_search/a','rate_option_id':a['candidate_scope']['rate_option_id'],'kind':'savings',
              'tax_rate_pct':None,'contribution_timing':None}
        repaired,changed=bind_maturity_candidate(req,{'new/run_search/a':entry},'calculate_savings_maturity',args)
        self.assertTrue(changed)
        self.assertEqual(set(repaired['candidate_terms']),{'candidate_ref','kind','rate_option_id','rate_basis','monthly_contribution_krw'})
        # A missing amount comes only from this consultation's validated user fact.
        fact={'value':200000,'source':'user_reported','quote':'20만원'}
        repaired,changed=bind_maturity_candidate({**req,'consultation_inputs':{'monthly_contribution_krw':fact}},{'new/run_search/a':entry},'calculate_savings_maturity',{})
        self.assertTrue(changed)
        self.assertEqual(repaired['candidate_terms']['monthly_contribution_krw'],{'ref':'consultation.monthly_contribution_krw.value'})
        # An omitted timing (documented month-end default) and a restated term (checked
        # against the option by the adapter) are wrapped for the assigned candidate.
        for args in [{'monthly_contribution_krw':{'quote':'20만원'}},
                     {'monthly_contribution_krw':{'quote':'20만원'},'contribution_timing':'end','term_months':{'quote':'24개월'}}]:
            repaired,changed=bind_maturity_candidate(req,{'new/run_search/a':entry},'calculate_savings_maturity',args)
            self.assertTrue(changed)
            self.assertEqual(repaired['candidate_terms']['candidate_ref'],'new/run_search/a')
            self.assertEqual({k:v for k,v in repaired['candidate_terms'].items() if k in args},args)
        args={'monthly_contribution_krw':{'quote':'20만원'},'contribution_timing':'end'}
        self.assertEqual(bind_maturity_candidate(req,{'new/run_search/b':entry},'calculate_savings_maturity',args),(args,False))
        req['plan_revision']=3
        self.assertEqual(bind_maturity_candidate(req,{'new/run_search/a':entry},'calculate_savings_maturity',args),(args,False))


    def test_maturity_repair_keeps_requested_basis_and_scalar_conditions(self):
        _, a, _, _, candidate, _ = fixture()
        scope = a['candidate_scope']
        source = '이 적금에 매월 초 20만원씩 12개월 납입하면 최고금리 세후 만기액은? 세율은 12%로 가정해요.'
        req = {'candidate_scope': scope, 'plan_revision': 2, 'objective': source, 'user_query': source}
        entry = {'candidate': candidate, 'current_search': True, 'source_task_id': 'new',
                 'source_run_id': 'run_search', 'issue': None}
        candidates = {'new/run_search/a': entry}
        selector = {'candidate_ref': 'new/run_search/a', 'rate_option_id': scope['rate_option_id'],
                    'kind': 'savings', 'rate_basis': 'max_rate'}
        args = {'monthly_contribution_krw': {'quote': '20만원'}, 'annual_rate_pct': {'candidate_terms': selector},
                'term_months': {'candidate_terms': selector}, 'interest_type': {'candidate_terms': selector}}
        repaired, changed = bind_maturity_candidate(req, candidates, 'calculate_savings_maturity', args)
        self.assertTrue(changed)
        self.assertEqual(repaired['candidate_terms'], {
            **selector, 'monthly_contribution_krw': {'quote': '20만원'}, 'term_months': {'quote': '12개월'},
            'tax_rate_pct': {'quote': '12%'}, 'contribution_timing': 'beginning',
        })
        mixed = {'candidate_terms': selector, 'monthly_contribution_krw': {'quote': '20만원'},
                 'term_months': {'quote': '12개월'}}
        self.assertEqual(bind_maturity_candidate(req, candidates, 'calculate_savings_maturity', mixed),
                         (repaired, True))
        conflict = {**args, 'term_months': {'candidate_terms': {**selector, 'rate_basis': 'base_rate'}}}
        self.assertEqual(bind_maturity_candidate(req, candidates, 'calculate_savings_maturity', conflict),
                         (conflict, False))

    def test_diagnostics_omit_sensitive_raw_values(self):
        out={'warnings':['INVALID_SEARCH_INPUT','AGENT_ERROR:ValueError','secret@example.com','sk-veryprivate123456'],
             'needed_fields':['term_months','1234567890','secret@example.com'],
             'data':{'missing_requirements':[{'field':'term_months','source':'input','tool':'calculate_savings_maturity','reason':'private amount 200000','value':200000}]}}
        d=task_diagnostics(out,{'reason':'agent_execution_failed'})
        self.assertEqual(d['warning_codes'],['INVALID_SEARCH_INPUT','AGENT_ERROR:ValueError'])
        self.assertEqual(d['needed_fields'],['term_months'])
        self.assertEqual(d['missing_requirements'],[{'field':'term_months','source':'input','tool':'calculate_savings_maturity'}])
        self.assertNotIn('200000',str(d)); self.assertNotIn('secret@example.com',str(d))
        self.assertIsNone(diagnostic_code('token: secret'))

    def test_failure_stage_projection(self):
        state={'execution_plan':{'revision':2},'workflow_report':{'supervisor_error':'ValueError','supervisor_error_code':'INVALID_SEARCH_INPUT',
                'stages':[{'stage':'supervisor','status':'failed','reason':'ValueError','raw':'secret'}],
                'composition':{'code':'INVALID_DRAFT_TEXT','error_details':'secret'}}}
        out=execution_diagnostics(state)
        self.assertEqual(out['supervisor_error_code'],'INVALID_SEARCH_INPUT')
        self.assertEqual(out['stages'],[{'stage':'supervisor','status':'failed','reason_code':'ValueError'}])
        self.assertNotIn('secret',str(out))


if __name__ == '__main__':
    unittest.main()
