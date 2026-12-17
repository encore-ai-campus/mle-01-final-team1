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
