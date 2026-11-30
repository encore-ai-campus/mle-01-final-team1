"""Fund 본체: 운영 AgentBinding 및 개발용 단독 실행 진입점. DB 읽기/쓰기 없음."""
from __future__ import annotations

if __package__ in (None, ''):
    import sys
    from pathlib import Path
    here = Path(__file__).resolve().parent
    sys.path[:] = [p for p in sys.path if Path(p or '.').resolve() != here]
    sys.path.insert(0, str(here.parents[2]))
    __package__ = 'agent.node_agents.fund_agent'

from .runtime.agent import run_fund_agent, run_calculations
from .llm.openai_api import OpenAIFundModel


class FundAgent:
    """검색 Agent와 동일한 invoke(payload, config) 공개 계약. 매 요청 독립 계산."""
    def __init__(self, model=None):
        self.model = model

    def invoke(self, payload, config=None):
        # 기본 모델을 호출마다 만들어 병렬 분기의 통계/last_calls 공유를 피한다.
        model = self.model
        if model is None:
            try:
                model = OpenAIFundModel.from_env()
            except (ValueError, ImportError):
                # 기존 실행기의 failed envelope 반환. 실제 API를 mock으로 대체하지 않는다.
                return run_fund_agent(payload, model=None, config=config)
        return run_fund_agent(payload, model=model, config=config)


def build_fund_agent(model=None):
    return FundAgent(model)


def prepare_fund(state, task):
    """기존 Dispatcher의 분기별 투영을 사용. 실제 DB 조회는 Supervisor 담당."""
    from agent.workflow import profile_view_for_task
    # 최신 Fund 작업은 계약 변경/현금흐름 계산도 수행하므로 이미 확보된 상세 내역을 포함한다.
    # 이 목록이 전체 내역이라고 가정하지 않는다. holdings_complete를 발급하지 않는다.
    view = profile_view_for_task(state, task, 'fund', include_holdings=True, include_liabilities=True)
    financial = state.get('financial_profile') or {}
    # policy_benefits는 최신 search facts의 enrollment_id 확인에만 사용한다.
    if 'policy_benefits' in financial:
        from copy import deepcopy
        view['financial_profile']['policy_benefits'] = deepcopy(financial['policy_benefits'])
    return {'profile_view':view}


def build_fund_binding(model=None, *, prepare=None):
    """build_financial_product_binding/build_policy_binding과 동일한 연결점."""
    from agent.workflow import AgentBinding
    return AgentBinding(prepare=prepare or prepare_fund, invoke=build_fund_agent(model).invoke)


def build_finance_bindings(*, model=None, **search_options):
    """선택적 조립 헬퍼. 상위 그래프의 명시적 등록만 사용하며 검색 재호출하지 않음."""
    from agent.node_agents.search.bindings import build_search_bindings
    return {**build_search_bindings(**search_options), 'fund':build_fund_binding(model)}


def main(argv=None):
    from .testing.console import main as console_main
    return console_main(argv)


if __name__ == '__main__':
    raise SystemExit(main())
