"""Compiled graph is shared; authenticated ports and budget are invocation-local.
Never cache a Supervisor, DB service, or profile for a particular user globally.
"""
from functools import lru_cache
from agent.graph.workflow import build_workflow, AgentBinding
from agent.graph.observability import invoke_observed, observe_profile_port
from agent.dev_evaluation.local_trace import run_graph, trace_for_config, trace_ports, trace_callable, supervisor_sink
from agent.node_agents.fund_agent.guided import wrap_guided
from agent.node_agents.fund_agent.fund_agent_main import build_finance_bindings
from agent.node_agents.search.adaptive_selector import public_selector
from agent.node_agents.search.planner import LivePlanner
from agent.node_agents.search.retrieval import live_search
from agent.node_agents.search.selector import live_review
from agent.graph.execution_policy import ExecutionBudget, get_budget, env_int
from agent.supervisor.supervisor_main import Supervisor
from agent.supervisor.node_planning.info_catalog import live_info_classifier
from agent.supervisor.tools.integration import bind_mvp_ports
from services.observability import get_langfuse_handler


def _supervisor(config):
    ports = (config or {}).get("configurable", {}).get("supervisor_ports")
    budget = get_budget(config)
    # get_workflow().invoke remains a supported development entry point; production
    # calls invoke_consultation below to attach request-local controls.
    bound_ports = ports if ports is not None else bind_mvp_ports()
    bound_ports = observe_profile_port(bound_ports)
    # One template-first Supervisor class; the budget is request-local (None in dev invokes).
    # Simple information requests are classified semantically when a model is configured.
    local_trace = trace_for_config(config)
    bound_ports = trace_ports(bound_ports, local_trace)
    trace_options = {'trace_sink': supervisor_sink(local_trace)} if local_trace is not None else {}
    return Supervisor(ports=bound_ports, budget=budget, info_classifier=live_info_classifier(), **trace_options)


@lru_cache(maxsize=1)
def get_workflow():
    # Search agents plan their own searches (same planner as the standalone console).
    agents = build_finance_bindings(
        product_searcher=trace_callable('search.retrieve', live_search),
        policy_searcher=trace_callable('search.retrieve', live_search),
        product_selector=trace_callable('search.select', public_selector),
        policy_selector=trace_callable('search.select', live_review),
        product_planner=trace_callable('search.plan', LivePlanner()),
        policy_planner=trace_callable('search.plan', LivePlanner()),
    )
    fund = agents["fund"]
    agents["fund"] = AgentBinding(prepare=fund.prepare, invoke=wrap_guided(fund.invoke))
    graph = build_workflow(configured_supervisor_factory=_supervisor, agents=agents, complete=True)
    config = {"run_name": "main_workflow", "recursion_limit": 128,
              "max_concurrency": env_int("CONSULTATION_MAX_CONCURRENCY", 4, 1, 12)}
    handler = get_langfuse_handler()
    if handler is not None:
        config["callbacks"] = [handler]
    return graph.with_config(config)


def invoke_consultation(state, *, ports=None, budget=None, evaluation_sink=None, observation=None):
    """One request, one budget; no user-specific closure in the cached graph."""
    budget = budget or ExecutionBudget.from_env()
    # Development-only evaluation; production graph behavior is unchanged.
    from agent.dev_evaluation.runtime import invoke_with_evaluation
    graph = get_workflow()
    trace_enabled = get_langfuse_handler() is not None

    def invoke(state, config):
        def execute(state, config):
            return invoke_observed(graph, state, config=config, observation=observation,
                                   trace_enabled=trace_enabled)
        return run_graph(execute, state, config, source='invoke_consultation')

    return invoke_with_evaluation(invoke, state, {"configurable": {"supervisor_ports": ports,
                                                                  "execution_budget": budget}},evaluation_sink=evaluation_sink)
