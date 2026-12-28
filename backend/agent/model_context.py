"""Request-local transport aliases. Original graph IDs remain authoritative."""
from __future__ import annotations

import re


class Aliases:
    def __init__(self, prefix, values):
        ordered = dict.fromkeys(v for v in values if isinstance(v, str) and v)
        self.forward = {}
        for value in ordered:
            if len(value) < 16:
                continue
            alias = f'{prefix}{len(self.forward) + 1}'
            if alias in ordered:
                # Mixed legacy and compact IDs: leave this namespace untouched.
                self.forward.clear()
                break
            self.forward[value] = alias
        self.reverse = {v: k for k, v in self.forward.items()}

    def rewrite(self, row, fields, *, restore=False):
        table = self.reverse if restore else self.forward
        return _map(row, fields, table)


def _map(value, fields, table, field=None):
    if isinstance(value, list):
        return [_map(item, fields, table, field) for item in value]
    if isinstance(value, dict):
        return {k: _map(v, fields, table, k) for k, v in value.items()}
    if isinstance(value, str) and field in fields:
        return table.get(value, value)
    return value


def _internal_view(data, *, evidence=False):
    """Only shorten internal lookup keys. Never rewrite quotes or model output IDs."""
    fields = {'rate_option_id', 'disclosure_id'}
    if evidence:
        fields.update({'evidence_ref', 'evidence_refs'})

    def identifiers(value, field=None):
        if isinstance(value, dict):
            for key, item in value.items():
                yield from identifiers(item, key)
        elif isinstance(value, list):
            for item in value:
                yield from identifiers(item, field)
        elif field in fields and isinstance(value, str):
            yield value

    aliases = Aliases('meta', identifiers(data))
    return aliases.rewrite(data, fields) if aliases.forward else data


def product_review_view(context):
    hits = context.get('hits') or []
    refs = Aliases('ev', (ref for h in hits for ref in h.get('evidence_refs', [])))
    view = _internal_view(hits)
    if refs.forward:
        view = refs.rewrite(view, {'evidence_refs', 'evidence_ref'})
    return (context if view is hits else {**context, 'hits': view}), refs


def advice_view(context):
    """Shorten opaque execution identifiers, never the model's citation tokens."""
    context = _internal_view(context, evidence=True)
    tasks = (context.get('objective_coverage') or {}).get('tasks') or []
    assessments = context.get('condition_assessments') or {}
    ids = [t.get(key) for t in tasks for key in ('task_id', 'run_id')]
    opaque = [v for v in ids if isinstance(v, str) and re.fullmatch(r'(?:candidate__|run_)[0-9a-f]{16,}', v)]
    aliases = Aliases('exec', [*opaque, *(key for key in assessments if '/run_' in key)])
    if not aliases.forward or any(alias in assessments or alias in ids for alias in aliases.reverse):
        return context
    view = aliases.rewrite(context, {'task_id', 'task_ids', 'dependency_task_ids', 'source_task_id', 'source_task_ids',
                                     'run_id', 'source_run_id', 'candidate_ref', 'candidate_refs'})
    if assessments:
        view['condition_assessments'] = {aliases.forward.get(k, k): v
                                        for k, v in view['condition_assessments'].items()}
    return view
