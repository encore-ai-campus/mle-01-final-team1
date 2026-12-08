"""금융상품 에이전트 본체: LangGraph 연결 및 개발용 단독 실행 진입점.

운영에서는 build_financial_product_binding()을 호출해 AgentBinding을 등록한다.
파일 직접 실행 또는 패키지 -m 실행 시에는 별도 개발용 콘솔만 시작한다.
"""
from __future__ import annotations

# VSCode에서 이 파일을 직접 실행해도 로컬 agent.py가 상위 agent를 가리지 않는다.
if __package__ in (None, ""):
    from pathlib import Path
    import sys
    here = Path(__file__).resolve().parent
    sys.path[:] = [p for p in sys.path if Path(p).resolve() != here]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from agent.node_agents.search.engine import SearchAgent
from agent.node_agents.search.selector import live_review
from agent.node_agents.search.retrieval import live_search


def build_financial_product_agent(searcher=None, *, selector=None, planner=None):
    """실제 검색 및 검토 엔진 생성. 기본 실제 Neo4j/OpenAI 연결, 필요 시 검색기·선택기·계획기를 주입한다.

    위임형 요청의 검색 계획은 에이전트 자신이 세운다. 실제 연결(선택기 미주입)에서는
    계획 모델을 기본 사용하고, 주입 실행(테스트)에서는 계획기를 명시한 경우만 사용한다.
    """
    from agent.node_agents.search.planner import LivePlanner
    if planner is None and selector is None:
        planner = LivePlanner()
    return SearchAgent("product", searcher if searcher is not None else live_search,
                       selector if selector is not None else live_review, planner=planner or None)


# 기존 호출부 이름 유지. 구현은 위 본체 함수 하나만 사용한다.
build_product_agent = build_financial_product_agent


def build_financial_product_binding(searcher=None, *, selector=None, planner=None):
    """상위 LangGraph Dispatcher/Collector와 연결되는 공개 진입점."""
    from agent.graph.workflow import AgentBinding
    from agent.node_agents.search.bindings import _prepare_product
    agent = build_financial_product_agent(searcher, selector=selector, planner=planner)
    return AgentBinding(prepare=_prepare_product, invoke=agent.invoke)


def main(argv=None):
    """개발용 터미널 질문 모드. 운영 그래프나 DB 쓰기는 시작하지 않는다."""
    from agent.node_agents.search.console import main as console_main
    return console_main("product", argv)


if __name__ == "__main__":
    raise SystemExit(main())
