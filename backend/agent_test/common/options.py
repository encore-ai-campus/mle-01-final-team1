from dataclasses import dataclass
from pathlib import Path

@dataclass(frozen=True)
class Options:
    mode: str = 'fixture'
    judge: bool = False
    judge_model: str | None = None
    base_url: str = 'http://127.0.0.1:8000'
    timeout: int = 180
    data_version: str | None = None
    catalog_fingerprint: str | None = None
    max_reason_calls: int = 6
    # E2E requires explicit acknowledgement of a synthetic test environment.
    allow_e2e: bool = False
    out: Path | None = None
    trace_level: str = 'detail'
    graph_budget_mode: str | None = None
    # Graph E2E only: run every selected case this many times.
    repeat: int = 1
    # Graph E2E only: a folder under e2e/variant_sets instead of golden_set.
    golden_set: str | None = None

class NeedsLive(Exception): pass
class NotSupported(Exception): pass
