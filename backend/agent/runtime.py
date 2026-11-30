"""최상위 실제 금융상담 LangGraph를 한 번 컴파일하고 Langfuse를 연결한다."""
from functools import lru_cache
from agent.workflow import build_workflow
from agent.node_agents.fund_agent.fund_agent_main import build_finance_bindings
from services.observability import get_langfuse_handler


@lru_cache(maxsize=1)
def get_workflow():
    """Product/Policy/Fund 전체 등록. 실제 Supervisor 및 검수·답변 사용.
    인증된 DB 포트가 필요하면 서비스에서 별도 supervisor_factory를 주입한다.
    """
    graph=build_workflow(agents=build_finance_bindings(),complete=True)
    config={"run_name":"main_workflow","recursion_limit":128}
    handler=get_langfuse_handler()
    if handler is not None: config["callbacks"]=[handler]
    return graph.with_config(config)
