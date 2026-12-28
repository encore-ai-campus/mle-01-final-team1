"""Finish a scoped native request with the answers to its own questions.

The scoped gates (contract_switch, maintain_and_add, multi_goal_planning) prove
every figure against one complete user statement and its scoped registry. When
part of that statement was asked for and answered, the proof has nothing to read:
the answers are typed values, not words of the original question.

This module writes the missing part down once: the original question followed by
the answers, each with its server-owned label, and the registry of exactly those
values. The existing gates then verify the completed statement unchanged. Values
already stated in the question keep their own quote; nothing is guessed, and a
combination the gates reject still ends in their question or their refusal.
"""
from __future__ import annotations

from copy import deepcopy

from agent.consultation.amounts import written
from agent.consultation.scope import (
    CONTRACT_FIELDS, NEW_FIELDS, _fact, _ref, extract_registry,
)
from agent.supervisor.planning.tasks.registry import REGISTRY

CONTRACT_TEMPLATES = frozenset({'contract_switch', 'maintain_and_add'})
ROADMAP_TEMPLATE = 'multi_goal_planning'
_UNITS = {'monthly_contribution_krw': 'KRW/month', 'principal_krw': 'KRW', 'annual_rate_pct': '%/year'}
# extract_registry reads the roadmap budget and pool only in these forms.
_ROADMAP_SENTENCES = {'monthly_budget_krw': '매달 {}까지 저축할 수 있어요.',
                      'initial_savings_krw': '초기 저축액은 {}이에요.'}


def _requirements(template_id):
    return {r.field: r for r in REGISTRY[template_id].requirements if r.source == 'user'}


def _answers(template_id, rows):
    """This template's resolved consultation inputs, never a profile value."""
    scope, wanted = 'template:' + template_id, _requirements(template_id)
    return {field: row['value'] for (owner, field), row in rows.items()
            if owner == scope and field in wanted and row.get('value') is not None}


def _stated_contract(question, turn_id):
    """Contract terms the original question quotes, by their consultation field."""
    registry = extract_registry(question, turn_id)
    fields = (registry.get('reported_holding') or {}).get('fields') or {}
    refs = {**{field: fields.get(key) for field, key in CONTRACT_FIELDS.items()},
            **{field: 'new_savings:' + key for field, key in NEW_FIELDS.items()},
            'horizon_months': 'comparison:horizon_months'}
    rows = {field: (registry.get('facts') or {}).get(ref) or {} for field, ref in refs.items()}
    return {field: row for field, row in rows.items() if row.get('source') == 'user_reported'}


def _contract_registry(question, statement, values, turn_id, original_turn):
    """The one reported savings contract, from its quoted and answered terms."""
    stated = _stated_contract(question, original_turn)
    rows = {}
    for field, value in values.items():
        quoted = stated.get(field) or {}
        kind = 'rate' if field.endswith('_pct') else 'months' if field.endswith('_months') else 'money'
        if quoted.get('value') == value:
            rows[field] = quoted
        elif field in CONTRACT_FIELDS or field in NEW_FIELDS or field == 'horizon_months':
            rows[field] = {'value': value, 'quote': written(kind, value), 'source_turn_id': turn_id}
    required = ('contract_monthly_krw', 'contract_term_months', 'contract_elapsed_months')
    if any(field not in rows for field in required):
        return None
    monthly, term, elapsed = (rows[field]['value'] for field in required)
    if not 0 < elapsed < term or monthly <= 0:
        return None
    entity = 'reported_' + _ref('savings', monthly, term, elapsed)
    facts, fields = {}, {}

    def put(ref, row, owner, unit):
        facts[ref] = _fact(row['value'], row['quote'], row['source_turn_id'], owner, unit)

    for field, key in CONTRACT_FIELDS.items():
        if field in rows:
            fields[key] = f'{entity}:{key}'
            put(fields[key], rows[field], entity, _UNITS.get(key, 'month'))
    for key, value, inputs, unit in (
            ('remaining_months', term - elapsed, ('contract_term_months', 'elapsed_months'), 'month'),
            ('paid_principal_estimate_krw', monthly * elapsed, ('monthly_contribution_krw', 'elapsed_months'), 'KRW')):
        fields[key] = f'{entity}:{key}'
        facts[fields[key]] = {'value': value, 'source': 'derived', 'source_turn_id': turn_id, 'entity_ref': entity,
                              'unit': unit, 'derived_from': [fields[k] for k in inputs]}
    for field, key in NEW_FIELDS.items():
        if field in rows:
            put('new_savings:' + key, rows[field], 'new_savings', _UNITS.get(key, 'month'))
    if 'horizon_months' in rows:
        put('comparison:horizon_months', rows['horizon_months'], 'comparison', 'month')
    # A hypothetical exit rate is only ever the user's own words.
    early = 'comparison:assumed_early_termination_rate_pct'
    original = (extract_registry(question, original_turn).get('facts') or {}).get(early)
    if original:
        facts[early] = original
    return {'schema_version': 1, 'source_digest': _ref(statement), 'facts': facts, 'goals': [],
            'reported_holding': {'reported_contract_ref': entity, 'source': 'user_reported', 'persist': False,
                                 'product_type': 'savings', 'fields': fields},
            'reported_savings_present': True}


