"""Optional: re-export authoritative native primary selection metadata from a repo checkout.
Run in the project's backend Python environment. Does not modify repository files.
"""
from pathlib import Path
import argparse, json, subprocess, sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from engine.primary_data import compact,fnv,write_json

def main():
    p=argparse.ArgumentParser();p.add_argument('--repo',type=Path,required=True);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
    repo=a.repo.resolve();sys.path.insert(0,str(repo/'backend'))
    from agent.supervisor.planning.semantic.catalog import from_native
    from agent.supervisor.planning.semantic.template_input_catalog import selection_view
    from agent.supervisor.engine.decision.structured_decision import SELECTION_INSTRUCTIONS, VERSION, ROUTES, routing_schema
    from agent.supervisor.planning.scenarios.registry import is_strategy
    cat=from_native(); rows=[selection_view(t) for tid,t in cat.items() if tid!='custom' and '@' not in tid]
    ids=[r['id'] for r in rows]; strategies=[i for i in ids if is_strategy(i)]
    commit=subprocess.check_output(['git','-C',str(repo),'rev-parse','HEAD'],text=True).strip()
    dirty=bool(subprocess.check_output(['git','-C',str(repo),'status','--porcelain','--','backend/agent/supervisor'],text=True).strip())
    if dirty: raise RuntimeError('Commit supervisor changes before exporting a versioned catalogue.')
    a.out.mkdir(parents=True,exist_ok=True)
    write_json(a.out/'catalog.json',{'source_commit':commit,'source_version':VERSION,'templates':rows,'routes':list(ROUTES),'strategy_ids':strategies,'catalog_fnv':fnv(compact(rows)),'prompt_fnv':fnv(SELECTION_INSTRUCTIONS)})
    (a.out/'selection_instructions.txt').write_text(SELECTION_INSTRUCTIONS+'\n',encoding='utf-8')
    write_json(a.out/'routing_schema.json',routing_schema(cat))
    print('Exported',len(rows),'IDs; compare catalogue and review all labels before replacing current data.')
if __name__=='__main__':main()
