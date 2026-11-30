"""상위 LangGraph 및 독립 검수 실행점. 신뢰할 수 있는 로컬 State만 입력."""
from __future__ import annotations
if __package__ in (None,''):
    import sys
    from pathlib import Path
    here=Path(__file__).resolve().parent
    sys.path[:]=[p for p in sys.path if Path(p or '.').resolve()!=here]
    sys.path.insert(0,str(here.parents[2])); __package__='agent.node_agents.reflection_agent'
from .agent import run_reflection
from agent.nodes.evidence import run_evidence


class ReflectionAgent:
    def __init__(self,model=None,*,semantic=True): self.model=model; self.semantic=semantic
    def invoke(self,state,config=None): return run_reflection(state,model=self.model,config=config,semantic=self.semantic)


def build_reflection_agent(model=None,*,semantic=True): return ReflectionAgent(model,semantic=semantic)


def main(argv=None):
    import argparse,json
    from pathlib import Path
    p=argparse.ArgumentParser(description='Evidence + Reflection 독립 검수 (실제 API, 재계산은 검증 전용)')
    p.add_argument('--state-file',required=True,type=Path); p.add_argument('--rules-only',action='store_true')
    a=p.parse_args(argv); state=json.loads(a.state_file.read_text(encoding='utf-8-sig'))
    if not isinstance(state,dict): p.error('State JSON object required')
    state['review_results'], evidence=run_evidence(state)
    reviews,reflection=run_reflection(state,semantic=not a.rules_only)
    print(json.dumps({'evidence':evidence,'reflection':reflection,'review_results':reviews},ensure_ascii=False,indent=2))
    return 1 if any(reflection[k] for k in ('revise','needs_check')) or not reviews else 0

if __name__=='__main__': raise SystemExit(main())
