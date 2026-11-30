"""패키지 -m 실행 및 VSCode 직접 실행용 호환 진입점."""
if __package__ in (None, ""):
    from pathlib import Path
    import sys
    here = Path(__file__).resolve().parent
    sys.path[:] = [p for p in sys.path if Path(p).resolve() != here]
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from agent.node_agents.financial_product_agent.financial_product_agent_main import main

if __name__ == "__main__":
    raise SystemExit(main())
