"""Read-only dashboard contract regression tests (no LLM or DB)."""
from copy import deepcopy
from types import SimpleNamespace
import json
from agent.nodes.dashboard_builder import build_dashboard


def make_resolved():
    scenarios = [{'id':'s1','label':'저축 A','horizon_months':1},{'id':'s2','label':'저축 B','horizon_months':1}]
    accepted={};items={}
    for i,s in enumerate(scenarios,1):
        tid=f't{i}';rid=f'r{i}';ev=f'e{i}';alias='projection';amount=i*1000000
        point={'month':1,'cash_krw':amount,'other_assets_krw':0,'unmatured_principal_krw':0,'projected_total_assets_krw':amount,'total_debt_krw':0,'net_worth_krw':amount}
        data={'projected_net_worth_krw':amount,'opening_net_worth_krw':100000,'schedule':[point],'feasible':i==1,'amount_basis':'net','warnings':[],'assumptions':['fixed']}
        record={'alias':alias,'tool':'project_future_assets','status':'completed','data':data,'evidence_ref':ev}
        evidence={'tool':record['tool'],'result_alias':alias,'inputs':{'total_assets_krw':100000,'available_assets_krw':100000,'total_debt_krw':0,'horizon_months':1,'private_field':'not public'},'provenance':[]}
        accepted[tid]={'data':{'calculations':[record],'calculation_evidence':{ev:evidence}}}
        base={'source_task_id':tid,'source_run_id':rid,'scenario_id':s['id'],'evidence_ref':ev,'as_of':'2026-12-03','value_kind':'assumed'}
        internal={'alias':alias,'provenance':[]}
        items[f'M{i}']={'kind':'M','payload':{**base,'metric_id':f'm{i}','name':'projected_net_worth_krw','value':amount,'unit':'KRW'},'internal':internal}
        items[f'S{i}']={'kind':'S','payload':{**base,'series_id':f'series{i}','kind':'asset_projection','source':{'field':'schedule'},'point_count':1},'internal':internal}
        items[f'A{i}']={'kind':'A','payload':{**base,'calculation_id':f'{tid}:{rid}:{alias}','month':1,'asset_fields':['cash_krw','other_assets_krw','unmatured_principal_krw'],'total_assets_field':'projected_total_assets_krw','debt_field':'total_debt_krw','net_worth_field':'net_worth_krw'},'internal':internal}
    return SimpleNamespace(scenarios=scenarios,items=items,accepted=accepted,blocked={},omissions=[])



def test_all_verified_metrics_original_points_and_baseline():
    resolved=make_resolved();before=deepcopy(resolved.accepted);view=build_dashboard(resolved)
    assert not view['warnings'];assert len(view['metrics'])==2;assert len(view['calculations'])==2
    assert view['series'][0]['points']==before['t1']['data']['calculations'][0]['data']['schedule']
    assert view['series'][0]['ref']['point_count']==1
    assert view['calculations'][0]['baseline']['month']==0
    assert view['calculations'][0]['baseline']['net_worth_krw']==100000
    assert 'private_field' not in view['calculations'][0]['inputs']
    assert view['asset_snapshots'][0]['ref']['calculation_id']=='t1:r1:projection'
    assert resolved.accepted==before



def add_calculation(r, alias, tool, data, inputs, metric_name, value):
    out = r.accepted['t1']['data']; ev = 'e_' + alias
    out['calculations'].append({'alias':alias,'tool':tool,'status':'completed','data':data,'evidence_ref':ev})
    out['calculation_evidence'][ev]={'tool':tool,'result_alias':alias,'inputs':inputs,'provenance':[]}
    base={k:v for k,v in r.items['M1']['payload'].items() if k not in ('metric_id','name','value','unit')}
    base['evidence_ref']=ev
    r.items['M_'+alias]={'kind':'M','payload':{**base,'metric_id':'m_'+alias,'name':metric_name,'value':value,'unit':'KRW'},'internal':{'alias':alias,'provenance':[]}}
    return base


def test_roadmap_metrics_without_metric_id_and_goal_schedule():
    r=make_resolved(); roadmap=[{'goal_ref':'goal_1','term_months':2,'target_amount_krw':200000,'monthly_allocation_krw':100000,'funding_gap_krw':0}]
    points=[{'month':1,'goal_1_fixed_krw':100000,'monthly_allocation_krw':100000},{'month':2,'goal_1_fixed_krw':100000,'monthly_allocation_krw':100000}]
    base=add_calculation(r,'goals','allocate_goal_schedule',{'roadmap':roadmap,'schedule':points,'monthly_budget_krw':100000},{'goals':[{'goal_ref':'goal_1','term_months':2,'target_amount_krw':200000}]},'monthly_budget_krw',100000)
    p={**base,'calculation_alias':'goals','goal_ref':'goal_1','source_path':'data.roadmap.0'}
    internal={'alias':'goals','provenance':[]}
    r.items['R1']={'kind':'R','payload':p,'internal':internal}
    r.items['RM1']={'kind':'M','payload':{**p,'source_path':'data.roadmap.0.monthly_allocation_krw','name':'monthly_allocation_krw','value':100000,'unit':'KRW/month'},'internal':internal}
    d=build_dashboard(r)
    assert not d['warnings']
    row=next(x for x in d['metrics'] if x.get('source_path'))
    assert row['metric_id'] and row['value']==100000
    assert d['roadmap'][0]['values']==roadmap[0]
    s=next(x for x in d['series'] if x['ref']['kind']=='goal_allocation')
    assert s['points']==points and s['ref']['dashboard_calculation_id']==row['dashboard_calculation_id']
    assert s['ref']['columns'][0]['unit']=='KRW/month'
    assert next(x for x in build_dashboard(r)['metrics'] if x.get('source_path'))['metric_id']==row['metric_id']


