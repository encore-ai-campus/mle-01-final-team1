"""최상위 LangGraph를 한 번 컴파일하고 기존 Langfuse 추적 및 전문 검색 Agent를 연결한다."""
from functools import lru_cache

from agent.workflow import build_workflow
from agent.node_agents.search.bindings import build_search_bindings
from services.observability import get_langfuse_handler


@lru_cache(maxsize=1)
def get_workflow():
    """기존 개발용 그래프에 실제 검색 Agent 두 개를 등록한다. DB/LLM 연결은 작업 실행 시 시작한다."""
    graph = build_workflow(agents=build_search_bindings())
    config = {"run_name": "main_workflow", "recursion_limit": 128}
    handler = get_langfuse_handler()
    if handler is not None:
        config["callbacks"] = [handler]
    return graph.with_config(config)
