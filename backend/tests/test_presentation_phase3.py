import unittest
from copy import deepcopy
from types import SimpleNamespace
from agent.nodes.consultation_presentation_phase3 import condition_breakdown,attach_condition_source_refs,build_coverage,enrich_response,candidate_metric_rows


def candidate(member='가입 대상 제한 없음',special='우대 조건 없음'):
    return {'product_id':'p1','key_attributes':{'eligible_member':member,'special_condition':special,'join_restriction_code':'1'},'eligibility':{'status':'needs_check','checks':[]},'availability':'unknown','evidence_refs':['member','special']}

def texts(c):return [{'field':f,'value':c['key_attributes'][f],'evidence_ref':r} for f,r in [('eligible_member','member'),('special_condition','special')]]
def status(c,t):return [x['status'] for x in condition_breakdown(c,t)['conditions']]

def resolve(items=None,accepted=None,blocked=None,scenarios=None,omissions=None,general=False):return SimpleNamespace(items=items or {},accepted=accepted or {},blocked=blocked or {},scenarios=scenarios or [],omissions=omissions or [],general=general)

def task(tid,agent='fund',sid=None):return {'task_id':tid,'run_id':'r'+tid,'agent':agent,'scenario_id':sid}
def item(tid,kind='M',**values):return {'kind':kind,'payload':{'source_task_id':tid,**values},'internal':{}}


class PresentationTests(unittest.TestCase):
    def test_explicit_negative_not_global_eligibility(self):
        c=candidate();a=condition_breakdown(c,texts(c));self.assertEqual([r['status'] for r in a['conditions']],['no_restriction','no_preferential_condition']);self.assertEqual(a['eligibility_status'],'needs_check');self.assertEqual(a['availability_status'],'unknown');self.assertEqual(a['actual_rate_status'],'not_confirmed');self.assertFalse(a['complete'])
    def test_missing_not_no_restriction(self):
        c=candidate('미기재','-');self.assertEqual(status(c,texts(c)),['not_disclosed','not_disclosed'])
    def test_missing_field_specific_source(self):
        c=candidate();self.assertEqual(status(c,[]),['source_unresolved','source_unresolved'])
    def test_conflicting_code(self):
        c=candidate();c['key_attributes']['join_restriction_code']='2';self.assertEqual(status(c,texts(c))[0],'ambiguous')
    def test_complex_condition_is_not_auto_satisfied(self):
        c=candidate('가입 제한 없음. 단, 가족 자격 확인 필요','우대 없음 또는 우대 있음');self.assertEqual(status(c,texts(c)),['needs_check','needs_check'])
    def test_original_hit_source_mapping(self):
        c=candidate();c['review_text']=[{'field':t['field'],'text':t['value'],'evidence_ref':t['evidence_ref']} for t in texts(c)];attach_condition_source_refs({'hits':[c]});self.assertEqual(status(c,[]),['no_restriction','no_preferential_condition'])
    def test_nonidentical_source_rejected(self):
        c=candidate();c['review_text']=[{'field':'eligible_member','text':'다른 값','evidence_ref':'member'}];attach_condition_source_refs({'hits':[c]});self.assertEqual(status(c,[])[0],'source_unresolved')
    def test_known_check_distinct(self):
        c=candidate();c['eligibility']['checks']=[{'field':'age','label':'나이','status':'matched','evidence_ref':'member'},{'field':'family','label':'가족','status':'unknown','evidence_ref':'member'}];self.assertEqual(status(c,texts(c))[-2:],['satisfied','needs_check'])
    def test_no_match_is_incomplete(self):
        s={'execution_plan':{'tasks':[task('p','policy')]}};r=resolve(accepted={'p':{'data':{'mode':'recommendations','search_meta':{'outcome':'no_match'}}}});c=build_coverage(s,r);self.assertEqual(c['status'],'partial');self.assertIn('NO_VERIFIED_CANDIDATE',c['tasks'][0]['reason_codes'])
    def test_one_branch_failed(self):
        s={'execution_plan':{'tasks':[task('a',sid='s1'),task('b',sid='s2')]}};r=resolve({'m':item('a')},{'a':{'data':{}}},{'b':'TASK_NOT_COMPLETED'},[{'id':'s1','label':'A'},{'id':'s2','label':'B'}]);c=build_coverage(s,r);self.assertEqual(c['status'],'partial');self.assertEqual([x['status'] for x in c['scenarios']],['covered','unavailable'])
    def test_goal_coverage_exact_ref(self):
        s={'intent':{'analysis_mode':'roadmap'},'execution_plan':{'tasks':[task('a')]},'consultation_context':{'scoped_registry':{'goals':[{'goal_ref':'g1'},{'goal_ref':'g2'}]}}};r=resolve({'m':item('a','R',goal_ref='g1')},{'a':{'data':{}}});c=build_coverage(s,r);self.assertEqual(c['status'],'partial');self.assertEqual([x['status'] for x in c['goals']],['covered','unavailable'])
    def test_verified_subset_displays_and_no_winner(self):
        s={'execution_plan':{'tasks':[task('a'),task('b')]}};r=resolve({'m':item('a')},{'a':{'data':{}}},{'b':'TASK_NOT_COMPLETED'});response={'answer':'검증된 상담','warnings':[],'candidate_cards':[],'dashboard':{'metrics':[{'dashboard_calculation_id':'c1','metric_id':'m1'}],'calculations':[{'calculation_id':'c1','source_task_id':'a'}]}};enrich_response(s,r,response);v=response['dashboard']['verified_comparison_view'];self.assertIsNone(v['winner']);self.assertEqual(v['groups'][0]['metric_ids'],['m1']);self.assertIn('일부 작업',response['answer'])
    def test_candidate_rows_require_same_period_amount_basis(self):
        d={'calculations':[],'metrics':[]}
        for j in (1,2):
            c={'calculation_id':f'c{j}','candidate_refs':[f'p{j}'],'tool':'calculate_deposit_maturity','as_of':'2026-12-03','scenario_id':'s','inputs':{'principal_krw':1000000,'term_months':12}}
            m={'dashboard_calculation_id':f'c{j}','metric_id':f'm{j}','name':'gross_maturity_krw','amount_basis':'gross','unit':'KRW','value_kind':'assumed'};d['calculations'].append(c);d['metrics'].append(m)
        self.assertEqual(len(candidate_metric_rows(d)),1);d['calculations'][1]['inputs']['term_months']=24;self.assertEqual(candidate_metric_rows(d),[])
    def test_savings_timing_is_actual_fund_enum(self):
        d={'calculations':[],'metrics':[]}
        for j in (1,2):
            d['calculations'].append({'calculation_id':f'c{j}','candidate_refs':[f'p{j}'],'tool':'calculate_savings_maturity','as_of':'2026-12-03','scenario_id':None,'inputs':{'monthly_contribution_krw':300000,'term_months':12,'contribution_timing':'end','tax_rate_pct':15.4}})
            d['metrics'].append({'dashboard_calculation_id':f'c{j}','metric_id':f'm{j}','name':'net_maturity_krw','amount_basis':'net','unit':'KRW','value_kind':'estimated'})
        self.assertEqual(len(candidate_metric_rows(d)),1)
        d['calculations'][1]['inputs']['contribution_timing']='beginning'
        self.assertEqual(candidate_metric_rows(d),[])
    def test_general_coverage_not_applicable(self):self.assertEqual(build_coverage({},resolve(general=True))['status'],'not_applicable')

if __name__=='__main__':unittest.main()
