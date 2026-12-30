"""Fund 연산 단위·독립 기준값·불변식·Supervisor 계획 재현 테스트.
실제 금융 DB/모델 API는 호출하지 않는다. 문서 수치는 예시이며 실거래 조건 아님.
"""
from __future__ import annotations
import json
import random
import unittest
from decimal import Decimal as D, ROUND_HALF_UP, localcontext
from types import SimpleNamespace
from pydantic import ValidationError
from agent.node_agents.fund_agent import discover_tools, run_calculations, run_fund_agent
from agent.node_agents.fund_agent.runtime.core import Blocked
from agent.node_agents.fund_agent.tools.diagnosis import *
from agent.node_agents.fund_agent.tools.consultation import calculate_savings_principal
from agent.node_agents.fund_agent.tools.deposits import *
from agent.node_agents.fund_agent.tools.loans import *
from agent.node_agents.fund_agent.tools.benefits import *
from agent.node_agents.fund_agent.tools.goals import *
from agent.node_agents.fund_agent.tools.projection import *
from agent.node_agents.fund_agent.inputs.adapters import candidate_index, candidate_terms, candidate_benefit, profile_fields


def rounded(x):return int(D(x).quantize(D(1),rounding=ROUND_HALF_UP))


def req(**kwargs):
    return dict(task_id='fund1',run_id='r1',plan_revision=1,scenario_id=None,objective='테스트',user_query='테스트',profile_view={},**{}) | kwargs


def call(name,arguments=None,alias=None):return dict(name=name,arguments=arguments or {},**({'alias':alias} if alias else {}))


def candidate_result(candidates,task_id='product',scenario_id=None,revision=1):
    return {task_id:dict(task_id=task_id,run_id='r_product',plan_revision=revision,scenario_id=scenario_id,status='completed',summary='fixture',data={'candidates':candidates},evidence_refs=['source_fixture'],warnings=[],needed_fields=[])}


def deposit_candidate():
    return {'candidate_id':'c1','product_id':'fss:deposit:0010001:WR0001B','product_type':'deposit','disclosure_month':'202610',
      'min_subscription_amount_krw':10000,'eligibility':{'status':'eligible'},'rate_options':[
        {'rate_option_id':'fss:deposit:0010001:WR0001B:202610:0004','term_months':12,'rate_type':'단리','base_rate':3.60,'field_evidence_refs':{'base_rate':['doc_example_base']}}]}


def savings_candidate():
    return {'candidate_id':'s1','product_id':'fss:saving:0010001:WR0001F','product_type':'savings','disclosure_month':'202610',
      'monthly_limit_krw':600000,'eligibility':{'status':'needs_check'},'rate_options':[
        {'rate_option_id':'fss:saving:0010001:WR0001F:202610:0001','term_months':12,'saving_type':'정액적립식','rate_type':'단리','max_rate':3.85}]}


def loan_candidate():
    return {'candidate_id':'l1','product_id':'rent_fixture','product_type':'loan','disclosure_month':'202610','rate_options':[
      {'rate_option_id':'fss:rent:020000:202610:0010001:10561:202610:0003','rate_type':'변동금리','repayment_type':'만기일시상환방식','min_rate':4.04,'max_rate':4.74,'average_rate':4.29,'average_rate_status':'present','field_evidence_refs':{'average_rate':['EV-05']}}]}


def dep(**kw):return dict(principal_krw=10000000,annual_rate_pct='5',term_months=24,interest_type='compound',compounds_per_year=12,tax_rate_pct='15.4')|kw

def sav(**kw):return dict(monthly_contribution_krw=500000,annual_rate_pct='3.85',term_months=12,interest_type='simple',contribution_timing='beginning',tax_rate_pct=None)|kw

def loan(**kw):return dict(principal_krw=6000000,annual_rate_pct='6',term_months=36,repayment_method='equal_payment',rate_kind='fixed',fees_krw=0)|kw

def benefit(**kw):return dict(benefit_id='benefit1',effect_id='effect1',amount_krw=2000000,frequency='once',start_month=1,payment_count=1,delivery_type='cash',status='assumed',evidence_refs=['fixture_support'])|kw

def projection(**kw):return dict(horizon_months=12,total_assets_krw=10000000,available_assets_krw=5000000,total_debt_krw=0,monthly_net_income_krw=2800000,monthly_living_expenses_krw=1500000,monthly_debt_payment_krw=0,existing_monthly_contribution_krw=0,amount_basis='gross',assume_other_assets_constant=True)|kw


class DiagnosisTests(unittest.TestCase):
    def test_principal_f02(self): self.assertEqual(calculate_savings_principal(dict(monthly_contribution_krw=500000,term_months=24))['principal_krw'],12000000)
    def test_net_worth(self): self.assertEqual(calculate_net_worth(dict(total_assets_krw=10000000,total_debt_krw=6000000))['net_worth_krw'],4000000)
    def test_cashflow_b07(self):
        self.assertEqual(calculate_cashflow(dict(monthly_net_income_krw=2800000,monthly_living_expenses_krw=1500000,monthly_debt_payment_krw=0,additional_monthly_expense_krw=600000))['monthly_surplus_krw'],700000)
    def test_living_expenses_and_debt_payment_are_subtracted_once_each(self):
        self.assertEqual(calculate_cashflow(dict(monthly_net_income_krw=2800000,monthly_living_expenses_krw=1000000,monthly_debt_payment_krw=300000))['monthly_surplus_krw'],1500000)
    def test_null_is_not_zero(self):
        with self.assertRaises(ValidationError):calculate_cashflow(dict(monthly_net_income_krw=2800000,monthly_living_expenses_krw=None,monthly_debt_payment_krw=0))
    def test_zero_and_deficit(self):
        x=calculate_savings_capacity(dict(monthly_net_income_krw=0,monthly_living_expenses_krw=100000,monthly_debt_payment_krw=0,existing_monthly_contribution_krw=50000))
        self.assertEqual((x['new_savings_capacity_krw'],x['monthly_shortfall_krw']),(0,150000))
    def test_bool_and_negative(self):
        for v in (True,-1,1.5,'1000'):
            with self.subTest(v=v),self.assertRaises(ValidationError):calculate_savings_principal(dict(monthly_contribution_krw=v,term_months=12))
    def test_debt_burden_zero(self):self.assertIsNone(calculate_debt_burden(dict(monthly_net_income_krw=0,monthly_debt_payment_krw=0))['debt_burden_pct'])
    def test_debt_burden(self):self.assertEqual(calculate_debt_burden(dict(monthly_net_income_krw=2500000,monthly_debt_payment_krw=250000))['debt_burden_pct'],D(10))
    def test_gap(self):self.assertEqual(calculate_funding_gap(dict(target_amount_krw=10000000,available_assets_krw=5000000))['funding_gap_krw'],5000000)
    def test_earmarked_support_not_free_cash(self):
        x=calculate_funding_gap(dict(target_amount_krw=100,available_assets_krw=50,usable_initial_support_krw=150));self.assertEqual(x['remaining_available_assets_krw'],50);self.assertEqual(x['unused_support_krw'],50)


class DepositSavingsTests(unittest.TestCase):
    def test_document_deposit(self):
        x=calculate_deposit_maturity(dep(principal_krw=5000000,annual_rate_pct='3.60',term_months=12,interest_type='simple',compounds_per_year=None,tax_rate_pct=None))
        self.assertEqual(x['gross_interest_krw'],180000);self.assertEqual(x['gross_maturity_krw'],5180000);self.assertIsNone(x['net_maturity_krw'])
    def test_compound_against_iterative(self):
        with localcontext() as ctx:
            ctx.prec=60; balance=D(10000000)
            for _ in range(24):balance+=balance*D('.05')/12
            expected=rounded(balance)
        x=calculate_deposit_maturity(dep());self.assertEqual(expected,11049413);self.assertEqual(x['gross_maturity_krw'],expected);self.assertEqual(x['net_maturity_krw'],10887803)
    def test_annual_quarterly_compounding(self):
        for f in (1,2,4,12):
            with self.subTest(f=f):
                x=calculate_deposit_maturity(dep(annual_rate_pct=12,compounds_per_year=f,term_months=12,tax_rate_pct=0))
                b=D(10000000)
                for _ in range(f):b+=b*D('.12')/f
                self.assertEqual(x['gross_maturity_krw'],rounded(b));self.assertEqual(x['net_maturity_krw'],x['gross_maturity_krw'])
    def test_compound_frequency_strict(self):
        for v in (True,12.0,'12'):
            with self.subTest(v=v),self.assertRaises(ValidationError):calculate_deposit_maturity(dep(compounds_per_year=v))
    def test_compound_missing_frequency(self):
        with self.assertRaises(Blocked):calculate_deposit_maturity(dep(compounds_per_year=None))
    def test_partial_period(self):
        with self.assertRaises(Blocked):calculate_deposit_maturity(dep(term_months=7,compounds_per_year=4))
    def test_nonfinite_rate(self):
        for v in ('NaN','Infinity',-1,True):
            with self.subTest(v=v),self.assertRaises(ValidationError):calculate_deposit_maturity(dep(annual_rate_pct=v))
    def test_simple_savings_document(self):
        self.assertEqual(calculate_savings_maturity(sav())['gross_interest_krw'],125125)
    def test_end_vs_begin(self):
        x=calculate_savings_maturity(sav(annual_rate_pct=12,monthly_contribution_krw=100000));y=calculate_savings_maturity(sav(annual_rate_pct=12,monthly_contribution_krw=100000,contribution_timing='end'))
        self.assertEqual((x['gross_interest_krw'],y['gross_interest_krw']),(78000,66000))
    def test_monthly_savings_compound_iterative(self):
        for timing in ('beginning','end'):
            with self.subTest(timing=timing):
                bal=D(0);rate=D('.048')/12
                for _ in range(24):
                    if timing=='beginning':bal+=D(300000)
                    bal+=bal*rate
                    if timing=='end':bal+=D(300000)
                result=calculate_savings_maturity(sav(monthly_contribution_krw=300000,annual_rate_pct='4.8',term_months=24,interest_type='compound',compounds_per_year=12,contribution_timing=timing))
                self.assertEqual(result['gross_maturity_krw'],rounded(bal))
    def test_zero_rate(self):self.assertEqual(calculate_savings_maturity(sav(annual_rate_pct=0,interest_type='compound',compounds_per_year=12))['gross_maturity_krw'],6000000)
    def test_unsupported_savings_compound(self):
        with self.assertRaises(Blocked):calculate_savings_maturity(sav(interest_type='compound',compounds_per_year=4))
    def test_termination(self):self.assertEqual(calculate_early_termination(dict(principal_krw=6000000,confirmed_refund_krw=6050000,fees_krw=20000,clawback_krw=100000))['net_gain_or_loss_krw'],-70000)
    def test_termination_missing_refund(self):
        with self.assertRaises(ValidationError):calculate_early_termination(dict(principal_krw=6000000,confirmed_refund_krw=None,fees_krw=0,clawback_krw=0))


