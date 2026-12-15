"""Local QA harness only: production package is real; unavailable parent APIs are test doubles."""
from pathlib import Path
from types import ModuleType
from urllib.parse import quote
import sys, operator, unittest
import argparse

def main():
    p = argparse.ArgumentParser(description="Isolated QA only; parent modules are test doubles")
    p.add_argument("--supervisor-path", type=Path, required=True)
    supervisor = p.parse_args().supervisor_path.resolve()
    if not (supervisor / "scenario_planning" / "advice_flow.py").is_file():
        p.error("Pass the extracted Supervisor v0.6 supervisor directory")
    root = Path(__file__).resolve().parents[2]

    def namespace(name, path=None):
        m=ModuleType(name); m.__path__=[] if path is None else [str(path)]; sys.modules[name]=m; return m

    def mock(name, **attrs):
        m=ModuleType(name); m.__dict__.update(attrs); sys.modules[name]=m; return m

    namespace('agent'); namespace('agent.node_agents',root); namespace('agent.node_agents.search')
    namespace('agent.candidates'); namespace('agent.consultation'); namespace('agent.graph'); namespace('agent.nodes'); namespace('agent.contracts')
    namespace('agent.supervisor',supervisor); namespace('agent.supervisor.scenario_planning',supervisor/'scenario_planning'); namespace('agent.supervisor.node_planning',supervisor/'node_planning')

    def rate_match(ref,rid,field):
        return isinstance(ref,str) and (ref==f'neo4j:RateOption:{quote(rid,safe="")}#{field}' or ref in [f'{x}|{rid}|{field}|processed' for x in ('savings','deposit','loan')])
    mock('agent.node_agents.search.contracts',rate_option_evidence_matches=rate_match)
    mock('agent.node_agents.search.catalog_conditions',catalog_records=lambda c:None,public_condition_summary=lambda c:'공시 조건 확인 필요',rate_caveat=lambda c:None)
    mock('agent.node_agents.search.retrieval_stability',policy_amount_order_requested=lambda q:False)
    mock('agent.candidates.partial_fund',mark_partial_omissions=lambda r:None,catalog_only_gap=lambda o:False)
    mock('agent.consultation.clarification',combined_query=lambda c,q:q)
    mock('agent.graph.execution_policy',model_open=lambda req,timeout,role,opener:opener(req,timeout=timeout),apply_reasoning=lambda p,r:None,env_int=lambda k,d,*args:d)
    mock('agent.contracts.search_spec',FACT_FIELDS={'product':set(),'policy':set()},compare=lambda a,op,b: {'eq':operator.eq,'gt':operator.gt,'gte':operator.ge,'lt':operator.lt,'lte':operator.le}.get(op,operator.eq)(a,b))
    mock('agent.nodes.presentation',build_coverage=lambda s,r:{'status':'partial' if r.blocked or r.omissions or any(o.get('outcome')!='found' for o in r.outcomes) else 'complete'},assessments=lambda r:{})
    # The actual parent guard is absent. This double checks the same core rebuild
    # equality, not the real parent module's extra validation or graph wiring.
    def validate_advice(s,draft):
        from agent.node_agents.final_advice_agent.agent import prepare_advice
        from agent.node_agents.final_advice_agent.tools.response_builder import build_advice
        r,c,_=prepare_advice(s); actual=build_advice(r,draft,c); expected=s['final_advice']
        if {k:v for k,v in actual.items() if k!='advice_id'}!={k:v for k,v in expected.items() if k!='advice_id'}:
            return None,['REBUILD_MISMATCH']
        return actual,[]
    mock('agent.nodes.output_guard',validate_advice=validate_advice)
    # These modules are intentionally not included in the replacement package.
    from agent.node_agents.final_advice_agent.testing.test_agent import FinalAdviceTests
    from agent.node_agents.final_advice_agent.testing.test_hierarchy import HierarchyTests
    suite=unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(c) for c in (FinalAdviceTests,HierarchyTests))
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    return int(not result.wasSuccessful())


if __name__ == "__main__":
    sys.exit(main())
