"""공개 연결점 및 독립 실행 CLI. 최상위 workflow 자동 수정/등록 없음."""
from __future__ import annotations
if __package__ in (None,''):
    import sys
    from pathlib import Path
    here=Path(__file__).resolve().parent
    sys.path[:]=[p for p in sys.path if Path(p or '.').resolve()!=here]
    sys.path.insert(0,str(here.parents[2]))
    __package__='agent.node_agents.final_advice_agent'

from .agent import run_final_advice, prepare_advice
from .llm.openai_api import OpenAIAdviceModel


class FinalAdviceAgent:
    def __init__(self, model=None):
        self.model=model

    def invoke(self, state, config=None, *, general=False):
        return run_final_advice(state,model=self.model,config=config,general=general)


def build_final_advice_agent(model=None):
    return FinalAdviceAgent(model)


def build_final_advice_node(model=None, *, general=False):
    """향후 상위 그래프용 State patch 어댑터. Output Guard 연결은 별도 작업이다.

    일반 설명 여부는 서버가 결정한다. 검수/실행 실패를 완료로 표기하지 않는다.
    운영 그래프에서는 result.diagnostics를 workflow_report 등에 별도 기록하도록 연결한다.
    """
    agent=build_final_advice_agent(model)
    def node(state,config=None):
        result=agent.invoke(state,config=config,general=general)
        phase='composing' if result['final_advice'] is not None else 'waiting_for_user' if result['status']=='needs_input' else 'failed'
        return {'final_advice':result['final_advice'],'phase':phase}
    return node


def main(argv=None):
    from .testing.console import main as console_main
    return console_main(argv)


if __name__=='__main__':
    raise SystemExit(main())