def test_early_repayment_preserves_both_schedules_and_nulls():
    r=make_resolved()
    before={'total_interest_krw':1000,'fees_krw':None,'schedule':[{'month':1,'interest_krw':1000,'remaining_debt_krw':0}]}
    after={'total_interest_krw':500,'fees_krw':None,'schedule':[{'month':1,'interest_krw':500,'remaining_debt_krw':0}]}
    add_calculation(r,'repay','calculate_early_repayment',{'before':before,'after':after,'interest_saved_krw':500,'internal_note':'secret'},{'prepayment_krw':100000,'fees_krw':None},'interest_saved_krw',500)
    d=build_dashboard(r); c=next(x for x in d['calculations'] if x['tool']=='calculate_early_repayment')
    assert c['outputs']['before']['fees_krw'] is None
    assert 'internal_note' not in c['outputs']
    assert c['inputs']['fees_krw'] is None
    assert {s['ref']['kind']:s['points'] for s in d['series'] if s['ref']['dashboard_calculation_id']==c['calculation_id']}=={'loan_repayment_before':before['schedule'],'loan_repayment_after':after['schedule']}
    assert not d['warnings']


def test_null_and_boolean_outputs_and_all_metrics():
    r=make_resolved(); add_calculation(r,'goal','solve_savings_goal',{'projected_goal_amount_krw':123,'achievement_pct':None,'goal_achieved':False,'limit_verified':False},{'target_amount_krw':0,'monthly_limit_krw':None},'projected_goal_amount_krw',123)
    selected=[r.items['M1']['payload']];d=build_dashboard(r,selected)
    c=next(x for x in d['calculations'] if x['tool']=='solve_savings_goal')
    assert c['outputs']['achievement_pct'] is None and c['outputs']['goal_achieved'] is False and c['outputs']['limit_verified'] is False
    assert c['inputs']['target_amount_krw']==0
    assert len(d['metrics'])==3 and sum(x['selected_for_answer'] for x in d['metrics'])==1
    assert d['presentation_version']==2 and d['schema_version']=='dashboard.v1'
    assert not {'proposals','approved_plan'} & d.keys()
    json.dumps(d,ensure_ascii=False,allow_nan=False)


def test_missing_verified_reference_never_leaks_original_values():
    r=make_resolved();add_calculation(r,'unverified','calculate_net_worth',{'net_worth_krw':999999999},{'total_assets_krw':999999999},'net_worth_krw',999999999)
    del r.items['M_unverified'];r.blocked={'other':'REVIEW_NOT_PASSED'}
    d=build_dashboard(r)
    assert all(c['calculation_alias']!='unverified' for c in d['calculations'])
    assert '999999999' not in json.dumps(d)
    assert {x['code'] for x in d['limitation_details']}=={'NO_VERIFIED_DISPLAY_REFERENCE','REVIEW_NOT_PASSED'}


def test_candidate_only_catalog_no_fake_metrics_and_safe_links():
    r=SimpleNamespace(scenarios=[],items={},accepted={},blocked={},omissions=[])
    p={'source_task_id':'product','source_run_id':'run','candidate_id':'p1'}
    r.items['C1']={'kind':'C','payload':p,'context':{'name':'적금 후보','agent':'product','eligibility':{'status':'needs_check'}},'internal':{'candidate':{'key_attributes':{'rate_options':[]},'official_url':'https://example.invalid/info','application_url':'javascript:bad','evidence_refs':['e1']}}}
    d=build_dashboard(r)
    assert d['metrics']==d['calculations']==d['series']==[]
    assert d['candidate_catalog'][0]['official_url']=='https://example.invalid/info'
    assert 'application_url' not in d['candidate_catalog'][0]
    assert d['candidate_catalog'][0]['linked_to_calculation'] is False


def test_malformed_series_warning_without_replacing_source():
    r=make_resolved(); r.items['S1']['payload']['point_count']=2;d=build_dashboard(r)
    assert d['warnings'] and len(d['series'])==1
    assert d['series'][0]['ref']['scenario_id']=='s2'


def test_baseline_events_and_no_fake_actual_assets():
    r=make_resolved();e=r.accepted['t1']['data']['calculation_evidence']['e1'];e['inputs'].update(total_assets_krw=200000,available_assets_krw=100000,total_debt_krw=100000,existing_debt_schedule=None,savings=[{'position_id':'savings_1','start_month':1,'terms':{'term_months':12,'monthly_contribution_krw':1000}}])
    d=build_dashboard(r);c=d['calculations'][0]; assert c['baseline']['other_assets_krw']==100000 and c['baseline']['unmatured_principal_krw']==0
    assert c['inputs']['existing_debt_schedule'] is None
    assert c['events'][0]['kind']=='savings_start' and c['events'][0]['within_horizon'] is True
    assert c['events'][1]['kind']=='savings_end' and c['events'][1]['within_horizon'] is False
    assert c['value_kind']=='assumed'