class LoanTests(unittest.TestCase):
    def test_b07_bullet(self):
        x=calculate_loan_schedule(loan(principal_krw=5000000,annual_rate_pct='4.29',term_months=12,repayment_method='bullet',rate_kind='variable_assumed'))
        self.assertEqual(x['first_month_payment_krw'],17875);self.assertEqual(x['last_month_payment_krw'],5017875);self.assertEqual(x['total_interest_krw'],214500)
    def test_equal_principal_known(self):
        x=calculate_loan_schedule(loan(principal_krw=1200000,annual_rate_pct=12,term_months=12,repayment_method='equal_principal'))
        self.assertEqual(x['first_month_payment_krw'],112000);self.assertEqual(x['last_month_payment_krw'],101000);self.assertEqual(x['total_interest_krw'],78000)
    def test_equal_payment_independent_first(self):
        x=calculate_loan_schedule(loan());expected=rounded(D(6000000)*D('.005')/(1-D('1.005')**(-36)));self.assertEqual(x['first_month_payment_krw'],expected)
    def test_zero_rate(self):
        for method in ('equal_payment','equal_principal','bullet'):
            x=calculate_loan_schedule(loan(principal_krw=1000001,annual_rate_pct=0,term_months=13,repayment_method=method));self.assertEqual(x['total_interest_krw'],0);self.assertEqual(x['total_payment_krw'],1000001)
    def test_ambiguous_installment(self):
        with self.assertRaises(ValidationError):calculate_loan_schedule(loan(repayment_method='installment'))
    def test_random_loan_invariants(self):
        rng=random.Random(20261127)
        for _ in range(180):
            p=rng.randint(1,100000000);n=rng.randint(1,120);r=D(rng.randint(0,1500))/100
            method=rng.choice(['equal_payment','equal_principal','bullet']);x=calculate_loan_schedule(loan(principal_krw=p,term_months=n,annual_rate_pct=r,repayment_method=method));rows=x['schedule']
            self.assertEqual(sum(z['principal_krw'] for z in rows),p);self.assertEqual(rows[-1]['remaining_debt_krw'],0)
            self.assertEqual(sum(z['payment_krw'] for z in rows),x['total_payment_krw'])
            bal=p
            for z in rows:
                self.assertEqual(z['interest_krw'],rounded(D(bal)*r/1200));bal-=z['principal_krw'];self.assertEqual(z['remaining_debt_krw'],bal)
    def test_prepayment_savings(self):
        x=calculate_early_repayment(loan(principal_krw=6000000,annual_rate_pct=6,term_months=12,repayment_method='bullet',prepayment_krw=5000000,prepayment_fee_krw=10000,after_term_months=12));self.assertEqual(x['interest_saved_krw'],300000);self.assertEqual(x['net_saving_krw'],290000)
    def test_prepayment_exceeds_debt(self):
        with self.assertRaises(Blocked):calculate_early_repayment(loan(prepayment_krw=6000001,prepayment_fee_krw=0,after_term_months=36))
    def test_loan_capacity(self):
        for method in ('equal_payment','equal_principal','bullet'):
            x=solve_loan_capacity(dict(monthly_payment_budget_krw=200000,annual_rate_pct=5,term_months=36,repayment_method=method,rate_kind='fixed',principal_limit_krw=10000000));self.assertGreater(x['affordable_principal_krw'],0);self.assertLessEqual(x['max_payment_krw'],200000)


class BenefitsAndGoalsTests(unittest.TestCase):
    def test_assumed_benefit_permission(self):
        with self.assertRaises(Blocked):calculate_policy_benefit(dict(benefit=benefit(),horizon_months=12))
    def test_monthly_support_horizon(self):
        b=benefit(amount_krw=200000,frequency='monthly',payment_count=12,start_month=3,status='confirmed');x=calculate_policy_benefit(dict(benefit=b,horizon_months=6));self.assertEqual(x['cash_support_krw'],800000)
    def test_restricted_points(self):
        x=calculate_policy_benefit(dict(benefit=benefit(delivery_type='restricted'),horizon_months=12,include_assumed=True));self.assertEqual(x['cash_support_krw'],0);self.assertEqual(x['restricted_or_noncash_krw'],2000000)
    def test_ineligible(self):self.assertEqual(calculate_policy_benefit(dict(benefit=benefit(status='ineligible'),horizon_months=12))['cash_support_krw'],0)
    def test_goal_plain(self):
        x=calculate_goal_amount(dict(target_amount_krw=30000000,initial_goal_assets_krw=2000000,months=36,monthly_contribution_krw=500000,usable_support_krw=2000000));self.assertEqual(x['projected_goal_amount_krw'],22000000);self.assertEqual(x['required_monthly_contribution_krw'],722223)
    def test_target_horizon_month_end(self):
        x=calculate_target_horizon(dict(as_of='2026-01-31',target_date='2026-02-28',target_date_precision='month'))
        self.assertEqual(x['target_period_months'],1)
        self.assertEqual(calculate_target_horizon(dict(as_of='2026-01-31',target_date='2026-02-27'))['target_period_months'],0)
        self.assertEqual(calculate_target_horizon(dict(as_of='2026-11-27',target_date='2026-11-26'))['target_period_months'],0)
    def test_target_horizon_from_profile(self):
        from datetime import date
        r=req(profile_view={'basic_profile':{'goals':[{'target_date':'2028-11-27'}]}})
        x=run_calculations(r,[call('calculate_target_horizon',{'target_date':{'ref':'profile.basic_profile.goals.0.target_date'}})],as_of=date(2026,11,27))
        self.assertEqual(x['status'],'completed')
        self.assertEqual(x['data']['calculations'][0]['data']['target_period_months'],24)
        json.dumps(x,ensure_ascii=False)
    def test_goal_period(self):self.assertEqual(solve_goal_period(dict(target_amount_krw=13000000,initial_goal_assets_krw=1000000,monthly_contribution_krw=500000,max_months=36))['required_months'],24)
    def test_goal_reverse_exact_boundary(self):
        for kind in ('simple','compound'):
            for timing in ('beginning','end'):
                for basis in ('gross','net'):
                    with self.subTest(kind=kind,timing=timing,basis=basis):
                        params=dict(term_months=24,annual_rate_pct='4.8',interest_type=kind,contribution_timing=timing,compounds_per_year=12 if kind=='compound' else None,tax_rate_pct='15.4')
                        x=solve_savings_goal(dict(target_amount_krw=13000000,initial_goal_assets_krw=1000000,usable_support_krw=2000000,monthly_budget_krw=500000,monthly_limit_krw=600000,amount_basis=basis,**params));m=x['required_monthly_contribution_krw'];key=basis+'_maturity_krw'
                        self.assertGreaterEqual(calculate_savings_maturity(dict(monthly_contribution_krw=m,**params))[key]+3000000,13000000)
                        self.assertLess(calculate_savings_maturity(dict(monthly_contribution_krw=m-1,**params))[key]+3000000,13000000)
    def test_goal_limit(self):
        x=solve_savings_goal(dict(target_amount_krw=13000000,initial_goal_assets_krw=0,term_months=12,annual_rate_pct='3.85',interest_type='simple',contribution_timing='beginning',amount_basis='gross',monthly_budget_krw=1000000,monthly_limit_krw=500000));self.assertFalse(x['goal_achieved']);self.assertEqual(x['max_monthly_contribution_krw'],500000);self.assertEqual(x['projected_goal_amount_krw'],6125125)
    def test_goal_unknown_tax(self):
        with self.assertRaises(Blocked):solve_savings_goal(dict(target_amount_krw=13000000,initial_goal_assets_krw=0,term_months=12,annual_rate_pct=3,interest_type='simple',contribution_timing='beginning',amount_basis='net',monthly_budget_krw=1000000))
    def test_goal_multi_allocation(self):
        x=allocate_goal_budget(dict(available_assets_krw=1000000,monthly_budget_krw=500000,goals=[dict(goal_ref='g1',target_amount_krw=4000000,allocated_initial_krw=1000000,months=12,priority=1),dict(goal_ref='g2',target_amount_krw=5000000,allocated_initial_krw=0,months=12,priority=2)]));self.assertEqual(sum(g['monthly_allocation_krw'] for g in x['roadmap']),500000)
    def test_goal_overallocate(self):
        with self.assertRaises(Blocked):allocate_goal_budget(dict(available_assets_krw=1000000,monthly_budget_krw=500000,goals=[dict(goal_ref='g1',target_amount_krw=4000000,allocated_initial_krw=1000001,months=12,priority=1)]))


