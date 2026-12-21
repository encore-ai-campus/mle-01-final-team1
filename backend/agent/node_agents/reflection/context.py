"""Read-only projection of the already prepared Final Advice context."""
from __future__ import annotations

import json
import re

from .contracts import MAX_INPUT_BYTES


class ProjectionUnavailable(ValueError):
    pass


def obj(value):
    return value if isinstance(value, dict) else {}


def rows(value):
    return value if isinstance(value, list) else []


def text(value):
    return isinstance(value, str) and bool(value.strip())


def _pick(row, keys):
    # Values are already projected by Final Advice or owned by the server plan.
    return {k: row[k] for k in keys if k in row and row[k] is not None}


def project(state, resolved, context):
    """No raw profile, raw search rows, source URLs, schedules or tool outputs.

    Keep the whole effective question and every projected reference. If the
    bounded representation does not fit, abstain rather than silently sampling
    evidence and claiming an objective is missing.
    """
    question = context.get('question')
    if not text(question):
        raise ProjectionUnavailable('MISSING_QUESTION')
    coverage = obj(context.get('objective_coverage'))
    status_by_id = {t['task_id']: t for t in rows(coverage.get('tasks'))
                    if isinstance(t, dict) and text(t.get('task_id'))}
    tasks = []
    for t in rows(obj(state.get('execution_plan')).get('tasks')):
        if not isinstance(t, dict) or not text(t.get('task_id')):
            raise ProjectionUnavailable('INVALID_TASK_PROJECTION')
        tid = t['task_id']
        c = status_by_id.get(tid)
        if c is None:
            raise ProjectionUnavailable('COVERAGE_UNAVAILABLE')
        logical = obj(t.get('candidate_scope')).get('template_task_id') or tid
        if not text(logical):
            raise ProjectionUnavailable('INVALID_LOGICAL_TASK')
        spec = obj(t.get('search_spec'))
        tasks.append({
            'task_id': tid, 'logical_task_id': logical,
            'agent': t.get('agent'), 'scenario_id': t.get('scenario_id'),
            'objective': t.get('objective'), 'depends_on': list(rows(t.get('depends_on'))),
            'coverage': c.get('status'), 'known_issues': list(rows(c.get('reason_codes'))),
            'search_request': {**_pick(spec, ('mode', 'product_types', 'fact_fields', 'sort')),
                               'targets': [_pick(x, ('kind', 'name', 'institution_name'))
                                           for x in rows(spec.get('targets')) if isinstance(x, dict)]},
        })
    tasks_by_id = {t['task_id']: t for t in tasks}
    task_ids = set(tasks_by_id)
    if not tasks or len(task_ids) != len(tasks):
        raise ProjectionUnavailable('INVALID_TASK_SET')
    if any(not set(t['depends_on']) <= task_ids for t in tasks):
        raise ProjectionUnavailable('INVALID_TASK_DEPENDENCIES')
    references = []
    for ref in rows(context.get('references')):
        if not isinstance(ref, dict) or not text(ref.get('ref')):
            raise ProjectionUnavailable('INVALID_REFERENCE_PROJECTION')
        native = obj(resolved.items.get(ref['ref']))
        payload = obj(native.get('payload'))
        # D is a server-derived cross-branch difference; the comparator already
        # owns it. It is not an independently attributable task result.
        kind = native.get('kind')
        if kind == 'D':
            continue
        owner = payload.get('source_task_id')
        # Native candidate payloads contain the public candidate reference only;
        # their full execution/scenario identity lives in internal.source.
        source = obj(obj(native.get('internal')).get('source')) if kind == 'C' else payload
        # Native S/G/A/R descriptors may have a model-facing 'kind' such as
        # asset_projection, which is not the reference namespace.
        if (kind not in ('C', 'M', 'F', 'T', 'S', 'G', 'A', 'R')
                or owner not in task_ids or owner not in resolved.accepted
                or (kind in ('C', 'M', 'F', 'T') and kind != ref.get('kind'))
                or source.get('source_task_id') != owner
                or (payload.get('source_run_id') is not None
                    and source.get('source_run_id') != payload['source_run_id'])
                or source.get('scenario_id') != tasks_by_id[owner]['scenario_id']):
            raise ProjectionUnavailable('REFERENCE_OWNER_UNAVAILABLE')
        # Only use the prepared model-facing fields; no raw evidence prose.
        item = _pick(ref, ('ref', 'kind', 'name', 'field', 'display_label', 'goal_label', 'goal_ref',
                           'target_name', 'category', 'status', 'availability', 'value_kind',
                           'unit', 'amount_basis', 'feasible', 'term_months', 'rate_type',
                           'calculation_tool', 'scenario_id', 'may_be_truncated', 'candidate_key',
                           'calculation_candidate_keys', 'source_kind', 'point_count', 'eligibility_status'))
        if ref.get('kind') != kind:
            item['descriptor_kind'] = ref.get('kind')
        item['kind'] = kind
        value = ref.get('value')
        if type(value) in (int, float, bool):
            item['value'] = value
        elif value is not None:
            item['has_value'] = True  # The content itself is intentionally not copied.
        item['task_id'] = owner
        item['scenario_id'] = source.get('scenario_id')
        eligibility = obj(ref.get('eligibility'))
        if text(eligibility.get('status')):
            item['eligibility_status'] = eligibility['status']
        references.append(item)
    if not references or len({r['ref'] for r in references}) != len(references):
        raise ProjectionUnavailable('NO_USABLE_REFERENCES')
    hierarchy = obj(getattr(resolved, 'advice_hierarchy', None))
    groups = []
    for branch in rows(hierarchy.get('branches')):
        if not isinstance(branch, dict):
            continue
        for e in rows(branch.get('evaluations')):
            if not isinstance(e, dict) or e.get('binding') not in ('explicit', 'direct_stage'):
                continue
            bound = rows(e.get('task_ids'))
            if not bound or not set(bound) <= task_ids:
                continue
            groups.append({'scenario_id': branch.get('scenario_id'), 'task_ids': list(bound),
                           'template_id': e.get('template_id'), 'binding': e['binding']})
    scenarios = [_pick(s, ('id', 'label')) for s in rows(context.get('scenarios')) if isinstance(s, dict)]
    # combined_query already retains the original question and the latest reply.
    # Use the original alone for weak compound-request signals, not a form reply.
    original = obj(state.get('consultation_context')).get('original_query')
    if not text(original) or original not in question:
        original = question
    result = {
        'question': question,
        'intent': _pick(obj(context.get('intent')), ('purpose', 'operation', 'analysis_mode', 'strategy_preference')),
        'tasks': tasks, 'template_groups': groups, 'scenarios': scenarios,
        'goals': [_pick(g, ('goal_ref', 'status', 'source_task_ids')) for g in rows(coverage.get('goals')) if isinstance(g, dict)],
        'references': references, 'coverage': coverage.get('status'),
        # These are existing typed input conditions, not result evidence IDs.
        'input_conditions': [_pick(i, ('field', 'label', 'role', 'source', 'value_text',
                                       'scenario_id', 'source_task_id', 'members'))
                             for i in rows(context.get('input_conditions')) if isinstance(i, dict)],
        'comparison_status': obj(context.get('comparison')).get('status', 'not_requested'),
    }
    if original != question:
        result['original_question'] = original
    try:
        encoded = json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf-8')
        size = len(encoded)
    except (ValueError, TypeError) as exc:
        raise ProjectionUnavailable('INVALID_PROJECTED_CONTEXT') from exc
    if size > MAX_INPUT_BYTES:
        raise ProjectionUnavailable('PROJECTION_LIMIT')
    return json.loads(encoded)  # Detached from mutable native State/context.


