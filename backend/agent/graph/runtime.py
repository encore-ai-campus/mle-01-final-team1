"""Compiled graph is shared; authenticated ports and budget are invocation-local.
Never cache a Supervisor, DB service, or profile for a particular user globally.
"""
from functools import lru_cache
from agent.graph.workflow import build_workflow, AgentBinding
from agent.graph.observability import invoke_observed, observe_profile_port
from agent.node_agents.fund_agent.guided import wrap_guided
from agent.node_agents.fund_agent.fund_agent_main import build_finance_bindings
from agent.node_agents.search.adaptive_selector import public_selector
from agent.node_agents.search.planner import LivePlanner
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
    return Supervisor(ports=bound_ports, budget=budget, info_classifier=live_info_classifier())


@lru_cache(maxsize=1)
def get_workflow():
    # Search agents plan their own searches (same planner as the standalone console).
    agents = build_finance_bindings(product_selector=public_selector, product_planner=LivePlanner(),
                                    policy_planner=LivePlanner())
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
        return invoke_observed(graph, state, config=config, observation=observation,
                               trace_enabled=trace_enabled)

    return invoke_with_evaluation(invoke, state, {"configurable": {"supervisor_ports": ports,
                                                                  "execution_budget": budget}},evaluation_sink=evaluation_sink)