def _roadmap_registry(question, statement, values, turn_id, _original_turn):
    """The same goals, with the answered budget and pool read by the same grammar.

    The whole statement is read as of this turn: the Fund step re-reads it as one
    message before it binds the initial pool.
    """
    before, after = extract_registry(question, turn_id), extract_registry(statement, turn_id)
    facts = after.get('facts') or {}
    if not after.get('goals') or after['goals'] != before.get('goals'):
        return None
    slots = {'monthly_budget_krw': 'roadmap:monthly_budget_krw', 'initial_savings_krw': 'roadmap:initial_assets_krw'}
    if any((facts.get(ref) or {}).get('value') != values.get(field) for field, ref in slots.items()):
        return None
    return after


def complete(template_id, question, rows, turn_id, original_turn=None):
    """(statement, registry) for a fully answered scoped request, else None.

    Answers that contradict each other leave no registry, so the gate asks for
    the terms again instead of computing with one of them.
    """
    values = _answers(template_id, rows)
    if template_id == ROADMAP_TEMPLATE:
        stated = {field: (extract_registry(question, turn_id).get('facts') or {}).get(ref, {}).get('value')
                  for field, ref in (('monthly_budget_krw', 'roadmap:monthly_budget_krw'),
                                     ('initial_savings_krw', 'roadmap:initial_assets_krw'))}
        said = [sentence.format(written('money', values[field])) for field, sentence in _ROADMAP_SENTENCES.items()
                if field in values and stated[field] != values[field]]
        build = _roadmap_registry
    elif template_id in CONTRACT_TEMPLATES:
        stated = {field: row['value'] for field, row in _stated_contract(question, turn_id).items()}
        said = [f'{r.label}: {written(r.kind, values[field])}.' for field, r in _requirements(template_id).items()
                if field in values and stated.get(field) != values[field]
                and not (r.kind == 'text' and str(values[field]) in question)]
        build = _contract_registry
    else:
        return None
    # An answer may only confirm what the question already says ("1년 뒤 기준").
    statement = question + '\n추가 답변: ' + ' '.join(said) if said else question
    registry = build(question, statement, values, turn_id, original_turn or turn_id)
    return statement, registry


def resume(source, template_id, rows):
    """The waiting request as one verified statement, ready for its scoped gate.

    Only a request whose server-issued common questions are all answered and that
    has no plan yet is completed. Returns the new source, or None.
    """
    pending = source.get('pending_input') or []
    if (source.get('phase') != 'waiting_for_user' or source.get('execution_plan') or source.get('scenario_state')
            or not pending or any(q.get('status') != 'resolved' or q.get('scenario_id') is not None for q in pending)):
        return None
    context = deepcopy(source.get('consultation_context') or {})
    question, turn_id = context.get('original_query'), source.get('turn_id')
    if not isinstance(question, str) or not question.strip():
        return None
    completed = complete(template_id, question, rows, turn_id, context.get('scoped_original_turn_id'))
    if completed is None:
        return None
    context['original_query'], registry = completed
    context.pop('scoped_registry', None)
    if registry:
        context['scoped_registry'] = registry
    context['scoped_original_turn_id'] = turn_id
    context.pop('reported_contracts_v2', None)
    context.pop('profile_preparation', None)
    return {**source, 'phase': 'planning', 'pending_input': [], 'consultation_context': context}
