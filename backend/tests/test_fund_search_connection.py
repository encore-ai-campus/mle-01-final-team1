"""2026-11-30 main SearchAgent._candidate / SearchFact 반환 계약을 재현한 연결 검사."""
from __future__ import annotations
import json
import unittest
import tempfile
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace, ModuleType
from urllib.parse import quote
from unittest.mock import patch
from agent.node_agents.fund_agent import build_fund_agent, build_fund_binding, run_calculations
from agent.node_agents.fund_agent.testing.console import make_payload, load_upstream
from agent.node_agents.fund_agent.testing.evaluator import ReplayModel


def metric(value,unit,ref):return {'value':value,'unit':unit,'as_of':'2026-11-30','evidence_ref':ref}


def product(pid='p1',kind='deposit',rate=3.6):
    ref=f'neo4j:RateOption:{pid}#base_rate'; term=f'neo4j:RateOption:{pid}#term_months'; rid=pid+':opt'; did=pid+':202611'
    o={'rate_option_id':rid,'disclosure_id':did,'rate_type':'단리','rate_type_code':'S',
       'base_rate':metric(rate,'%/year',ref),'base_rate_basis':'advertised_base_rate','term_months':metric(12,'month',term)}
    if kind=='savings':o.update(saving_type='정액적립식',saving_type_code='S')
    if kind=='loan':
        o.pop('base_rate');o.pop('base_rate_basis');o.pop('term_months');o.update(rate_type='변동금리',repayment_type='만기일시상환방식',average_rate=metric(4.29,'%/year',ref),average_rate_basis='average_new_loans')
    return {'candidate_id':'product:'+pid,'product_id':pid,'name':'테스트 공시 상품','product_type':kind,'rank':1,'summary_reason':'가상 후보','eligibility':{'status':'needs_check','checks':[],'unverified_conditions':['가입 조건 확인']},'key_attributes':{'disclosure_month':'202611','disclosure_status':'active','rate_options':[o]},'availability':'active','evidence_refs':[ref,term],'selected_rate_option_id':rid,'disclosure_id':did,'linked_policy_ids':[],'as_of':'2026-11-30'}


def policy():
    ref='neo4j:Benefit:b1#description'; b={'benefit_id':'b1','description':'매월 본인 10만 원을 납입하면 정부 30만 원 지원','evidence_ref':ref,'delivery_method_code':'unknown','benefit_type':'matching_contribution','required_contribution_krw':metric(100000,'KRW/month',ref),'support_amount_krw':metric(300000,'KRW/month',ref),'contribution_frequency':'monthly','support_accrual_frequency':'monthly','payment_timing':None,'duration_months':None,'amount_kind':'conditional','source_quote':'매월 본인 10만 원을 납입하면 정부 30만 원 지원'}
    return {'candidate_id':'policy:y1','policy_id':'y1','name':'테스트 지원 정책','policy_category':'youth_policy','eligibility':{'status':'needs_check'},'availability':'active','evidence_refs':[ref],'key_attributes':{'benefits':[b],'benefits_complete':False},'linked_product_ids':[]}


def envelope(tid,candidates=(),facts=(),sid=None):
    return {'task_id':tid,'run_id':'r_'+tid,'plan_revision':1,'scenario_id':sid,'status':'completed','summary':'synthetic search schema fixture','data':{'mode':'recommendations' if candidates else 'facts','candidates':list(candidates),'facts':list(facts),'search_meta':{'outcome':'found','candidate_limit':3,'selected_count':len(candidates),'fact_count':len(facts)}},'evidence_refs':list(dict.fromkeys([r for c in candidates for r in c['evidence_refs']]+[f['evidence_ref'] for f in facts if f.get('evidence_ref')])),'warnings':[],'needed_fields':[]}


def request(*outputs,question='500만 원을 12개월 동안 예금하고 결과를 계산해 줘.',sid=None,profile=None):
    return {'task_id':'fund','run_id':'r_fund','plan_revision':1,'scenario_id':sid,'objective':question,'user_query':question,'profile_view':profile or {'basic_profile':{},'financial_profile':{}},'upstream_results':{o['task_id']:o for o in outputs}}


