"""Request-local search audit; a string token crosses LangGraph worker configs."""
from __future__ import annotations
import os
from copy import deepcopy
from threading import Lock
from uuid import uuid4

CONFIG_KEY = 'dev_evaluation_trace_id'
_lock = Lock()
_runs: dict[str, dict] = {}


def enabled():
    return os.getenv('APP_ENV', '').strip().lower() == 'development'


def start():
    token = uuid4().hex
    with _lock:
        _runs[token] = {}
    return token


def capture(config, identity, domain, stage, hits):
    """Called only at actual validated retrieval and selector invocation boundaries."""
    try:
        token = (config or {}).get('configurable', {}).get(CONFIG_KEY)
        if not token or stage not in ('retrieved', 'reviewed') or domain not in ('product','policy'):
            return
        rows = []
        for index, hit in enumerate(hits, 1):
            if not isinstance(hit, dict) or hit.get('domain') != domain or not hit.get('source_id'):
                continue
            # Only public catalog fields; do not copy profile, prompt, eligibility or full hit.
            fields = ('domain','source_id','name','category','key_attributes','evidence_refs',
                      'as_of','selected_rate_option_id','disclosure_id')
            rows.append({'rank':index, **{k:deepcopy(hit[k]) for k in fields if k in hit}})
        key = (identity.get('task_id'), identity.get('run_id'))
        with _lock:
            run = _runs.get(token)
            if run is not None:
                event = run.setdefault(key, {'identity':dict(identity),'domain':domain})
                event[stage] = rows
    except Exception:
        # The audit must never change the production agent's output.
        return


def finish(token):
    with _lock:
        return _runs.pop(token, {})
