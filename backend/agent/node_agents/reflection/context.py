"""Read-only projection of the already prepared Final Advice context."""
from __future__ import annotations

import json
import math
import re
import unicodedata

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
                           'target_name', 'institution_name', 'category', 'status', 'availability', 'value_kind',
                           'as_of', 'disclosure_month', 'saving_type', 'repayment_type', 'average_rate_status', 'label',
                           'unit', 'amount_basis', 'feasible', 'term_months', 'rate_type', 'rate_basis',
                           'calculation_tool', 'scenario_id', 'may_be_truncated', 'candidate_key',
                           'calculation_candidate_keys', 'source_kind', 'point_count', 'eligibility_status'))
        if ref.get('kind') != kind:
            item['descriptor_kind'] = ref.get('kind')
        item['kind'] = kind
        value = ref.get('value')
        if type(value) in (int, float, bool):
            item['value'] = value
        elif value is not None or (kind == 'F' and obj(native.get('internal')).get('value') is not None):
            item['has_value'] = True  # Large/textual facts remain references, not raw prose.
        if kind == 'F':
            # Native catalog option F refs carry rates, not a scalar value.
            # Copy only the verified model-facing numeric fields, never invent a rate.
            rates = {field: amount for field, amount in obj(ref.get('rates')).items()
                     if field in ('base_rate', 'max_rate', 'min_rate', 'average_rate')
                     and type(amount) in (int, float) and math.isfinite(amount)}
            if rates:
                item['rates'] = rates
                item['has_value'] = True
                bases = {field: basis for field, basis in obj(ref.get('rate_bases')).items()
                         if (field in rates or field == 'average_rate' and ref.get('average_rate_status') == 'not_provided')
                         and basis in ('advertised_base_rate', 'advertised_max_rate',
                                       'advertised_range', 'average_new_loans')}
                if bases:
                    item['rate_bases'] = bases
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
    scope = explicit_scope_signals(state, original)
    if scope:
        result['scope_signals'] = scope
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


# The weak attached-particle heuristic is deliberately conservative, not a
# Korean morphological parser. Require a multi-character stem; avoid common
# alternatives and number grouping. All signals only admit an optional review.
_ATTACHED = re.compile(r'(?<![가-힣])([가-힣]{2,}?)(이랑|하고|랑|과|와)(?=\s+\S)')
_ALTERNATIVE = re.compile(r'중(?:에서)?\s*(?:무엇|어느|어떤|하나|뭐)|둘\s*중')
_LIST_SEPARATOR = re.compile(r'(?<![0-9])[,，、;；](?![0-9])|(?<=\d)[,，](?!\d)|(?<!\d)[,，](?=\d)')
_CONDITION_TOKEN = re.compile(r'(?:매월|매달|월|연|만|천|백|원|개월|년|세|살|이하|이상|씩|정도|기준|기간|금액|예산|나이|소득)')
_QUOTED = re.compile(r'"([^"\n]{2,100})"|“([^”\n]{2,100})”|‘([^’\n]{2,100})’|\'([^\'\n]{2,100})\'')
_HORIZON = re.compile(r'(?<![0-9])([0-9]{1,3})\s*(개월|년)\s*(?:뒤|후)')


def _content_clause(value):
    # Commas between numeric input conditions are not multi-objective requests.
    value = re.sub(r'\d+(?:[.,]\d+)*\s*(?:만|천|백|억)?\s*(?:원|개월|년|세|살|%|퍼센트)?', ' ', value)
    return any(len(t) >= 2 and not _CONDITION_TOKEN.fullmatch(t)
               for t in re.findall(r'[가-힣A-Za-z]+', value))


def compound_question(question):
    if not isinstance(question, str):
        return False
    if (_COMPOUND.search(question) or question.count('?') + question.count('？') > 1
            or len(_LIST.findall(question)) > 1):
        return True
    if _ALTERNATIVE.search(question):
        return False
    # Respect Korean particle allomorphs (과 after consonant, 와 after vowel).
    for m in _ATTACHED.finditer(question):
        stem, particle = m.groups()
        final = (ord(stem[-1]) - ord('가')) % 28
        if particle == '과' and not final or particle == '와' and final:
            continue
        if particle == '이랑' and not final or particle == '랑' and final:
            continue
        return True
    clauses = _LIST_SEPARATOR.split(question)
    return len(clauses) > 1 and sum(_content_clause(c) for c in clauses) >= 2


