"""Node-by-node view of a turn: what each graph node changed in the state and why.

Input is execution_diagnostics(state)['stages'] (already token-validated). Each
stage row says which state fields the node wrote, the phase/plan transitions,
task status transitions, the agent results it collected (with status, codes,
missing fields and their source), review outcomes and the questions it raised.
`cause` is a short reading aid built only from those tokens.
"""
from __future__ import annotations

HEADERS = ['seq', 'stage', 'status', 'reason_code', 'cause', 'phase', 'plan_revision',
           'tasks', 'results', 'reviews', 'pending_input', 'writes']


def _group(transitions):
    """{"a": "pending→running", "b": "pending→running"} -> "pending→running: a, b"."""
    groups = {}
    for tid, change in (transitions or {}).items():
        groups.setdefault(change, []).append(tid)
    return '; '.join(f"{change}: {', '.join(ids)}" for change, ids in groups.items())


def _result_line(tid, row):
    bits = [row.get('status', '?')]
    if row.get('needed_fields'):
        bits.append('fields=' + ','.join(row['needed_fields']))
    if row.get('missing_sources'):
        bits.append('source=' + ','.join(row['missing_sources']))
    if row.get('codes'):
        bits.append(','.join(row['codes']))
    return f"{tid}: {' / '.join(bits)}"


def cause(stage):
    """Why this stage matters, from its own tokens only (no inference)."""
    delta = stage.get('delta') or {}
    parts = []
    if stage.get('status') not in (None, 'completed'):
        parts.append(f"{stage['stage']} {stage['status']}" + (f" ({stage['reason_code']})" if stage.get('reason_code') else ''))
    elif stage.get('reason_code'):
        parts.append(f"reason={stage['reason_code']}")
    for tid, row in (delta.get('results') or {}).items():
        if row.get('status') != 'completed' or row.get('codes'):
            parts.append(_result_line(tid, row))
    for tid, row in (delta.get('reviews') or {}).items():
        bad = {k: v for k, v in row.items() if not str(v).startswith('passed')}
        if bad:
            parts.append(f"{tid} review: " + ', '.join(f'{k}={v}' for k, v in bad.items()))
    pending = delta.get('pending_input') or {}
    if pending.get('count'):
        parts.append(f"질문 {pending['count']}건: " + ','.join(pending.get('fields') or []))
    return '\n'.join(parts)


def node_rows(diagnostics):
    rows = []
    for seq, stage in enumerate((diagnostics or {}).get('stages') or [], 1):
        delta = stage.get('delta') or {}
        rows.append({'seq': seq, 'stage': stage.get('stage'), 'status': stage.get('status'),
                     'reason_code': stage.get('reason_code'), 'cause': cause(stage),
                     'phase': delta.get('phase'), 'plan_revision': delta.get('plan_revision'),
                     'tasks': _group(delta.get('tasks')),
                     'results': '\n'.join(_result_line(t, r) for t, r in (delta.get('results') or {}).items()),
                     'reviews': '\n'.join(f"{t}: " + ', '.join(f'{k}={v}' for k, v in r.items()) for t, r in (delta.get('reviews') or {}).items()),
                     'pending_input': delta.get('pending_input'), 'writes': ', '.join(delta.get('writes') or [])})
    return rows


def flow_text(diagnostics):
    """One line per stage for the summary: stage, status, transitions and causes."""
    lines = []
    for row in node_rows(diagnostics):
        head = f"{row['seq']}. {row['stage']} {row['status']}" + (f" [{row['reason_code']}]" if row['reason_code'] else '')
        extra = [x for x in (row['phase'] and 'phase ' + row['phase'], row['plan_revision'] and 'plan ' + row['plan_revision'],
                             row['tasks']) if x]
        lines.append(head + (' | ' + ' | '.join(extra) if extra else ''))
        lines.extend('   ↳ ' + c for c in row['cause'].splitlines())
    return '\n'.join(lines)