def call(pid='p1',kind='deposit',basis='base_rate',**extra):
    p={'candidate_ref':f'product/r_product/product:{pid}','kind':kind,'rate_option_id':pid+':opt','rate_basis':basis}
    p.update({'monthly_contribution_krw':{'quote':'50만 원'},'contribution_timing':'beginning'} if kind=='savings' else {'principal_krw':{'quote':'500만 원'}});p.update(extra)
    return {'name':{'deposit':'calculate_deposit_maturity','savings':'calculate_savings_maturity','loan':'calculate_loan_schedule'}[kind],'arguments':{'candidate_terms':p},'alias':'calc_'+pid}


def benefit_call():return {'name':'calculate_policy_benefit','arguments':{'benefit':{'candidate_benefit':{'candidate_ref':'policy/r_policy/policy:y1','benefit_id':'b1'}},'horizon_months':{'quote':'12개월'}}}


def fact(fid,field,value,unit=None,*,entity='l1',status='user_reported',source='user_report',baseline=None):
    f={'fact_id':fid,'entity_ref':{'kind':'liability_id','id':entity},'field':field,'status':status,'value':value,'source_kind':source}
    if unit:f['unit']=unit
    if baseline:f['baseline_ref']=baseline
    if status=='verified':f['evidence_ref']='snapshot:'+fid
    return f


def fact_request(facts):
    return request(envelope('product',facts=facts),question='현재 대출의 12개월 상환액을 계산해 줘.',profile={'financial_profile':{'liabilities':[{'liability_id':'l1'},{'liability_id':'l2'}]},'baseline_ref':'base1'})


def fact_call():return {'name':'calculate_loan_schedule','arguments':{'principal_krw':{'fact_ref':'product/r_product/f_balance'},'annual_rate_pct':{'fact_ref':'product/r_product/f_rate'},'term_months':{'quote':'12개월'},'repayment_method':{'fact_ref':'product/r_product/f_method'},'rate_kind':'fixed'}}


def fact_rows():return [fact('f_balance','balance_krw',5000000,'KRW'),fact('f_rate','annual_rate_pct',6,'%/year'),fact('f_method','repayment_method','만기일시상환')]