class ProjectionTests(unittest.TestCase):
    def test_no_products(self):self.assertEqual(project_future_assets(projection())['projected_net_worth_krw'],25600000)
    def test_compound_plus_support(self):
        x=project_future_assets(projection(horizon_months=24,total_assets_krw=10000000,available_assets_krw=10000000,monthly_net_income_krw=2000000,monthly_living_expenses_krw=1500000,amount_basis='net',deposits=[dict(position_id='d1',start_month=1,terms=dep())],benefits=[benefit()],include_assumed_benefits=True))
        # independent known base + 24*500k + 2m support + after-tax 887803 interest
        self.assertEqual(x['projected_total_assets_krw'],24887803);self.assertEqual(x['projected_net_worth_krw'],24887803);self.assertEqual(x['total_cash_support_krw'],2000000);self.assertEqual(x['total_product_interest_krw'],887803);self.assertTrue(x['feasible'])
    def test_savings_not_double_counted(self):
        x=project_future_assets(projection(savings=[dict(position_id='s1',start_month=1,terms=sav())]))
        self.assertEqual(x['projected_total_assets_krw'],10000000+12*1300000+125125)
    def test_loan_not_income(self):
        x=project_future_assets(projection(horizon_months=1,monthly_net_income_krw=0,monthly_living_expenses_krw=0,loans=[dict(position_id='l1',start_month=1,terms=loan(principal_krw=5000000,term_months=12,repayment_method='bullet',annual_rate_pct=6))]));self.assertEqual(x['projected_total_assets_krw'],14975000);self.assertEqual(x['projected_total_debt_krw'],5000000);self.assertEqual(x['projected_net_worth_krw'],9975000)
    def test_debt_principal_not_expense(self):
        x=project_future_assets(projection(horizon_months=2,total_debt_krw=200000,monthly_debt_payment_krw=110000,existing_debt_schedule=[dict(month=1,principal_krw=100000,interest_krw=10000),dict(month=2,principal_krw=100000,interest_krw=5000)],monthly_net_income_krw=0,monthly_living_expenses_krw=0));self.assertEqual(x['projected_total_debt_krw'],0);self.assertEqual(x['projected_net_worth_krw'],9785000)
    def test_existing_debt_needs_schedule(self):
        with self.assertRaises(Blocked):project_future_assets(projection(total_debt_krw=6000000,monthly_debt_payment_krw=200000))
    def test_deposit_asset_transfer(self):
        x=project_future_assets(projection(horizon_months=1,monthly_net_income_krw=0,monthly_living_expenses_krw=0,events=[dict(event_id='bond',month=1,amount_krw=5000000,kind='asset_transfer')]));self.assertEqual(x['projected_total_assets_krw'],10000000);self.assertEqual(x['ending_cash_krw'],0)
    def test_restricted_support_not_asset(self):
        x=project_future_assets(projection(benefits=[benefit(delivery_type='restricted')],include_assumed_benefits=True));self.assertEqual(x['projected_total_assets_krw'],25600000);self.assertEqual(x['total_cash_support_krw'],0)
    def test_expense_offset(self):
        x=project_future_assets(projection(horizon_months=1,benefits=[benefit(delivery_type='expense_offset')],include_assumed_benefits=True,eligible_expense_monthly_krw=100000));self.assertEqual(x['total_expense_offset_krw'],100000);self.assertEqual(x['projected_total_assets_krw'],11400000)
    def test_expense_offset_missing_eligible_cost(self):
        with self.assertRaises(Blocked):project_future_assets(projection(benefits=[benefit(delivery_type='expense_offset')],include_assumed_benefits=True))
    def test_duplicate_effect(self):
        with self.assertRaises(ValidationError):project_future_assets(projection(benefits=[benefit()],deposits=[dict(position_id='d1',start_month=1,terms=dep(principal_krw=1000000),included_effect_ids=['effect1'])],include_assumed_benefits=True))
    def test_duplicate_benefit(self):
        with self.assertRaises(ValidationError):project_future_assets(projection(benefits=[benefit(),benefit(effect_id='different')],include_assumed_benefits=True))
    def test_unmatured_no_renewal(self):
        x=project_future_assets(projection(horizon_months=3,deposits=[dict(position_id='d1',start_month=1,terms=dep(principal_krw=1000000))]));self.assertEqual(x['schedule'][-1]['unmatured_principal_krw'],1000000);self.assertEqual(x['total_product_interest_krw'],0)
    def test_cash_deficit_not_feasible(self):
        x=project_future_assets(projection(horizon_months=1,available_assets_krw=0,monthly_net_income_krw=10000000,monthly_living_expenses_krw=0,deposits=[dict(position_id='d1',start_month=1,terms=dep(principal_krw=1000000,term_months=1))]));self.assertFalse(x['feasible']);self.assertEqual(x['first_cash_deficit']['phase'],'beginning')
    def test_available_assets_conflict(self):
        with self.assertRaises(ValidationError):project_future_assets(projection(total_assets_krw=10,available_assets_krw=100))
    def test_random_accounting_identity(self):
        rng=random.Random(20261127)
        for _ in range(80):
            income=rng.randint(0,3000000);cost=rng.randint(0,1000000);m=rng.randint(1,24);p=rng.randint(0,5000000);support=rng.randint(0,2000000);rate=D(rng.randint(0,1000))/100
            terms=dep(principal_krw=p,term_months=m,interest_type='simple',annual_rate_pct=rate,compounds_per_year=None,tax_rate_pct=0)
            x=project_future_assets(projection(horizon_months=m,monthly_net_income_krw=income,monthly_living_expenses_krw=cost,deposits=[dict(position_id='d1',start_month=1,terms=terms)],benefits=[benefit(amount_krw=support)],include_assumed_benefits=True))
            expected=10000000+m*(income-cost)+support+rounded(D(p)*rate*m/1200)
            self.assertEqual(x['projected_net_worth_krw'],expected)