def _normalized(value):
    return re.sub(r'[^0-9a-z가-힣]', '', unicodedata.normalize('NFKC', value).casefold())


def explicit_scope_signals(state, question):
    """High-specificity single-task scope hints shared by both admission gates.

    Do not score lexical similarity or infer financial categories. Quoted target
    names and explicit future horizons are only cues to inspect the request,
    never proof of an error or a repair authorization. No additional I/O.
    """
    tasks = rows(obj(state.get('execution_plan')).get('tasks'))
    if len(tasks) != 1 or not isinstance(tasks[0], dict) or not text(question):
        return []
    task = tasks[0]
    signals = []
    targets = [_normalized(v) for target in rows(obj(task.get('search_spec')).get('targets'))
               if isinstance(target, dict) for v in (target.get('name'), target.get('institution_name'))
               if text(v)]
    quoted = [_normalized(next(v for v in groups if v)) for groups in _QUOTED.findall(question)]
    if targets and any(len(v) >= 2 and not any(v in t or t in v for t in targets if t) for v in quoted):
        signals.append('EXPLICIT_TARGET_SCOPE')
    requested = {int(n) * (12 if unit == '년' else 1) for n, unit in _HORIZON.findall(question)}
    if task.get('agent') != 'fund' or len(requested) != 1:
        return signals
    tid = task.get('task_id')
    out = obj(obj(state.get('agent_results')).get(tid))
    review = obj(obj(state.get('review_results')).get(tid))
    if (task.get('status') != 'completed' or not text(task.get('run_id'))
            or out.get('task_id') != tid or out.get('run_id') != task['run_id']
            or out.get('status') != 'completed'
            or out.get('scenario_id') != task.get('scenario_id')
            or out.get('plan_revision') != obj(state.get('execution_plan')).get('revision')
            or review.get('target_run_id') != task['run_id']
            or obj(review.get('acceptance')).get('status') != 'passed'):
        return signals
    data = obj(out.get('data'))
    horizons = set()
    for calc in rows(data.get('calculations')):
        if not isinstance(calc, dict) or calc.get('tool') != 'project_future_assets' or calc.get('status') != 'completed':
            continue
        ref = calc.get('evidence_ref')
        evidence = obj(obj(data.get('calculation_evidence')).get(ref))
        if ref not in rows(out.get('evidence_refs')) or evidence.get('tool') != calc['tool']:
            continue
        n = obj(evidence.get('inputs')).get('horizon_months')
        if type(n) is int and n > 0 and obj(calc.get('data')).get('horizon_months') == n:
            horizons.add(n)
    if len(horizons) == 1 and horizons != requested:
        signals.append('EXPLICIT_HORIZON_SCOPE')
    return signals


def _covered_coordination(projection, question):
    """Ignore a weak conjunction only within one fully delivered maintain/add request."""
    groups = projection.get('template_groups', [])
    if (projection.get('coverage') != 'covered' or len(groups) != 1
            or groups[0].get('template_id') != 'maintain_and_add'
            or groups[0].get('binding') != 'direct_stage'
            or set(groups[0]['task_ids']) != {t['task_id'] for t in projection['tasks']}
            or any(t.get('coverage') != 'covered' or t.get('known_issues') for t in projection['tasks'])):
        return False
    refs = projection['references']
    if not (any(r.get('kind') == 'C' for r in refs)
            and any(r.get('name') == 'principal_krw' for r in refs)):
        return False
    # Other requests, qualifications or questions still need semantic review.
    before, sep, after = question.partition('유지하면서')
    if not sep or re.search(r'추천|비교|분석|계산|알려|[?？]', before):
        return False
    if not re.fullmatch(r'\s*(?:추가로\s*)?(?:매달|매월|월)?\s*[\d,.만천원개월년씩\s]+'
                        r'(?:넣을|납입할|가입할)?\s*(?:적금|예금)(?:을|를)?\s*추천해\s*(?:줘|주세요)[.!?]?', after):
        return False
    return not compound_question(before)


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
    if compound_question(question) and not _covered_coordination(projection, question):
        codes.append('POSSIBLE_OBJECTIVE_GAP')
    codes.extend(code for code in ('EXPLICIT_TARGET_SCOPE', 'EXPLICIT_HORIZON_SCOPE')
                 if code in rows(projection.get('scope_signals')))
    return codes
