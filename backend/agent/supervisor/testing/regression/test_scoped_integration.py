"""Real backend integration tests: run only after installing the full v5 bundle."""
from copy import deepcopy
import unittest

from agent.supervisor.testing.regression.test_scoped_jobs import CASES, build
from agent.supervisor.engine.execution.scoped_runtime import project_input, verify_fund_output
from agent.node_agents.fund_agent.runtime.agent import run_fund_agent
from agent.nodes.review_common import replay_fund, fund_issues


class ForbiddenModel:
    def bind_tools(self, *args, **kwargs):
        raise AssertionError('Scoped Fund work must not call a model')


class ScopedBackendIntegration(unittest.TestCase):
    def test_real_fund_execution_replay_and_acceptance(self):
        for tid in CASES:
            with self.subTest(template_id=tid):
                state, tasks = build(tid)
                for index, task in enumerate(tasks):
                    task['run_id'] = 'run_scoped_' + str(index)
                    task['status'] = 'running'
                    payload = project_input(state, task, {**task, 'plan_revision':1})
                    result = run_fund_agent(payload, model=ForbiddenModel())
                    self.assertEqual(result['status'],'completed',result.get('warnings'))
                    self.assertEqual(verify_fund_output(state,task,result),[])
                    self.assertEqual(replay_fund(result),[])
                    self.assertEqual(fund_issues(state,task,result),[])
                    bad=deepcopy(result)
                    evidence=next(iter(bad['data']['calculation_evidence'].values()))
                    # Test that the server-owned job rejects mismatched source values.
                    for k,v in evidence['inputs'].items():
                        if type(v) is int:
                            evidence['inputs'][k]=v+1
                            break
                    self.assertTrue(verify_fund_output(state,task,bad))

    def test_authority_expanded_modes_real_fund(self):
        funding = {k:v for k,v in CASES['goal_funding_comparison'][1].items()
                   if k in ('target_amount_krw','initial_goal_assets_krw','monthly_free_budget_krw','horizon_months')}
        funding['target_amount_krw'] = 1000000
        housing = {k:v for k,v in CASES['housing_cost_comparison'][1].items() if k != 'loan_annual_rate_pct'}
        housing['jeonse_deposit_krw'] = 10000000
        debt = {**CASES['goal_debt_allocation'][1], 'balanced_savings_share_pct': 70}
        assets = {**CASES['asset_projection'][1], 'additional_monthly_expense_krw': 100000}
        for tid, question, values in (
                ('goal_funding_comparison','지출 목표 자기자금과 부족분 대출 비교',funding),
                ('housing_cost_comparison','월세 전세 비교',housing),
                ('goal_debt_allocation','저축 우선 상환 우선 및 중간안 저축 70% 추가상환 30% 비교',debt),
                ('asset_projection','별도 추가 월 지출 포함 자산 전망',assets)):
            with self.subTest(template=tid):
                state,tasks=build(tid,question,values)
                for index,task in enumerate(tasks):
                    task['run_id']='run_expanded_'+str(index)
                    task['status']='running'
                    payload=project_input(state,task,{**task,'plan_revision':1})
                    result=run_fund_agent(payload,model=ForbiddenModel())
                    self.assertEqual(result['status'],'completed',result.get('warnings'))
                    self.assertEqual(verify_fund_output(state,task,result),[])
                    self.assertEqual(replay_fund(result),[])
                    self.assertEqual(fund_issues(state,task,result),[])