class CurrentSearchTests(unittest.TestCase):
    def test_product_metric_wrapper(self):
        r=request(envelope('product',[product()]));orig=deepcopy(r);out=run_calculations(r,[call()]);self.assertEqual(out['status'],'completed',out);self.assertEqual(out['data']['calculations'][0]['data']['gross_maturity_krw'],5180000);self.assertEqual(r,orig);self.assertIn('neo4j:RateOption:p1#base_rate',out['evidence_refs']);self.assertEqual(next(m for m in out['data']['metrics'] if m['name']=='gross_maturity_krw')['value_kind'],'assumed')
    def test_savings_wrapper(self):
        out=run_calculations(request(envelope('product',[product(kind='savings')]),question='매월 50만 원 12개월 적금'),[call(kind='savings')]);self.assertEqual(out['status'],'completed',out);self.assertEqual(out['data']['calculations'][0]['data']['gross_maturity_krw'],6117000)
    def test_loan_wrapper(self):
        out=run_calculations(request(envelope('product',[product(kind='loan')])),[call(kind='loan',basis='average_rate',term_months={'quote':'12개월'})]);self.assertEqual(out['status'],'completed',out);self.assertEqual(out['data']['calculations'][0]['data']['first_month_payment_krw'],17875)
    def test_partial_candidates(self):
        a=product();b=product('p2');b['key_attributes']['rate_options'][0].pop('base_rate');out=run_calculations(request(envelope('product',[a,b])),[call(),call('p2')]);self.assertEqual(out['status'],'needs_input');self.assertEqual([c['status'] for c in out['data']['calculations']],['completed','needs_input']);self.assertIn('base_rate',out['needed_fields'])
    def test_wrong_unit(self):
        c=product();c['key_attributes']['rate_options'][0]['base_rate']['unit']='%/month';self.assertEqual(run_calculations(request(envelope('product',[c])),[call()])['status'],'needs_input')
    def test_wrong_basis(self):
        c=product();c['key_attributes']['rate_options'][0]['base_rate_basis']='average_new_loans';self.assertEqual(run_calculations(request(envelope('product',[c])),[call()])['status'],'needs_input')
    def test_wrong_selected_option(self):
        c=product();c['selected_rate_option_id']='other';self.assertEqual(run_calculations(request(envelope('product',[c])),[call()])['status'],'needs_input')
    def test_wrong_disclosure(self):
        c=product();c['disclosure_id']='other';self.assertEqual(run_calculations(request(envelope('product',[c])),[call()])['status'],'needs_input')
    def test_wrong_evidence(self):
        c=product();c['key_attributes']['rate_options'][0]['base_rate']['evidence_ref']='not-in-envelope';self.assertEqual(run_calculations(request(envelope('product',[c])),[call()])['status'],'needs_input')
    def test_expired_candidate(self):
        c=product();c['availability']='expired';self.assertEqual(run_calculations(request(envelope('product',[c])),[call()])['status'],'needs_input')
    def test_compound_without_disclosed_frequency_assumes_monthly(self):
        c=product();c['key_attributes']['rate_options'][0]['rate_type']='복리';r=request(envelope('product',[c]));out=run_calculations(r,[call()]);self.assertEqual(out['status'],'completed',out)
        self.assertTrue(any('월복리' in w for w in out['warnings']),out['warnings'])
    def test_policy_raw_matching_and_product_partial(self):
        out=run_calculations(request(envelope('product',[product()]),envelope('policy',[policy()])),[call(),benefit_call()]);self.assertEqual(out['status'],'needs_input');self.assertEqual([c['status'] for c in out['data']['calculations']],['completed','needs_input']);self.assertIn('benefits.duration_months',out['needed_fields']);self.assertFalse(any(m['name']=='cash_support_krw' for m in out['data']['metrics']))
    def test_policy_explicit_schedule_conditional(self):
        c=policy();c['eligibility']['status']='eligible';b=c['key_attributes']['benefits'][0];b.clear();b.update(benefit_id='b1',evidence_ref=c['evidence_refs'][0],amount_krw=100000,frequency='monthly',start_month=1,payment_count=12,delivery_type='cash',status='confirmed',effect_id='y1:b1',payment_confirmed=False)
        a=benefit_call();a['arguments']['include_assumed']=True
        out=run_calculations(request(envelope('policy',[c])),[a]);self.assertEqual(out['status'],'completed',out);self.assertEqual(out['data']['calculations'][0]['data']['cash_support_krw'],1200000);self.assertEqual(out['data']['calculations'][0]['data']['benefit_status'],'assumed')
    def test_contract_facts(self):
        out=run_calculations(fact_request(fact_rows()),[fact_call()]);self.assertEqual(out['status'],'completed',out);self.assertEqual(out['data']['calculations'][0]['data']['total_interest_krw'],300000);self.assertTrue(any(p.get('fact_ref') for p in out['data']['calculations'][0]['provenance']))
    def test_contract_unknown(self):
        f=fact_rows();f[1].update(status='unknown',value=None);self.assertEqual(run_calculations(fact_request(f),[fact_call()])['status'],'needs_input')
    def test_contract_mixed(self):
        f=fact_rows();f[1]['entity_ref']['id']='l2';self.assertEqual(run_calculations(fact_request(f),[fact_call()])['status'],'needs_input')
    def test_contract_catalog_impostor(self):
        f=fact_rows();f[1]['source_kind']='catalog';self.assertEqual(run_calculations(fact_request(f),[fact_call()])['status'],'needs_input')
    def test_contract_snapshot_mismatch(self):
        f=fact_rows();f[1]=fact('f_rate','annual_rate_pct',6,'%/year',status='verified',source='contract_snapshot',baseline='wrong');self.assertEqual(run_calculations(fact_request(f),[fact_call()])['status'],'needs_input')
    def test_contract_snapshot_match(self):
        f=fact_rows();f[1]=fact('f_rate','annual_rate_pct',6,'%/year',status='verified',source='contract_snapshot',baseline='base1');out=run_calculations(fact_request(f),[fact_call()]);self.assertEqual(out['status'],'completed',out);self.assertIn('snapshot:f_rate',out['evidence_refs'])
    def test_stale_scenario(self):
        self.assertEqual(run_calculations(request(envelope('product',[product()],sid='other'),sid='mine'),[call()])['status'],'needs_input')

    def test_missing_interest_uses_only_matching_verified_catalog_options(self):
        product_id = 'fss:deposit:example:fixed'
        disclosure_id = f'{product_id}:202611'

        def option(rate_type, period=12, rate=3.6):
            option_id = f'{disclosure_id}:{rate_type}:{period}'
            prefix = f'neo4j:RateOption:{quote(option_id, safe="")}'
            return {
                'rate_option_id': option_id, 'rate_type': rate_type,
                'term_months': metric(period, 'month', f'{prefix}#term_months'),
                'base_rate': metric(rate, '%/year', f'{prefix}#base_rate'),
            }

        question = '샘플은행 드림예금에 500만 원을 12개월 동안 연 3.6% 기본금리로 넣으면 만기에 얼마인가요?'
        planned = [{'name': 'request_missing_inputs', 'tool_name': 'calculate_deposit_maturity', 'arguments': {
            'principal_krw': {'quote': '500만 원'}, 'term_months': {'quote': '12개월'},
            'annual_rate_pct': {'quote': '3.6%'},
        }}]
        valid = option('단리')
        for reason, options, expected, source_status in (
            ('matching', [valid, option('복리', period=6)], 'completed', 'verified'),
            ('missing', [], 'needs_input', 'verified'),
            ('different period', [option('단리', period=6)], 'needs_input', 'verified'),
            ('different rate', [option('단리', rate=4.1)], 'needs_input', 'verified'),
            ('conflicting methods', [valid, option('복리')], 'needs_input', 'verified'),
            ('unverified', [valid], 'needs_input', 'unknown'),
        ):
            with self.subTest(reason=reason):
                disclosed = {
                    'fact_id': 'options', 'entity_ref': {'kind': 'product_id', 'id': product_id},
                    'field': 'rate_options', 'status': source_status, 'value': options,
                    'source_kind': 'catalog', 'evidence_ref': 'catalog:disclosure',
                    'target_name': '드림예금', 'institution_name': '샘플은행',
                }
                lookup = envelope('product', facts=[disclosed])
                lookup['evidence_refs'].extend(
                    value[field]['evidence_ref'] for value in options for field in ('term_months', 'base_rate')
                )
                out = build_fund_agent(ReplayModel(planned)).invoke(request(lookup, question=question))
                self.assertEqual(out['status'], expected)
                if expected == 'completed':
                    calculation, = out['data']['calculations']
                    self.assertEqual(calculation['data']['gross_maturity_krw'], 5_180_000)
                    self.assertIn(valid['base_rate']['evidence_ref'], out['evidence_refs'])
                else:
                    self.assertIn('interest_type', out['needed_fields'])

        lookup['data']['facts'][0]['status'] = 'verified'
        similar_name = question.replace('드림예금에', '드림예금 플러스에')
        out = build_fund_agent(ReplayModel(planned)).invoke(request(lookup, question=similar_name))
        self.assertEqual(out['status'], 'needs_input')
        self.assertIn('interest_type', out['needed_fields'])

    def test_public_agent_entry(self):
        m=ReplayModel([call()]);out=build_fund_agent(m).invoke(request(envelope('product',[product()])));self.assertEqual(out['status'],'completed',out);self.assertEqual(m.calls,1)
    def test_public_binding_contract(self):
        fake=ModuleType('agent.graph.workflow');fake.AgentBinding=lambda **kw:SimpleNamespace(**kw);fake.profile_view_for_task=lambda *a,**kw:{'financial_profile':{},'basic_profile':{}}
        with patch.dict('sys.modules',{'agent.graph.workflow':fake}):
            b=build_fund_binding(ReplayModel([call()]));self.assertIn('profile_view',b.prepare({},{}));self.assertEqual(b.invoke(request(envelope('product',[product()])),None)['status'],'completed')
    def test_console_load(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'search.json';p.write_text(json.dumps(envelope('product',[product()])),encoding='utf-8');up=load_upstream([p]);r=make_payload('500만 원 12개월',{},up);self.assertEqual(run_calculations(r,[call()])['status'],'completed')


if __name__=='__main__':unittest.main()
