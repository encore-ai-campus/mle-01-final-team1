"""Compact only adjacent, server-authored calculation explanations.

The delivery ledger and evidence contract still run once per calculation.
Never use display text alone to infer that two financial results coincide.
"""
from collections import Counter
from dataclasses import dataclass
from itertools import groupby

from .goal_targets import goal_label
from .input_conditions import calculation_scope
from .metric_display import label_for


@dataclass(frozen=True)
class DisplayBlock:
    block: object
    body: str
    conditions: tuple
    entries: tuple
    primary_text: str


def _family(resolved, row, keys, section):
    block = row.block
    if (block.common or not block.scope or not block.primary or section['body'] != row.body
            or 'comparison' in section or not set(block.primary) <= set(keys)):
        return None
    signatures = []
    for key in keys:
        item = resolved.items.get(key)
        if not item or item['kind'] != 'M' or goal_label(item):
            return None
        p, internal = item['payload'], item['internal']
        if (p.get('candidate_id') or p.get('candidate_ref') or p.get('candidate_refs')
                or 'rate_option' in internal or not p.get('source_task_id') or not p.get('source_run_id')
                or calculation_scope(item) != block.scope or internal.get('tool') != block.tool):
            return None
        signatures.append(tuple(p.get(k) for k in (
            'name', 'unit', 'as_of', 'amount_basis', 'value_kind', 'rate_basis', 'feasible', 'plan_revision')))
    return block.scope[3], block.template_id, block.tool, block.title, signatures


def _shared_note(clause):
    # Never factor out a numeric result, a missing result, or an observed exception.
    return (clause.role in ('interpretation', 'limitation') and not clause.result_refs
            and clause.evidence_mode in ('definition', 'caution'))


def _combined_body(resolved, rows, compose_lines):
    common = set(rows[0].conditions)
    for row in rows[1:]:
        common.intersection_update(row.conditions)

    def notes(row):
        return [(c.code, c.role, c.evidence_mode, text) for c, text in row.entries if _shared_note(c)]

    shared = notes(rows[0])
    if not all(notes(row) == shared for row in rows[1:]):
        shared = []
    lines = []
    if common:
        labels = [pair[1] for pair in rows[0].conditions if pair in common]
        lines.append('공통 조건 · ' + ', '.join(labels))
    for row in rows:
        own = [text for field, text in row.conditions if (field, text) not in common]
        entries = [(c, text) for c, text in row.entries if not shared or not _shared_note(c)]
        results = compose_lines(resolved, row.block, entries)
        # A partial draft can mention just one result in another section.
        # Bind every varying input to its own approved metric in this list.
        if own and row.primary_text:
            results.insert(0, row.primary_text)
        parts = ([', '.join(own)] if own else []) + results
        if parts:
            lines.append('- ' + ' · '.join(parts))
    lines.extend(note[-1] for note in shared)
    return '\n'.join(lines)


def compact_calculations(resolved, sections, declarations, generated, section_refs, compose_lines):
    """Rebuild references from the original keys, never from the shortened prose."""
    def family(index):
        if index in generated:
            return _family(resolved, generated[index], declarations[index], sections[index])
        return None

    groups = [(kind, list(indices)) for kind, indices in groupby(range(len(sections)), family)]
    repeated = Counter(row.block.title for row in generated.values())
    titled = []
    for kind, indices in reversed(groups):
        if kind is None:
            continue
        start, end = indices[0], indices[-1] + 1
        rows = [generated[i] for i in indices]
        if len(rows) > 1:
            keys = list(dict.fromkeys(k for i in indices for k in declarations[i]))
            if len(keys) <= 80:
                body = _combined_body(resolved, rows, compose_lines)
                if body and len(body) <= 24000:
                    sections[start:end] = [dict(title=rows[0].block.title, body=body, **section_refs(resolved, keys))]
                    declarations[start:end] = [keys]
                    end = start + 1
        block = rows[0].block
        if repeated[block.title] > 1:
            label = label_for(resolved.items[block.primary[0]]['payload']['name'])
            from .semantic_contract import HEADING
            prefix = block.title.removesuffix(HEADING)
            title = prefix + label + ' 계산 내역'
            if len(title) <= 160:
                for section in reversed(sections[start:end]):
                    section['title'] = title
                    titled.append(section)
    # Different bases or non-adjacent runs must remain distinct.
    distinguish_headings(reversed(titled))


def distinguish_headings(sections):
    """Number only repeated server headings, in source order (never a ranking)."""
    sections = list(sections)
    counts = Counter(s['title'] for s in sections)
    seen = Counter()
    for section in sections:
        title = section['title']
        if counts[title] > 1:
            seen[title] += 1
            suffix = f' ({seen[title]}/{counts[title]})'
            if len(title + suffix) <= 160:
                section['title'] += suffix
