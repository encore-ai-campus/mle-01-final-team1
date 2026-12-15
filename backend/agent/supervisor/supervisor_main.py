"""Original public Supervisor import and CLI entry point."""
from __future__ import annotations
import sys
from pathlib import Path
if not __package__:
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    __package__='agent.supervisor'

# Public import for the original MainGraph and existing callers.
if __name__ != '__main__':
    from agent.supervisor.engine.controller import TemplateSupervisor as Supervisor  # noqa: F401 - public import path


def main(argv=None):
    args=list(sys.argv[1:] if argv is None else argv)
    # Preserve the previous real planning entry point by default. The local
    # no-API simulator is explicit; --list remains a cheap registry query.
    if any(flag in args for flag in ('--preview','--list','--describe','--catalog')):
        if '--preview' in args:args.remove('--preview')
        from agent.supervisor.testing.console.preview import main as preview
        return preview(args)
    if '--live-plan' in args:args.remove('--live-plan')
    from agent.supervisor.engine.runtime import main as live
    return live(args)

if __name__=='__main__':raise SystemExit(main())