# These are weak, language-level coordination cues, not financial/template routing
# rules. False positives only admit a bounded optional review; never reject.
_COMPOUND = re.compile(r'그리고|동시에|각각|면서|또한|뿐만\s*아니라|(?:추가로|별도로)\s*[^\n]+|\b(?:및|아울러|더불어|and|also|simultaneously|as well as)\b', re.I)
_LIST = re.compile(r'^\s*(?:\d+[.)]|[-•])\s+\S', re.M)


def compound_question(question):
    return bool(_COMPOUND.search(question) or question.count('?') + question.count('？') > 1
                or len(_LIST.findall(question)) > 1)


def detect_risks(projection):
    tasks = {t['task_id']: t for t in projection['tasks']}
    codes = []
    goals = {g.get('goal_ref') for g in projection['goals'] if text(g.get('goal_ref'))}
    goals.update(r['goal_ref'] for r in projection['references'] if text(r.get('goal_ref')))
    if len(goals) > 1:
        codes.append('MULTIPLE_GOALS')
    groups = {}
    for g in projection['template_groups']:
        groups.setdefault(g['scenario_id'], set()).add(tuple(sorted(g['task_ids'])))
    # Unbound plans: count independent logical roots per scenario, not fan-out
    # candidate children or individual agents within a bound recipe.
    roots = {}
    for t in tasks.values():
        if not t['depends_on'] and t['coverage'] != 'excluded':
            roots.setdefault(t['scenario_id'], set()).add(t['logical_task_id'])
    scopes = set(groups) | set(roots)
    multiple = any(len(groups[s]) > 1 if s in groups else len(roots[s]) > 1 for s in scopes)
    if multiple:
        codes.append('MULTIPLE_OBJECTIVES')
    # Multiple independent inputs feeding a task can expose a combination gap.
    # Count logical inputs, not candidate expansion siblings.
    if any(len({tasks[d]['logical_task_id'] for d in t['depends_on']
                if tasks[d]['coverage'] != 'excluded'}) > 1 for t in tasks.values()):
        codes.append('COMBINED_STRATEGY')
    if len(projection['scenarios']) > 1 and projection['comparison_status'] != 'not_comparable':
        codes.append('SCENARIO_SYNTHESIS')
    question = projection.get('original_question', projection['question'])
    if compound_question(question):
        codes.append('POSSIBLE_OBJECTIVE_GAP')
    return codes
