import unittest
from copy import deepcopy
from types import SimpleNamespace
from agent.candidates.partial_fund import preserve_terminal_outputs,mark_partial_omissions


def fixture():
    t={'task_id':'f','run_id':'run_f','scenario_id':'s','agent':'fund','status':'running','depends_on':[]}
    ident={'task_id':'f','run_id':'run_f','scenario_id':'s','plan_revision':1};ref='calc:f:run_f:good'
    r={'alias':'good','tool':'calculate_savings_principal','status':'completed','data':{'principal_krw':6000000},'evidence_ref':ref,'provenance':[]}
    bad={'alias':'bad','tool':'calculate_savings_maturity','status':'needs_input','issues':[{'reason':'private diagnostic text','field':'annual_rate_pct'}]}
    d={'result_schema_version':'fund.v3','as_of':'2026-12-03','calculations':[r,bad],
       'calculation_evidence':{ref:{'result_alias':'good','tool':r['tool'],'inputs':{'monthly_contribution_krw':500000,'term_months':12},'provenance':[]}},
       'metrics':[{**ident,'calculation_alias':'good','evidence_ref':ref,'value':6000000,'name':'principal_krw','metric_id':'f:run_f:good:principal_krw','unit':'KRW','value_kind':'assumed','as_of':'2026-12-03'}],
       'series':[],'goal_results':[],'asset_snapshots':[],'roadmap':[],'missing_requirements':[{'alias':'bad','field':'annual_rate_pct','tool':'calculate_savings_maturity','source':'input','reason':'private diagnostic text'}]}
    out={**ident,'status':'needs_input','summary':'partial','data':d,'evidence_refs':[ref],'warnings':[],'needed_fields':['annual_rate_pct']}
    return {'execution_plan':{'revision':1,'tasks':[t]},'agent_results':{}},out


def current(out,task,rev):
    return isinstance(out,dict) and all(out.get(k)==task.get(k) for k in ('task_id','run_id','scenario_id')) and out.get('plan_revision')==rev


class PartialFundTests(unittest.TestCase):
    def project(self,state,out,verify=lambda *a:[]):return preserve_terminal_outputs(state,[out],current_result=current,verify=verify)
    def test_successful_alias_kept_and_failure_audited(self):
        state,out=fixture();before=deepcopy(out);calls=[]
        def verify(s,t,p):calls.append(p);return []
        outputs,diagnostics=self.project(state,out,verify)
        p=outputs[0];self.assertEqual(p['status'],'completed');self.assertEqual([r['alias'] for r in p['data']['calculations']],['good'])
        meta=p['data']['partial_calculation'];self.assertEqual(meta['original_status'],'needs_input');self.assertEqual(meta['needed_fields'],['annual_rate_pct']);self.assertNotIn('private diagnostic text',str(meta));self.assertEqual(diagnostics['f']['omitted_count'],1);self.assertEqual(out,before);self.assertEqual(len(calls),1)
    def test_failed_envelope_can_preserve_success(self):
        s,o=fixture();o['status']='failed';o['data']['calculations'][1]['status']='failed';p,d=self.project(s,o);self.assertEqual(p[0]['status'],'completed');self.assertEqual(d['f']['original_status'],'failed')
    def test_never_promote_nonterminal(self):
        s,o=fixture();s['execution_plan']['tasks'].append({'task_id':'next','depends_on':['f']});p,d=self.project(s,o);self.assertEqual(p,[o]);self.assertEqual(d,{})
    def test_duplicate_outboxes(self):
        s,o=fixture();p,d=preserve_terminal_outputs(s,[o,o],current_result=current,verify=lambda *a:[]);self.assertEqual(p,[o,o]);self.assertFalse(d)
    def test_stale_run(self):
        s,o=fixture();o['run_id']='previous';self.assertFalse(self.project(s,o)[1])
    def test_failed_evidence_check(self):
        s,o=fixture();self.assertFalse(self.project(s,o,lambda *a:['reject'])[1])
    def test_invalid_success_reference(self):
        s,o=fixture();o['data']['calculations'][0]['evidence_ref']='bad';self.assertFalse(self.project(s,o)[1])
    def test_success_depends_on_omitted_record(self):
        s,o=fixture();r=o['data']['calculations'][0];r['provenance']=[{'calculation_evidence_ref':'calc:f:run_f:bad'}];o['data']['calculation_evidence'][r['evidence_ref']]['provenance']=r['provenance'];self.assertFalse(self.project(s,o)[1])
    def test_failed_metric_cannot_be_injected(self):
        s,o=fixture();o['data']['metrics'][0]['calculation_alias']='bad';self.assertFalse(self.project(s,o)[1])
    def test_no_success(self):
        s,o=fixture();o['data']['calculations']=o['data']['calculations'][1:];self.assertFalse(self.project(s,o)[1])
    def test_omission_added_after_review(self):
        s,o=fixture();p,_=self.project(s,o);om=[];r=SimpleNamespace(accepted={'f':p[0]},omit=lambda t,c:om.append((t,c)));mark_partial_omissions(r);self.assertEqual(om,[('f','FUND_PARTIAL_CALCULATION')])

if __name__=='__main__':unittest.main()
