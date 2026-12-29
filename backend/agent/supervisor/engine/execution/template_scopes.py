"""Combine independent monetary templates without sharing their inputs.

Writes the server-owned record read by agent.consultation.template_inputs.
Combinations that cannot be proven independent keep their existing block.
"""
from copy import deepcopy
from dataclasses import replace
import re

from agent.consultation.clarification import derive_deposit
from agent.consultation.template_inputs import KEY, question_scopes, record_for
from agent.supervisor.engine.execution.recipe_runtime import POLICY, SIMPLE
from agent.supervisor.planning.semantic.composer import scope_fields

PROFILE = 'authenticated_profile'


def independent(selection):
    """Fresh recommendations only, each stated in its own part of the question."""
    choices = selection.route.selections
    ids = [c.template_id for c in choices]
    monetary = [c for c in choices if c.template_id in SIMPLE]
    if (len(monetary) < 2 or len(set(ids)) != len(ids) or not set(ids) <= SIMPLE | POLICY
            or selection.scenario_template or selection.scenario_options or selection.route.reference
            or any(c.reference or c.scenario_branch for c in choices)):
        return False
    question = selection.request['user_query']
    if any(not c.quote or question.count(c.quote) != 1 for c in monetary):
        return False
    spans = sorted((question.index(c.quote), len(c.quote)) for c in monetary)
    return all(start + size <= following for (start, size), (following, _) in zip(spans, spans[1:]))


_OWN_WORDS = {
    'saving_recommendation': re.compile(r'적금|매달|매월|한\s*달에|(?<![가-힣])월(?=\s*\d)|\d\s*[가-힣]*원\s*씩'),
    'deposit_allocation': re.compile(r'예금|예치|비상금|현금|여[윳유]\s*돈|목돈|통장|보유\s*자금'),
}
_BOUNDARY = re.compile(r'(?<!\d)[,.]|[,.](?!\d)|[;\n]')


def separate_quotes(selections, question):
    """Give a savings and a deposit request their own part of one question.

    The router sometimes quotes the whole sentence for both, which leaves no
    owner for each amount and period. The parts are cut only where every word
    of one request precedes every word of the other and no number is in between.
    """
    pair = [c for c in selections if c.template_id in _OWN_WORDS]
    if len(pair) != 2 or pair[0].template_id == pair[1].template_id:
        return selections
    spans = [(question.index(c.quote), question.index(c.quote) + len(c.quote)) if question.count(c.quote) == 1 else None
             for c in pair]
    if None not in spans and (spans[0][1] <= spans[1][0] or spans[1][1] <= spans[0][0]):
        return selections
    words = {c.template_id: [m.span() for m in _OWN_WORDS[c.template_id].finditer(question)] for c in pair}
    if not all(words.values()):
        return selections
    first, second = sorted(words, key=lambda tid: words[tid][0][0])
    end, start = max(e for _, e in words[first]), words[second][0][0]
    if end > start:
        return selections
    marks = [m.end() for m in _BOUNDARY.finditer(question, end, start)]
    cut = marks[-1] if marks else start
    if re.search(r'\d', question[cut:start]) or (not marks and re.search(r'\d', question[end:start])):
        return selections
    parts = {first: question[:cut].strip(' ,'), second: question[cut:].strip()}
    if any(not part or question.count(part) != 1 for part in parts.values()):
        return selections
    return tuple(replace(c, quote=parts[c.template_id]) if c.template_id in parts else c for c in selections)


def overlapping_fields(request):
    fields = [field for scope, field in scope_fields(request) if scope != PROFILE]
    return {field for field in fields if fields.count(field) > 1}


def prior_fact(source, scope, field):
    """A verified value of this same consultation, kept while waiting for answers."""
    record = record_for(source.get('consultation_context'))
    if (record is None or source.get('phase') != 'waiting_for_user'
            or record.get('consultation_id') != source.get('consultation_id')):
        return None
    return record['scopes'].get(scope, {}).get('facts', {}).get(field)


def answer_key(source, question_id, matches):
    """Which scope an answer to a field shared by several scopes belongs to."""
    scope = question_scopes(source.get('consultation_context')).get(question_id)
    owned = [key for key in matches if key[0] == scope]
    return owned[0] if len(owned) == 1 else None


def scoped_questions(selection, questions):
    """Ask a shared field for one scope at a time, naming the scope.

    Native pending questions are identified by field, so two open questions for
    the same field would be merged. The next scope is asked after this answer.
    """
    shared = overlapping_fields(selection.request)
    labels = {c.scope: c.purpose for c in selection.route.selections}
    asked, result, owners = set(), [], {}
    for question in questions:
        fields = set(question['fields'])
        if fields & asked:
            continue
        asked |= fields
        if fields & shared:
            owners[question['id']] = question['scope']
            question = {**question, 'question': f"{labels[question['scope']]}: {question['question']}"}
        result.append(question)
    return result, owners


def _verified_fact(ctx, source, context, shared, key):
    scope, field = key
    row = ctx['resolved'][key]
    if row['source'] == 'current_message' and key in ctx.get('source_spans', {}):
        return {'value': deepcopy(row['value']), 'source': 'user_reported',
                'quote': ctx['source_quotes'][key], 'source_turn_id': source['turn_id']}
    common = None if field in shared else (context.get('facts') or {}).get(field)
    for known in (prior_fact(source, scope, field), common):
        if known and known.get('value') == row['value']:
            return deepcopy(known)
    if row['source'] not in {'current_message', 'user_confirmation'}:
        raise ValueError('SCOPED_INPUT_PROVENANCE')
    return {'value': deepcopy(row['value']), 'source': 'user_reported',
            'quote': ctx['source_quotes'].get(key) or '구조화 답변',
            'source_turn_id': source['turn_id']}


def store_inputs(context, selection, ctx, source, owners):
    """Replace the record with this turn's verified values, not yet bound to tasks."""
    shared = overlapping_fields(selection.request)
    scopes = {c.scope: {'quote': c.quote, 'facts': {}} for c in selection.route.selections}
    for scope, field in ctx['resolved']:
        if scope != PROFILE:
            scopes[scope]['facts'][field] = _verified_fact(ctx, source, context, shared, (scope, field))
    for entry in scopes.values():
        # Same arithmetic and derivation proof as the guided deposit intake.
        derive_deposit({'guided_kind': 'deposit', 'facts': entry['facts']}, source['turn_id'])
    for field in shared:
        # A shared field has no single common value.
        (context.get('facts') or {}).pop(field, None)
    context[KEY] = {'version': 1, 'consultation_id': source['consultation_id'], 'scopes': scopes,
                    'questions': {**question_scopes(source.get('consultation_context')), **owners}, 'tasks': {}}


def bind_tasks(context, selection, diagnostics):
    """Every published task belongs to the template whose recipe produced it."""
    scopes = {c.template_id: c.scope for c in selection.route.selections}
    context[KEY]['tasks'] = {task_id: scopes[path['template_id']]
                             for path in diagnostics['paths'] for task_id in path.get('task_ids', [])}
    if set(context[KEY]['tasks']) != set(diagnostics['published_task_ids']):
        raise ValueError('SCOPED_TASK_BINDING_INCOMPLETE')