class AdapterAndAgentTests(unittest.TestCase):
    def test_invalid_tool_requests_never_publish_calculations(self):
        invalid_calls = (
            call("unregistered_calculation"),
            call("calculate_savings_principal", {"monthly_contribution_krw": "invalid"}),
            call("calculate_scoped_cashflow"),
        )
        for tool_call in invalid_calls:
            with self.subTest(tool=tool_call["name"]):
                result = run_calculations(req(), [tool_call])
                self.assertIn(result["status"], {"failed", "needs_input"})
                self.assertFalse(result["evidence_refs"])
                self.assertFalse(result["data"].get("metrics"))
    def test_tool_discovery(self):
        specs=discover_tools()
        expected={'allocate_goal_budget','allocate_goal_schedule','calculate_cashflow','calculate_debt_burden','calculate_deposit_allocation',
                  'calculate_deposit_maturity','calculate_early_repayment','calculate_early_termination','calculate_funding_gap','calculate_goal_amount',
                  'calculate_housing_funding_gap','calculate_loan_schedule','calculate_net_worth','calculate_policy_benefit','calculate_savings_principal',
                  'calculate_savings_capacity','calculate_savings_maturity','calculate_savings_principal','calculate_strategy_assets','calculate_switch_break_even_rate','calculate_target_horizon',
                  'estimate_savings_termination','project_future_assets','solve_goal_period','solve_loan_capacity','solve_savings_goal',
                  'calculate_scoped_goal_funding','calculate_scoped_goal_debt',
                  'calculate_scoped_reallocation','calculate_scoped_housing_cost'}
        self.assertEqual(set(specs),expected);self.assertTrue(all(s.description and s.schema.model_fields for s in specs.values()))
    def test_document_candidate_rate(self):
        r=req(upstream_results=candidate_result([deposit_candidate()]));idx=candidate_index(r);values,meta=candidate_terms(idx['product/r_product/c1'],kind='deposit',principal_krw=5000000)
        self.assertEqual(values['annual_rate_pct'],D('3.6'));self.assertEqual(calculate_deposit_maturity(values)['gross_interest_krw'],180000);self.assertEqual(meta['evidence_refs'],['doc_example_base'])
    def test_candidate_ambiguous_option(self):
        c=deposit_candidate();c['rate_options'].append({**c['rate_options'][0],'rate_option_id':'second','term_months':24,'base_rate':4.2})
        idx=candidate_index(req(upstream_results=candidate_result([c])))
        with self.assertRaises(Blocked):candidate_terms(idx['product/r_product/c1'],kind='deposit',principal_krw=5000000)
        vals,_=candidate_terms(idx['product/r_product/c1'],kind='deposit',rate_option_id='second',principal_krw=5000000);self.assertEqual(vals['term_months'],24);self.assertEqual(vals['annual_rate_pct'],D('4.2'))
    def test_missing_candidate_rate(self):
        c=deposit_candidate();c['rate_options'][0]['base_rate']=None
        with self.assertRaises(Blocked):candidate_terms(candidate_index(req(upstream_results=candidate_result([c])))['product/r_product/c1'],kind='deposit',principal_krw=5000000)
    def test_candidate_no_rate_override(self):
        with self.assertRaises(Blocked):candidate_terms(candidate_index(req(upstream_results=candidate_result([deposit_candidate()])))['product/r_product/c1'],kind='deposit',principal_krw=5000000,annual_rate_pct=50)
    def test_candidate_max_rate_conditional(self):
        val,meta=candidate_terms(candidate_index(req(upstream_results=candidate_result([savings_candidate()])))['product/r_product/s1'],kind='savings',monthly_contribution_krw=500000,rate_basis='max_rate',contribution_timing='beginning')
        self.assertEqual(val['annual_rate_pct'],D('3.85'));self.assertEqual(meta['value_kind'],'assumed');self.assertTrue(meta['warnings'])
    def test_limit_unknown_raw(self):
        c=savings_candidate();c.pop('monthly_limit_krw');c['max_limit']=1000
        val,meta=candidate_terms(candidate_index(req(upstream_results=candidate_result([c])))['product/r_product/s1'],kind='savings',monthly_contribution_krw=500000,rate_basis='max_rate',contribution_timing='beginning');self.assertEqual(val['monthly_contribution_krw'],500000);self.assertTrue(any('한도' in s for s in meta['warnings']))
    def test_limit_known(self):
        with self.assertRaises(Blocked):candidate_terms(candidate_index(req(upstream_results=candidate_result([savings_candidate()])))['product/r_product/s1'],kind='savings',monthly_contribution_krw=700000,rate_basis='max_rate',contribution_timing='beginning')
    def test_loan_candidate_ambiguous_installment(self):
        c=loan_candidate();c['rate_options'][0]['repayment_type']='분할상환방식'
        with self.assertRaises(Blocked):candidate_terms(candidate_index(req(upstream_results=candidate_result([c])))['product/r_product/l1'],kind='loan',rate_basis='average_rate',principal_krw=5000000,term_months=12)
    def test_cross_scenario_and_stale_results(self):
        for source in (candidate_result([deposit_candidate()],scenario_id='s_other'),candidate_result([deposit_candidate()],revision=0)):
            with self.assertRaises(Blocked):candidate_index(req(scenario_id='s1',upstream_results=source))
    def test_three_candidate_limit(self):
        rows=[dict(deposit_candidate(),candidate_id=str(i)) for i in range(4)]
        with self.assertRaises(Blocked):candidate_index(req(upstream_results=candidate_result(rows)))
    def test_raw_policy_description_blocks(self):
        raw={'candidate_id':'p1','policy_id':'20261113005400214853','benefits':[{'benefit_id':'20261113005400214853:001','description':'1회 200만원 우리카드 선포인트 지급','delivery_method':'카드 포인트'}]}
        with self.assertRaises(Blocked):candidate_benefit(candidate_index(req(upstream_results=candidate_result([raw],task_id='policy')))['policy/r_product/p1'],'20261113005400214853:001')
    def test_eligibility_not_payment(self):
        raw={'candidate_id':'p1','policy_id':'p','eligibility':{'status':'eligible'},'benefits':[benefit(status='confirmed')]}
        data,_=candidate_benefit(candidate_index(req(upstream_results=candidate_result([raw],task_id='policy')))['policy/r_product/p1'],'benefit1');self.assertEqual(data['status'],'assumed')
    def test_holdings_not_assumed_complete(self):
        r=req(profile_view={'financial_profile':{'holdings':[]}});self.assertNotIn('existing_monthly_contribution_krw',profile_fields(r))
    def test_holding_dedup_and_deposit(self):
        h={'holding_id':'h','status':'active','product_type':'savings','monthly_contribution_krw':300000}
        r=req(profile_view={'holdings_complete':True,'financial_profile':{'holdings':[h,h,{'holding_id':'d','status':'active','product_type':'deposit','monthly_contribution_krw':None}]}})
        self.assertEqual(profile_fields(r)['existing_monthly_contribution_krw'],300000)
    def test_f02_actual_supervisor_objective(self):
        r=req(task_id='fund_total',objective='매월 500,000원을 24개월 납입하는 경우의 이자 제외 총 납입 원금을 계산하고, 금리 미반영임을 명시한다.',user_query='매달 50만 원씩 2년 동안 모으면 얼마야?')
        x=run_calculations(r,[call('calculate_savings_principal',{'monthly_contribution_krw':{'quote':'50만 원'},'term_months':{'quote':'2년'}})],expected_tools=['calculate_savings_principal']);self.assertEqual(x['status'],'completed');self.assertEqual(x['data']['calculations'][0]['data']['principal_krw'],12000000);self.assertEqual(x['task_id'],'fund_total');json.dumps(x,ensure_ascii=False)
    def test_b07_actual_supervisor_objective(self):
        r=req(task_id='move_cashflow',objective='가용자산 500만 원, 월 실수령 280만 원, 현재 생활비 150만 원 및 월세 60만 원을 반영해 보증금 마련 부족분과 독립 후 월 저축 여력을 평가한다. 선행 조사에서 확인된 지원·대출 조건을 반영하되 상환액이나 초기 이사비 등 미확정 값은 조건부로 구분한다.',user_query='보증금 1,000만 원에 월세 60만 원인 집으로 독립하고 싶어.',profile_view={'financial_profile':{'available_assets_krw':5000000,'monthly_net_income_krw':2800000,'monthly_living_expenses_krw':1500000,'monthly_debt_payment_krw':0},'horizon_months':12},upstream_results=candidate_result([loan_candidate()]))
        x=run_calculations(r,[call('calculate_funding_gap',{'target_amount_krw':{'quote':'1,000만 원'}},'gap'),call('calculate_loan_schedule',{'candidate_terms':{'candidate_ref':'product/r_product/l1','kind':'loan','rate_basis':'average_rate','principal_krw':{'ref':'result.gap.funding_gap_krw'},'term_months':{'ref':'profile.horizon_months'}}},'loan'),call('calculate_cashflow',{'additional_monthly_expense_krw':{'quote':'60만 원'},'new_monthly_debt_payment_krw':{'ref':'result.loan.first_month_payment_krw'}},'flow')],expected_tools=['calculate_funding_gap','calculate_loan_schedule','calculate_cashflow']);self.assertEqual(x['status'],'completed');self.assertEqual(x['data']['calculations'][2]['data']['monthly_surplus_krw'],682125);self.assertEqual(x['data']['calculations'][1]['data']['last_month_payment_krw'],5017875)
    def test_c05_partial_result(self):
        r=req(profile_view={'financial_profile':{'monthly_net_income_krw':2500000,'monthly_living_expenses_krw':None,'monthly_debt_payment_krw':None,'total_assets_krw':10000000,'total_debt_krw':0}})
        x=run_calculations(r,[call('calculate_cashflow'),call('calculate_net_worth')]);self.assertEqual(x['status'],'needs_input');self.assertIn('monthly_living_expenses_krw',x['needed_fields']);self.assertEqual(x['data']['calculations'][1]['data']['net_worth_krw'],10000000)
    def test_candidate_goal_runner(self):
        r=req(objective='목표 1,300만 원, 월 100만 원',user_query='목표 1,300만 원',profile_view={'financial_profile':{'available_assets_krw':0}},upstream_results=candidate_result([savings_candidate()]))
        x=run_calculations(r,[call('solve_savings_goal',{'candidate_goal_terms':{'candidate_ref':'product/r_product/s1','rate_basis':'max_rate','contribution_timing':'beginning'},'target_amount_krw':{'quote':'1,300만 원'},'initial_goal_assets_krw':{'ref':'profile.financial_profile.available_assets_krw'},'monthly_budget_krw':{'quote':'100만 원'},'amount_basis':'gross'})]);self.assertEqual(x['status'],'completed');self.assertEqual(x['data']['calculations'][0]['data']['max_monthly_contribution_krw'],600000)
    def test_direct_llm_numbers_blocked(self):
        x=run_calculations(req(),[call('calculate_savings_principal',{'monthly_contribution_krw':500000,'term_months':24})]);self.assertEqual(x['status'],'needs_input')
    def test_fabricated_quote(self):
        x=run_calculations(req(user_query='매월 10만 원'),[call('calculate_savings_principal',{'monthly_contribution_krw':{'quote':'500만 원'},'term_months':{'quote':'24개월'}})]);self.assertEqual(x['status'],'needs_input')
    def test_required_tool_completion(self):
        x=run_calculations(req(profile_view={'financial_profile':{'total_assets_krw':100,'total_debt_krw':0}}),[call('calculate_net_worth')],expected_tools=['calculate_funding_gap']);self.assertEqual(x['status'],'needs_input');self.assertIn('required_tool:calculate_funding_gap',x['needed_fields'])
    def test_missing_control(self):
        x=run_calculations(req(),[{'name':'request_missing_inputs','tool_name':'calculate_cashflow','arguments':{}}]);self.assertEqual(x['status'],'needs_input');self.assertIn('monthly_net_income_krw',x['needed_fields'])
    def test_mock_tool_call(self):
        class MockModel:
            def bind_tools(self,tools,tool_choice):self.tools=tools;return self
            def invoke(self,messages,**kwargs):
                return SimpleNamespace(tool_calls=[{'name':'calculate_savings_principal','args':{'arguments':{'monthly_contribution_krw':{'quote':'50만 원'},'term_months':{'quote':'24개월'}}}}],invalid_tool_calls=[])
        x=run_fund_agent(req(objective='50만 원, 24개월 원금 계산'),model=MockModel(),expected_tools=['calculate_savings_principal']);self.assertEqual(x['status'],'completed');self.assertEqual(x['data']['calculations'][0]['data']['principal_krw'],12000000)
    def test_interest_excluded_goal_repairs_wrong_savings_tool(self):
        class Model:
            def bind_tools(self, tools, tool_choice):
                return self

            def invoke(self, messages, **kwargs):
                return SimpleNamespace(tool_calls=[{
                    'name': 'solve_savings_goal',
                    'args': {'arguments': {
                        'target_amount_krw': {'quote': '20000000원'},
                        'initial_goal_assets_krw': {'quote': '0원'},
                        'term_months': {'quote': '24개월'},
                    }},
                }], invalid_tool_calls=[])

        request = req(
            objective='이자 제외 목표 20000000원, 24개월. 초기 목표 자산은 0원, 월 납입액은 0원으로 두고 역산.',
            user_query='이자 제외 목표를 위해 매달 얼마를 모아야 하나요?',
        )
        result = run_fund_agent(request, model=Model())
        self.assertEqual(result['status'], 'completed')
        calculation = result['data']['calculations'][0]
        self.assertEqual(calculation['tool'], 'calculate_goal_amount')
        self.assertEqual(calculation['data']['required_monthly_contribution_krw'], 833334)

    def test_interest_goal_repair_requires_explicit_zero_contribution(self):
        class Model:
            def bind_tools(self, tools, tool_choice):
                return self

            def invoke(self, messages, **kwargs):
                return SimpleNamespace(tool_calls=[{
                    'name': 'solve_savings_goal',
                    'args': {'arguments': {
                        'target_amount_krw': {'quote': '20000000원'},
                        'initial_goal_assets_krw': {'quote': '0원'},
                        'term_months': {'quote': '24개월'},
                    }},
                }], invalid_tool_calls=[])

        for objective in (
            '이자 제외 목표 20000000원, 24개월, 초기 자산 0원.',
            '이자 포함 목표 20000000원, 24개월, 초기 자산 0원, 월 납입액은 0원.',
        ):
            with self.subTest(objective=objective):
                result = run_fund_agent(req(objective=objective), model=Model())
                self.assertEqual(result['status'], 'needs_input')
                self.assertEqual(result['data']['calculations'][0]['tool'], 'solve_savings_goal')

    def test_maturity_recovers_explicit_interest_terms(self):
        source = '예금 1000만 원, 12개월, 연 3%, 월복리, 이자소득세 15.4% 가정'
        result = run_calculations(req(source_quotes=[source]), [call('calculate_deposit_maturity', {
            'principal_krw': {'quote': '1000만 원'},
            'term_months': {'quote': '12개월'},
            'annual_rate_pct': {'quote': '3%'},
        })])
        self.assertEqual(result['status'], 'completed')
        calculation = result['data']['calculations'][0]
        inputs = result['data']['calculation_evidence'][calculation['evidence_ref']]['inputs']
        self.assertEqual(inputs['interest_type'], 'compound')
        self.assertEqual(inputs['compounds_per_year'], 12)
        self.assertEqual(inputs['tax_rate_pct'], '15.4')
        self.assertIsNotNone(calculation['data']['net_interest_krw'])

    def test_maturity_does_not_guess_ambiguous_interest_terms(self):
        source = '예금 1000만 원, 12개월, 연 3%, 단리 또는 월복리, 이자소득세 10% 또는 15.4%'
        result = run_calculations(req(source_quotes=[source]), [call('calculate_deposit_maturity', {
            'principal_krw': {'quote': '1000만 원'},
            'term_months': {'quote': '12개월'},
            'annual_rate_pct': {'quote': '3%'},
        })])
        self.assertEqual(result['status'], 'needs_input')
        self.assertIn('interest_type', result['needed_fields'])

    def test_maturity_frequency_recovers_matching_direct_or_unquoted_value(self):
        source = '예금 1000만 원, 12개월, 연 3%, 매월 납입, 월복리'
        for frequency in (12, {'quote': '12회'}, {'quote': '12'}, {'quote': '매월'}):
            with self.subTest(frequency=frequency):
                result = run_calculations(req(source_quotes=[source]), [call('calculate_deposit_maturity', {
                    'principal_krw': {'quote': '1000만 원'},
                    'term_months': {'quote': '12개월'},
                    'annual_rate_pct': {'quote': '3%'},
                    'interest_type': 'compound',
                    'compounds_per_year': frequency,
                })])
                self.assertEqual(result['status'], 'completed')
                calculation = result['data']['calculations'][0]
                evidence = result['data']['calculation_evidence'][calculation['evidence_ref']]
                self.assertIn({'field': 'compounds_per_year', 'quote': '월복리'}, evidence['provenance'])

    def test_maturity_frequency_rejects_unverified_or_conflicting_values(self):
        for source, frequency in (
            ('예금 1000만 원, 12개월, 연 3%, 복리', 12),
            ('예금 1000만 원, 12개월, 연 3%, 복리', {'quote': '12'}),
            ('예금 1000만 원, 12개월, 연 3%, 월복리', 4),
            ('예금 1000만 원, 12개월, 연 3%, 월복리 또는 분기복리', 12),
            ('예금 1000만 원, 12개월, 연 3%, 매월 납입, 분기복리', {'quote': '매월'}),
            ('예금 1000만 원, 12개월, 연 3%, 매월 납입, 복리', {'quote': '매월'}),
        ):
            with self.subTest(source=source, frequency=frequency):
                result = run_calculations(req(source_quotes=[source]), [call('calculate_deposit_maturity', {
                    'principal_krw': {'quote': '1000만 원'},
                    'term_months': {'quote': '12개월'},
                    'annual_rate_pct': {'quote': '3%'},
                    'interest_type': 'compound',
                    'compounds_per_year': frequency,
                })])
                self.assertEqual(result['status'], 'needs_input')

    def test_switch_redeposit_is_added_when_explicit_and_omitted(self):
        class Model:
            def bind_tools(self, tools, tool_choice):
                return self

            def invoke(self, messages, **kwargs):
                return SimpleNamespace(tool_calls=[{
                    'name': 'estimate_savings_termination',
                    'args': {'alias': 'refund', 'arguments': {
                        'monthly_contribution_krw': {'quote': '30만 원'},
                        'paid_months': {'quote': '12개월'},
                        'assumed_early_termination_rate_pct': {'quote': '2.3%'},
                        'contribution_timing': 'beginning',
                    }},
                }], invalid_tool_calls=[])

        objective = ('월 30만 원 12개월 납입, 중도해지이율 2.3%. '
                     '환급금 전액을 12개월짜리 예금에 연 4.21% 단리로 재예치할게요.')
        result = run_fund_agent(req(objective=objective, user_query=objective), model=Model())
        self.assertEqual(result['status'], 'completed')
        self.assertEqual([c['tool'] for c in result['data']['calculations']],
                         ['estimate_savings_termination', 'calculate_deposit_maturity'])
        self.assertEqual(result['data']['calculations'][1]['data']['gross_maturity_krw'], 3798298)

    def test_switch_redeposit_requires_unambiguous_conditions(self):
        class Model:
            def bind_tools(self, tools, tool_choice):
                return self

            def invoke(self, messages, **kwargs):
                return SimpleNamespace(tool_calls=[{
                    'name': 'estimate_savings_termination',
                    'args': {'alias': 'refund', 'arguments': {
                        'monthly_contribution_krw': {'quote': '30만 원'},
                        'paid_months': {'quote': '12개월'},
                        'assumed_early_termination_rate_pct': {'quote': '2.3%'},
                        'contribution_timing': 'beginning',
                    }},
                }], invalid_tool_calls=[])

        prefix = '월 30만 원 12개월 납입, 중도해지이율 2.3%. 해지 후 재예치. '
        for conditions in (
            '남은 기간 12개월. 세전 단리 가정.',
            'redeposit_rate_pct=4.21%. 세전 단리 가정.',
            'redeposit_rate_pct=4.21%. 남은 기간 12개월. 복리 가정.',
            'redeposit_rate_pct=4.21%, redeposit_rate_pct=5%. 남은 기간 12개월. 세전 단리 가정.',
        ):
            with self.subTest(conditions=conditions):
                objective = prefix + conditions
                result = run_fund_agent(req(objective=objective, user_query=objective), model=Model())
                self.assertEqual([c['tool'] for c in result['data']['calculations']],
                                 ['estimate_savings_termination'])

    def test_maturity_accepts_quoted_rate_and_duration_labels(self):
        scenarios = (
            ('매달 50만 원, 24개월, 연 5.00%', '연 5.00%', '24개월'),
            ('monthly_krw=500000원, months=24개월, rate_pct=5%',
             'rate_pct=5%', 'months=24개월'),
        )
        for source, rate, term in scenarios:
            with self.subTest(source=source):
                result = run_calculations(req(source_quotes=[source]), [call('calculate_savings_maturity', {
                    'monthly_contribution_krw': {'quote': '500000원' if 'monthly_krw' in source else '50만 원'},
                    'term_months': {'quote': term},
                    'annual_rate_pct': {'quote': rate},
                    'interest_type': 'simple',
                    'contribution_timing': 'beginning',
                })])
                self.assertEqual(result['status'], 'completed')
                self.assertEqual(result['data']['calculations'][0]['data']['gross_interest_krw'], 625000)

    def test_rate_and_duration_labels_reject_unrelated_or_truncated_values(self):
        for source, field, quote in (
            ('금리 연 15.00%, 24개월', 'annual_rate_pct', '연 5.00%'),
            ('금리 연 5%, 124개월', 'term_months', 'months=24개월'),
            ('세율 5%, 24개월', 'annual_rate_pct', '세율 5%'),
            ('금리 5%, paid_months=24개월', 'term_months', 'paid_months=24개월'),
        ):
            with self.subTest(source=source, field=field):
                args = {
                    'monthly_contribution_krw': {'quote': '50만 원'},
                    'term_months': {'quote': '24개월'},
                    'annual_rate_pct': {'quote': '5%'},
                    'interest_type': 'simple',
                    'contribution_timing': 'beginning',
                }
                args[field] = {'quote': quote}
                result = run_calculations(req(source_quotes=[source + ', 월 50만 원']), [
                    call('calculate_savings_maturity', args)
                ])
                self.assertEqual(result['status'], 'needs_input')

    def test_model_null_maturity_terms_use_explicit_source(self):
        class Model:
            def bind_tools(self, tools, tool_choice):
                return self

            def invoke(self, messages, **kwargs):
                return SimpleNamespace(tool_calls=[{
                    'name': 'calculate_savings_maturity',
                    'args': {'arguments': {
                        'monthly_contribution_krw': {'quote': '30만 원'},
                        'term_months': {'quote': '24개월'},
                        'annual_rate_pct': {'quote': '4%'},
                        'interest_type': 'compound',
                        'contribution_timing': 'beginning',
                        'compounds_per_year': None,
                        'tax_rate_pct': None,
                    }},
                }], invalid_tool_calls=[])

        source = '매월 초 30만 원, 24개월, 연 4%, 월복리, 이자소득세 15.4%'
        result = run_fund_agent(req(user_query=source, objective=source), model=Model())
        self.assertEqual(result['status'], 'completed')
        calculation = result['data']['calculations'][0]
        evidence = result['data']['calculation_evidence'][calculation['evidence_ref']]
        self.assertIn({'field': 'compounds_per_year', 'quote': '월복리'}, evidence['provenance'])
        self.assertIn({'field': 'tax_rate_pct', 'quote': '이자소득세 15.4%'}, evidence['provenance'])
        self.assertIsNotNone(calculation['data']['net_interest_krw'])

    def test_model_null_maturity_terms_need_unambiguous_source(self):
        class Model:
            def bind_tools(self, tools, tool_choice):
                return self

            def invoke(self, messages, **kwargs):
                return SimpleNamespace(tool_calls=[{
                    'name': 'calculate_savings_maturity',
                    'args': {'arguments': {
                        'monthly_contribution_krw': {'quote': '30만 원'},
                        'term_months': {'quote': '24개월'},
                        'annual_rate_pct': {'quote': '4%'},
                        'interest_type': 'compound',
                        'contribution_timing': 'beginning',
                        'compounds_per_year': None,
                        'tax_rate_pct': None,
                    }},
                }], invalid_tool_calls=[])

        for terms in ('복리', '월복리 또는 분기복리, 이자소득세 15.4%'):
            with self.subTest(terms=terms):
                source = f'매월 초 30만 원, 24개월, 연 4%, {terms}'
                result = run_fund_agent(req(user_query=source, objective=source), model=Model())
                self.assertEqual(result['status'], 'needs_input')
                self.assertIn('compounds_per_year', result['needed_fields'])

    def test_direct_maturity_call_preserves_explicit_null(self):
        source = '매달 30만 원, 24개월, 연 4%, 월복리, 이자소득세 15.4%'
        result = run_calculations(req(source_quotes=[source]), [call('calculate_savings_maturity', {
            'monthly_contribution_krw': {'quote': '30만 원'},
            'term_months': {'quote': '24개월'},
            'annual_rate_pct': {'quote': '4%'},
            'interest_type': 'compound',
            'contribution_timing': 'beginning',
            'compounds_per_year': None,
            'tax_rate_pct': None,
        })])
        self.assertEqual(result['status'], 'needs_input')
        self.assertIn('compounds_per_year', result['needed_fields'])


    def test_ordinary_maturity_uses_stated_timing_and_tax(self):
        from agent.node_agents.fund_agent.testing.evaluator import ReplayModel

        args = {
            'monthly_contribution_krw': {'quote': '24만 원'}, 'term_months': {'quote': '10개월'},
            'annual_rate_pct': {'quote': '4.2%'}, 'interest_type': 'simple', 'contribution_timing': 'beginning',
        }
        question = '매달 마지막 날 24만 원씩 10개월 넣는 적금, 연 4.2% 단리, 세금은 10%라면 세후 얼마예요?'
        result = run_fund_agent(req(objective=question, user_query=question),
                                model=ReplayModel([call('calculate_savings_maturity', args)]))
        self.assertEqual(result['status'], 'completed')
        maturity = result['data']['calculations'][0]['data']
        self.assertEqual(maturity['net_maturity_krw'], 2_434_020)

        unknown = '월 24만 원씩 10개월 넣는 적금, 연 4.2% 단리인데 납입일을 아직 정하지 않았어요.'
        result = run_fund_agent(req(objective=unknown, user_query=unknown),
                                model=ReplayModel([call('calculate_savings_maturity', args)]))
        self.assertEqual(result['status'], 'needs_input')
        self.assertIn('contribution_timing', result['needed_fields'])
        principal, = [row for row in result['data']['calculations'] if row['status'] == 'completed']
        self.assertEqual(principal['data']['principal_krw'], 2_400_000)

    def test_ordinary_net_maturity_keeps_gross_when_tax_is_unverified(self):
        from agent.node_agents.fund_agent.testing.evaluator import ReplayModel

        args = {'principal_krw': {'quote': '400만 원'}, 'term_months': {'quote': '6개월'},
                'annual_rate_pct': {'quote': '3.6%'}, 'interest_type': 'simple',
                'tax_rate_pct': {'quote': '3.6%'}}
        question = '400만 원을 6개월 예치하고 연 3.6% 단리로 보면 세금 떼고 얼마나 받나요?'
        result = run_fund_agent(req(objective=question, user_query=question),
                                model=ReplayModel([call('calculate_deposit_maturity', args)]))
        self.assertEqual(result['status'], 'needs_input')
        self.assertIn('tax_rate_pct', result['needed_fields'])
        maturity = result['data']['calculations'][0]['data']
        self.assertEqual(maturity['gross_maturity_krw'], 4_072_000)
        self.assertIsNone(maturity['net_maturity_krw'])

        for suffix in ('세후는 궁금하지 않아요.', '세전 기준으로만 보여주세요.'):
            with self.subTest(suffix=suffix):
                gross_question = '400만 원을 6개월 예치하고 연 3.6% 단리로 계산해 주세요. ' + suffix
                gross_result = run_fund_agent(req(objective=gross_question, user_query=gross_question),
                                              model=ReplayModel([call('calculate_deposit_maturity', args)]))
                self.assertEqual(gross_result['status'], 'completed')
                self.assertEqual(gross_result['data']['calculations'][0]['data']['gross_maturity_krw'], 4_072_000)

    def test_compounding_frequency_cannot_be_taken_from_the_term(self):
        from agent.node_agents.fund_agent.runtime.tool_manager import quote_value

        source = ('12개월 동안 복리예요. 연 5%를 가정해요.',)
        for quote in ('12개월', '12', '5'):
            with self.subTest(quote=quote), self.assertRaises(Blocked):
                quote_value(quote, 'compounds_per_year', source)
        self.assertEqual(quote_value('연 4회', 'compounds_per_year', ('연 4회 복리로 계산해요.',)), 4)

    def test_switch_does_not_copy_existing_instalment_to_new_savings(self):
        from agent.node_agents.fund_agent.testing.evaluator import ReplayModel

        original = ('18개월짜리 적금에 월 19만 원씩 매월 말 납입했고 약정은 연 3% 단리예요. '
                    '지금까지 7개월 냈고, 해지 이율은 0.8%로 가정해요. 해지하고 새 정기적금에 갈아타려고 해요. '
                    '새 적금 조건은 연 4.2% 단리, 11개월 월말 납입이에요.')
        refund = call('estimate_savings_termination', {
            'monthly_contribution_krw': {'quote': '19만 원'}, 'paid_months': {'quote': '7개월'},
            'assumed_early_termination_rate_pct': {'quote': '0.8%'}, 'contribution_timing': 'end',
        }, alias='termination')
        existing = call('calculate_savings_maturity', {
            'monthly_contribution_krw': {'quote': '19만 원'}, 'term_months': {'quote': '18개월'},
            'annual_rate_pct': {'quote': '3%'}, 'interest_type': 'simple', 'contribution_timing': 'end',
        }, alias='existing')
        new = call('calculate_savings_maturity', {
            'monthly_contribution_krw': {'quote': '19만 원'}, 'term_months': {'quote': '11개월'},
            'annual_rate_pct': {'quote': '4.2%'}, 'interest_type': 'simple', 'contribution_timing': 'end',
        }, alias='new')

        for suffix, status, amount in (
            ('', 'needs_input', '19만 원'),
            (' 새 적금에는 월 27만 원씩 넣을게요.', 'completed', '27만 원'),
            (' 새 적금에는 납입액을 그대로 넣을게요.', 'completed', '19만 원'),
            (' 새 적금에는 월 27만 원 또는 30만 원을 고려 중이에요.', 'needs_input', '19만 원'),
        ):
            with self.subTest(suffix=suffix):
                query = original + suffix
                selected = {**new, 'arguments': {**new['arguments'], 'monthly_contribution_krw': {'quote': amount}}}
                result = run_fund_agent(req(objective=query, user_query=query), model=ReplayModel([refund, existing, selected]))
                records = {row['alias']: row for row in result['data']['calculations']}
                self.assertEqual(result['status'], status)
                self.assertEqual(records['termination']['status'], 'completed')
                self.assertEqual(records['existing']['status'], 'completed')
                self.assertEqual(records['new']['status'], status)
                if status == 'needs_input':
                    self.assertIn('monthly_contribution_krw', result['needed_fields'])


        explicit = original.split(' 새 적금 조건은', 1)[0] + ' 신규 적금에 월말 27만 원씩 11개월 연 4.2% 단리로 납입할게요.'
        result = run_fund_agent(req(objective=explicit, user_query=explicit), model=ReplayModel([refund, existing]))
        self.assertEqual(result['status'], 'completed')
        maturities = [row['data']['gross_maturity_krw'] for row in result['data']['calculations']
                      if row['tool'] == 'calculate_savings_maturity']
        self.assertEqual(maturities[-1], 3_021_975)

    def test_quote_parses_stated_switch_rates_and_comparison_horizon(self):
        from agent.node_agents.fund_agent.runtime.tool_manager import quote_value

        source = '약정 4.2%, 신규 적금 6.00%, 남은 기간 12개월, 12개월 뒤'
        for quote, key, expected in (
            ('약정 4.2%', 'annual_rate_pct', D('4.2')),
            ('신규 적금 6.00%', 'annual_rate_pct', D('6.00')),
            ('남은 기간 12개월', 'horizon_months', 12),
            ('12개월 뒤', 'horizon_months', 12),
        ):
            with self.subTest(quote=quote):
                self.assertEqual(quote_value(quote, key, (source,)), expected)

    def test_comparison_horizon_cannot_be_used_as_contract_duration(self):
        from agent.node_agents.fund_agent.runtime.tool_manager import quote_value

        source = '기존 적금 24개월, 남은 기간 12개월, 12개월 뒤'
        for quote in ('남은 기간 12개월', '12개월 뒤'):
            with self.subTest(quote=quote), self.assertRaises(Blocked):
                quote_value(quote, 'term_months', (source,))

    def test_switch_rate_labels_require_exact_source(self):
        from agent.node_agents.fund_agent.runtime.tool_manager import quote_value

        for quote, source in (
            ('약정 4.2%', '약정 14.2%'),
            ('신규 적금 6.00%', '기존 적금 6.00%'),
            ('이자소득세 15.4%', '이자소득세 15.4%'),
        ):
            with self.subTest(quote=quote), self.assertRaises(Blocked):
                quote_value(quote, 'annual_rate_pct', (source,))

    def test_termination_accepts_quoted_payment_labels(self):
        source = ('매달 300,000원씩, paid_months=12개월, '
                  'early_termination_rate_pct=2.3%, 납입은 매월 초')
        result = run_calculations(req(source_quotes=[source]), [call('estimate_savings_termination', {
            'monthly_contribution_krw': {'quote': '매달 300,000원씩'},
            'paid_months': {'quote': 'paid_months=12개월'},
            'assumed_early_termination_rate_pct': {'quote': 'early_termination_rate_pct=2.3%'},
            'contribution_timing': {'quote': '매월 초'},
        })])
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['data']['calculations'][0]['data']['estimated_refund_krw'], 3644850)

    def test_termination_rejects_unverified_or_ambiguous_labels(self):
        from agent.node_agents.fund_agent.runtime.tool_manager import quote_value

        for quote, field, source in (
            ('매달 30만 원씩', 'monthly_contribution_krw', '매달 130만 원씩'),
            ('paid_months=12개월', 'term_months', 'paid_months=12개월'),
            ('매월 초', 'contribution_timing', '매월 초 또는 매월 말'),
        ):
            with self.subTest(quote=quote), self.assertRaises(Blocked):
                quote_value(quote, field, (source,))

    def test_korean_alias_supports_result_references(self):
        source = '월 50만 원, 24개월, 금리 3%'
        result = run_calculations(req(source_quotes=[source]), [
            call('calculate_savings_principal', {
                'monthly_contribution_krw': {'quote': '50만 원'},
                'term_months': {'quote': '24개월'},
            }, '납입원금'),
            call('calculate_deposit_maturity', {
                'principal_krw': {'ref': 'result.납입원금.principal_krw'},
                'term_months': {'quote': '24개월'},
                'annual_rate_pct': {'quote': '3%'},
                'interest_type': 'simple',
            }, '예금만기'),
        ])
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['data']['calculations'][1]['data']['principal_krw'], 12000000)

    def test_comparison_horizon_does_not_supply_a_new_contract_term(self):
        from agent.node_agents.fund_agent.testing.evaluator import ReplayModel

        source = '갈아탄 뒤 10개월 시점의 금액을 비교해 줘. 새 적금은 매월 초 18만 원에 연 3% 단리야.'
        planned = [call('calculate_savings_maturity', {
            'monthly_contribution_krw': {'quote': '18만 원'}, 'annual_rate_pct': {'quote': '3%'},
            'interest_type': 'simple', 'contribution_timing': 'beginning',
        })]
        result = run_fund_agent(req(objective=source, user_query=source), model=ReplayModel(planned))
        self.assertEqual(result['status'], 'needs_input')
        self.assertIn('term_months', result['needed_fields'])

    def test_missing_maturity_interest_executes_if_source_supplies_it(self):
        source = '월 50만 원, 24개월, 연 2.4%, 단리 가정, 매월 초, 세율 15.4%'
        result = run_calculations(req(source_quotes=[source]), [{
            'name': 'request_missing_inputs',
            'tool_name': 'calculate_savings_maturity',
            'arguments': {
                'monthly_contribution_krw': {'quote': '50만 원'},
                'annual_rate_pct': {'quote': '2.4%'},
                'term_months': {'quote': '24개월'},
                'contribution_timing': 'beginning',
                'tax_rate_pct': {'quote': '15.4%'},
            },
        }])
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(result['data']['calculations'][0]['data']['gross_interest_krw'], 300000)

        for other in ('월 50만 원, 24개월, 연 2.4%, 매월 초, 세율 15.4%',
                      '월 50만 원, 24개월, 연 2.4%, 단리 또는 복리, 매월 초, 세율 15.4%'):
            with self.subTest(source=other):
                request = req(source_quotes=[other])
                result = run_calculations(request, [{
                    'name': 'request_missing_inputs',
                    'tool_name': 'calculate_savings_maturity',
                    'arguments': {
                        'monthly_contribution_krw': {'quote': '50만 원'},
                        'annual_rate_pct': {'quote': '2.4%'},
                        'term_months': {'quote': '24개월'},
                        'contribution_timing': 'beginning',
                        'tax_rate_pct': {'quote': '15.4%'},
                    },
                }])
                self.assertEqual(result['status'], 'needs_input')
                self.assertIn('interest_type', result['needed_fields'])

    def test_named_deposit_uses_matching_disclosure_for_missing_interest_method(self):
        from datetime import date

        from agent.node_agents.fund_agent.testing.evaluator import ReplayModel

        name = '한국스탠다드차타드은행 e-그린세이브예금'
        question = f'{name}에 650만 원을 6개월 예치하면 기본금리 연 3.5%로 이자가 얼마인가요?'
        arguments = {
            'principal_krw': {'quote': '650만 원'},
            'annual_rate_pct': {'quote': '3.5%'},
            'term_months': {'quote': '6개월'},
        }
        for interest in ({}, {'interest_type': None}, {'interest_type': 'compound'}):
            with self.subTest(interest=interest):
                calls = [{**call('request_missing_inputs', {**arguments, **interest}),
                          'tool_name': 'calculate_deposit_maturity'}]
                result = run_fund_agent(req(objective=question, user_query=question), model=ReplayModel(calls),
                                        as_of=date(2026, 11, 27))
                self.assertEqual(result['status'], 'completed')
                maturity, = result['data']['calculations']
                self.assertEqual(maturity['data']['gross_interest_krw'], 113_750)
                method, = [item for item in maturity['provenance'] if item['field'] == 'interest_type']
                self.assertEqual(method['disclosure_month'], '202610')
                self.assertEqual(method['source_kind'], 'catalog_snapshot')

        for wording, as_of, term in (
            (question.replace('기본금리', '최고금리'), date(2026, 11, 27), '6개월'),
            (question.replace('6개월', '12개월'), date(2026, 11, 27), '12개월'),
            (question.replace(name, name + ' 특별형'), date(2026, 11, 27), '6개월'),
            (question + ' 이미 가입한 계약이에요.', date(2026, 11, 27), '6개월'),
            (question, date(2026, 11, 17), '6개월'),
        ):
            with self.subTest(wording=wording, as_of=as_of):
                other_args = {**arguments, 'term_months': {'quote': term}}
                other_calls = [{**call('request_missing_inputs', other_args),
                                'tool_name': 'calculate_deposit_maturity'}]
                blocked = run_fund_agent(req(objective=wording, user_query=wording),
                                         model=ReplayModel(other_calls), as_of=as_of)
                self.assertEqual(blocked['status'], 'needs_input')
                self.assertIn('interest_type', blocked['needed_fields'])

    def test_goal_and_termination_quotes_accept_field_labels(self):
        from agent.node_agents.fund_agent.runtime.tool_manager import quote_value

        source = '초기 목표 자산은 0원, 월 납입액은 0원, 중도해지이율 2.3%'
        for quote, field, expected in (
            ('초기 목표 자산은 0원', 'initial_goal_assets_krw', 0),
            ('월 납입액은 0원', 'monthly_contribution_krw', 0),
            ('중도해지이율 2.3%', 'assumed_early_termination_rate_pct', D('2.3')),
        ):
            with self.subTest(quote=quote):
                self.assertEqual(quote_value(quote, field, (source,)), expected)

    def test_goal_and_termination_labels_reject_other_fields_and_truncated_amounts(self):
        from agent.node_agents.fund_agent.runtime.tool_manager import quote_value

        cases = (
            ('초기 목표 자산은 0원', 'target_amount_krw', '초기 목표 자산은 0원'),
            ('월 납입액은 0원', 'initial_goal_assets_krw', '월 납입액은 0원'),
            ('초기 목표 자산은 30만 원', 'initial_goal_assets_krw', '초기 목표 자산은 1억 30만 원'),
            ('중도해지이율 2.3%', 'annual_rate_pct', '중도해지이율 2.3%'),
            ('중도해지이율 2.3%', 'assumed_early_termination_rate_pct', '중도해지이율 12.3%'),
        )
        for quote, field, source in cases:
            with self.subTest(quote=quote, field=field), self.assertRaises(Blocked):
                quote_value(quote, field, (source,))

    def test_model_combines_duplicate_gross_and_net_savings_calls(self):
        class Model:
            def bind_tools(self, tools, tool_choice):
                return self

            def invoke(self, messages, **kwargs):
                args = {
                    'monthly_contribution_krw': {'quote': '30만 원'},
                    'annual_rate_pct': {'quote': '4.2%'},
                    'term_months': {'quote': '24개월'},
                    'interest_type': 'simple',
                    'contribution_timing': 'beginning',
                }
                return SimpleNamespace(tool_calls=[
                    {'name': 'calculate_savings_maturity', 'args': {'alias': 'keep_gross', 'arguments': args}},
                    {'name': 'calculate_savings_maturity', 'args': {
                        'alias': 'keep_net', 'arguments': {**args, 'tax_rate_pct': {'quote': '15.4%'}}}},
                ], invalid_tool_calls=[])

        source = '월 30만 원, 24개월, 연 4.2%, 단리, 월초 납입, 세율 15.4%'
        result = run_fund_agent(req(objective=source, user_query=source), model=Model())
        self.assertEqual(result['status'], 'completed')
        calculations = result['data']['calculations']
        self.assertEqual(len(calculations), 1)
        self.assertEqual(calculations[0]['data']['gross_maturity_krw'], 7515000)
        self.assertEqual(calculations[0]['data']['net_maturity_krw'], 7466490)

    def test_model_keeps_distinct_savings_rates(self):
        class Model:
            def bind_tools(self, tools, tool_choice):
                return self

            def invoke(self, messages, **kwargs):
                args = {
                    'monthly_contribution_krw': {'quote': '30만 원'},
                    'term_months': {'quote': '24개월'},
                    'interest_type': 'simple',
                    'contribution_timing': 'beginning',
                }
                return SimpleNamespace(tool_calls=[
                    {'name': 'calculate_savings_maturity', 'args': {
                        'alias': 'keep_gross', 'arguments': {**args, 'annual_rate_pct': {'quote': '4.2%'}}}},
                    {'name': 'calculate_savings_maturity', 'args': {
                        'alias': 'keep_net', 'arguments': {**args, 'annual_rate_pct': {'quote': '5%'},
                                                           'tax_rate_pct': {'quote': '15.4%'}}}},
                ], invalid_tool_calls=[])

        source = '월 30만 원, 24개월, 단리, 월초 납입, 연 4.2% 또는 5%, 세율 15.4%'
        result = run_fund_agent(req(objective=source, user_query=source), model=Model())
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(len(result['data']['calculations']), 2)


    def test_model_does_not_supply_unstated_maturity_interest(self):
        from agent.node_agents.fund_agent.testing.evaluator import ReplayModel

        calls = [call('calculate_deposit_maturity', {
            'principal_krw': {'quote': '900만 원'}, 'term_months': {'quote': '6개월'},
            'annual_rate_pct': {'quote': '연 3%'},
            'interest_type': 'simple',
            'tax_rate_pct': {'quote': '세전'},
            'amount_basis': 'gross',
        })]
        question = '900만 원을 연 3%로 6개월 넣을 때 세전 만기금은?'
        for suffix, expected_status in (
            ('', 'needs_input'),
            (' 단리인지 몰라요.', 'needs_input'),
            (' 단리라고 가정해 주세요.', 'completed'),
        ):
            with self.subTest(suffix=suffix):
                source = question + suffix
                result = run_fund_agent(req(objective=source, user_query=source), model=ReplayModel(calls))
                self.assertEqual(result['status'], expected_status)
                if expected_status == 'needs_input':
                    self.assertIn('interest_type', result['needed_fields'])


    def test_monthly_quotes_include_timing_and_contract_period_labels(self):
        from agent.node_agents.fund_agent.runtime.tool_manager import quote_value

        source = ('12개월짜리에 매월 말 24만 원씩 납입할게요.',)
        self.assertEqual(quote_value('매월 말 24만 원씩', 'monthly_contribution_krw', source), 240000)
        self.assertEqual(quote_value('12개월짜리', 'term_months', source), 12)

    def test_termination_rate_quote_is_bound_to_its_label(self):
        from agent.node_agents.fund_agent.runtime.tool_manager import quote_value

        source = ('약정 금리는 연 4.2%입니다. 해지 이율은 연 1.7%라고 가정할게요.',)
        field = 'assumed_early_termination_rate_pct'
        self.assertEqual(quote_value('연 1.7%', field, source), D('1.7'))
        for quote in ('연 4.2%', '4.2%'):
            with self.subTest(quote=quote), self.assertRaises(Blocked):
                quote_value(quote, field, source)
        unknown = ('기존 약정은 연 5.1%이고 중도해지 금리는 몰라요.',)
        with self.assertRaises(Blocked):
            quote_value('5.1%', field, unknown)
        self.assertEqual(quote_value('1.2%', field, ('해약하면 연 1.2%라고 가정해 주세요.',)), D('1.2'))
        with self.assertRaises(Blocked):
            quote_value('1.2%', field, ('해약하면 연 1.2% 또는 1.8% 중 하나인데 아직 확인 중이에요.',))

    def test_model_preserves_paid_principal_when_refund_rate_is_unknown(self):
        from agent.node_agents.fund_agent.testing.evaluator import ReplayModel

        source = '매월 초에 18만 원씩 4개월 냈어요. 해지하면 받는 총액과 원금은요? 해지 이율은 아직 몰라요.'
        calls = [call('calculate_savings_principal', {
            'monthly_contribution_krw': {'quote': '18만 원'}, 'term_months': {'quote': '4개월'},
        })]
        result = run_fund_agent(req(objective=source, user_query=source), model=ReplayModel(calls))
        self.assertEqual(result['status'], 'needs_input')
        self.assertEqual(result['data']['calculations'][0]['data']['principal_krw'], 720000)
        self.assertEqual(result['needed_fields'], ['assumed_early_termination_rate_pct'])

    def test_model_recovers_only_a_proven_full_refund_redeposit(self):
        from agent.node_agents.fund_agent.testing.evaluator import ReplayModel

        contract = '월 20만 원씩 6개월, 매월 초 납입. 중도해지 금리 연 2%라고 가정해요.'
        calls = [call('estimate_savings_termination', {
            'monthly_contribution_krw': {'quote': '20만 원'}, 'paid_months': {'quote': '6개월'},
            'assumed_early_termination_rate_pct': {'quote': '연 2%'}, 'contribution_timing': 'beginning',
        }, alias='estimated_refund')]
        for follow_up, expected in (
            ('환급금 전부를 새 정기예금에 연 3.5% 단리로 6개월 넣을게요.', 1_228_123),
            ('환급금은 전액 6개월짜리 정기예금에 넣고 연 3.5% 단리로 계산해 주세요.', 1_228_123),
            ('환급금 일부를 새 정기예금에 연 3.5% 단리로 6개월 넣을게요.', None),
            ('환급금 전부를 새 정기예금에 연 3.5% 또는 4% 단리로 6개월 넣을게요.', None),
        ):
            with self.subTest(follow_up=follow_up):
                source = contract + ' ' + follow_up
                result = run_fund_agent(req(objective=source, user_query=source), model=ReplayModel(calls))
                redeposits = [row for row in result['data']['calculations']
                              if row['tool'] == 'calculate_deposit_maturity']
                if expected is None:
                    self.assertEqual(redeposits, [])
                else:
                    deposit, = redeposits
                    self.assertEqual(deposit['data']['gross_maturity_krw'], expected)

    def test_model_keeps_savings_calls_when_alias_is_referenced(self):
        class Model:
            def bind_tools(self, tools, tool_choice):
                return self

            def invoke(self, messages, **kwargs):
                args = {
                    'monthly_contribution_krw': {'quote': '30만 원'},
                    'annual_rate_pct': {'quote': '4.2%'},
                    'term_months': {'quote': '24개월'},
                    'interest_type': 'simple',
                    'contribution_timing': 'beginning',
                }
                return SimpleNamespace(tool_calls=[
                    {'name': 'calculate_savings_maturity', 'args': {
                        'alias': 'keep_gross', 'arguments': args}},
                    {'name': 'calculate_savings_maturity', 'args': {
                        'alias': 'keep_net', 'arguments': {**args, 'tax_rate_pct': {'quote': '15.4%'}}}},
                    {'name': 'calculate_deposit_maturity', 'args': {
                        'alias': 'deposit', 'arguments': {
                            'principal_krw': {'ref': 'result.keep_net.net_maturity_krw'},
                            'annual_rate_pct': {'quote': '4.2%'},
                            'term_months': {'quote': '24개월'},
                            'interest_type': 'simple',
                        }}},
                ], invalid_tool_calls=[])

        source = '월 30만 원, 24개월, 연 4.2%, 단리, 월초 납입, 세율 15.4%'
        result = run_fund_agent(req(objective=source, user_query=source), model=Model())
        self.assertEqual(result['status'], 'completed')
        calculations = result['data']['calculations']
        self.assertEqual(len(calculations), 3)
        evidence = result['data']['calculation_evidence'][calculations[2]['evidence_ref']]
        self.assertEqual(evidence['inputs']['principal_krw'], 7466490)

    def test_model_alias_does_not_change_a_savings_period(self):
        from agent.node_agents.fund_agent.testing.evaluator import ReplayModel

        source = ('월 25만 원, 22개월 중 11개월 납입, 약정 3.7%. 해지 후 재운용. '
                  'monthly_krw=250000원, contract_rate_pct=3.7%. '
                  '기존 적금 총 22개월, 남은 기간 11개월, paid_months=11개월. '
                  '납입은 매월 초, 세전 단리 가정.')
        args = {
            'monthly_contribution_krw': {'quote': '25만 원'}, 'annual_rate_pct': {'quote': '3.7%'},
            'term_months': {'quote': '11개월'}, 'interest_type': 'simple', 'contribution_timing': 'beginning',
        }
        for aliases in (('keep_paid_balance', 'keep_future_contributions'), ('paid', 'planned')):
            with self.subTest(aliases=aliases):
                model = ReplayModel([call('calculate_savings_maturity', args, alias=alias) for alias in aliases])
                result = run_fund_agent(req(objective=source, user_query=source), model=model)
                self.assertEqual([row['data']['principal_krw'] for row in result['data']['calculations']],
                                 [2_750_000, 2_750_000])

    def test_quote_suffix_rejected(self):
        x=run_calculations(req(user_query='월 50만 원 24개월'),[call('calculate_savings_principal',{'monthly_contribution_krw':{'quote':'0만 원'},'term_months':{'quote':'24개월'}})])
        self.assertEqual(x['status'],'needs_input')
    def test_monthly_amount_with_prefix_keeps_its_source_quote(self):
        for quote in ("월 30만 원", "매달 300,000원", "monthly_krw=300000원"):
            with self.subTest(quote=quote):
                request = req(source_quotes=[f"{quote} (24개월)"])
                result = run_calculations(request, [call("calculate_savings_principal", {
                    "monthly_contribution_krw": {"quote": quote},
                    "term_months": {"quote": "24개월"},
                })])
                self.assertEqual(result["status"], "completed")
                calculation = result["data"]["calculations"][0]
                self.assertEqual(calculation["data"]["principal_krw"], 7_200_000)
                evidence = result["data"]["calculation_evidence"][calculation["evidence_ref"]]
                self.assertIn({"field": "monthly_contribution_krw", "quote": quote}, evidence["provenance"])

    def test_truncated_amount_or_prefix_is_rejected(self):
        quotes = (
            ("월 1억 30만 원", "30만 원"),
            ("격월 30만 원", "월 30만 원"),
            ("other_monthly_krw=300000원", "monthly_krw=300000원"),
        )
        for source, quote in quotes:
            with self.subTest(source=source, quote=quote):
                request = req(source_quotes=[f"{source} (24개월)"])
                result = run_calculations(request, [call("calculate_savings_principal", {
                    "monthly_contribution_krw": {"quote": quote},
                    "term_months": {"quote": "24개월"},
                })])
                self.assertEqual(result["status"], "needs_input")
                self.assertIn("monthly_contribution_krw", result["needed_fields"])

    def test_monthly_amount_label_does_not_supply_a_deposit_principal(self):
        result = run_calculations(
            req(source_quotes=["monthly_krw=300000원, 12개월, 3%"]),
            [call("calculate_deposit_maturity", {
                "principal_krw": {"quote": "monthly_krw=300000원"},
                "term_months": {"quote": "12개월"},
                "annual_rate_pct": {"quote": "3%"},
                "interest_type": "simple",
            })],
        )
        self.assertEqual(result["status"], "needs_input")
        self.assertIn("principal_krw", result["needed_fields"])

    def test_complete_compound_amount_is_accepted(self):
        result = run_calculations(
            req(source_quotes=["예금 원금 1억 30만 원, 12개월, 3%"]),
            [call("calculate_deposit_maturity", {
                "principal_krw": {"quote": "1억 30만 원"},
                "term_months": {"quote": "12개월"},
                "annual_rate_pct": {"quote": "3%"},
                "interest_type": "simple",
            })],
        )
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["data"]["calculations"][0]["data"]["principal_krw"], 100_300_000)

    def test_disclosure_month_mismatch(self):
        c=deposit_candidate();c['rate_options'][0]['disclosure_month']='202509'
        with self.assertRaises(Blocked):candidate_terms(candidate_index(req(upstream_results=candidate_result([c])))['product/r_product/c1'],kind='deposit',principal_krw=5000000)
    def test_ended_candidate(self):
        c=deposit_candidate();c['record_status']='ended'
        with self.assertRaises(Blocked):candidate_terms(candidate_index(req(upstream_results=candidate_result([c])))['product/r_product/c1'],kind='deposit',principal_krw=5000000)
    def test_candidate_effect_propagation(self):
        c=deposit_candidate();c['rate_options'][0]['included_effect_ids']=['effect1']
        r=req(upstream_results=candidate_result([c]));p=projection(deposits=[dict(position_id='d1',start_month=1,terms={'candidate_terms':{'candidate_ref':'product/r_product/c1','kind':'deposit','principal_krw':1000000}})],benefits=[benefit()],include_assumed_benefits=True)
        x=run_calculations(r,[call('project_future_assets',p)],trusted=True)
        self.assertEqual(x['status'],'needs_input')
    def test_combined_deposit_loan_benefit(self):
        p=projection(horizon_months=12,total_assets_krw=10000000,available_assets_krw=10000000,monthly_net_income_krw=2000000,monthly_living_expenses_krw=1500000,loans=[dict(position_id='l1',start_month=1,terms=loan(principal_krw=5000000,term_months=12,repayment_method='bullet',annual_rate_pct=6))],deposits=[dict(position_id='d1',start_month=1,terms=dep(principal_krw=5000000,term_months=12,tax_rate_pct=0))],benefits=[benefit()],include_assumed_benefits=True)
        x=project_future_assets(p)
        b=D(5000000)
        for _ in range(12): b+=b*D('.05')/12
        expected=10000000+6000000+2000000+rounded(b-5000000)-300000
        self.assertEqual(x['projected_total_assets_krw'],expected)
        self.assertEqual(x['projected_total_debt_krw'],0)
        self.assertEqual(x['projected_net_worth_krw'],expected)
    def test_scenario_identity(self):
        results=[]
        for sid,amount in [('repay',1000000),('deposit',6000000),('half',3500000)]:
            x=run_calculations(req(scenario_id=sid,profile_view={'financial_profile':{'total_assets_krw':10000000,'total_debt_krw':amount}}),[call('calculate_net_worth')]);self.assertEqual(x['scenario_id'],sid);results.append(x['data']['calculations'][0]['data']['net_worth_krw'])
        self.assertEqual(results,[9000000,4000000,6500000])


if __name__=='__main__':unittest.main()
