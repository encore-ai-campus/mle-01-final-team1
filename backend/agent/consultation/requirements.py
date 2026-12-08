"""Scope-local input availability at the existing Dispatcher/Collector boundary.

Only field names and execution identity are recorded in workflow_report. This is
not a profile reader, financial calculator, new State schema or approval path.
The already validated AgentInput remains the authoritative execution payload.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime

_RECORDS = frozenset({'goals', 'holdings', 'liabilities', 'policy_benefits'})
# These fields can describe a distinct goal allocation, not an individual deposit.
_EXACT_SCOPED_FIELDS = frozenset({'monthly_budget_krw', 'initial_goal_assets_krw'})


def _mapping(value):
    return value if isinstance(value, Mapping) else {}


def _profile_path(field):
    from agent.supervisor.tools.profile_fields import canonical_profile_path
    if field in ('age', 'basic_profile.age'):
        return 'basic_profile.age'
    try:
        return canonical_profile_path(field)
    except (ValueError, TypeError, KeyError):
        return None


def _name(field):
    from agent.consultation.context import canonical
    return _profile_path(field) or (field if field in _EXACT_SCOPED_FIELDS else canonical(field))


def _scalar(field, value):
    """Zero and False are valid; absence, null, blank, records are not scalars."""
    from agent.consultation.context import checked_answer, field_info
    if value is None or isinstance(value, (list, tuple, dict, set)):
        return False
    if isinstance(value, str) and not value.strip():
        return False
    if isinstance(value, (date, datetime)):
        value = value.date().isoformat() if isinstance(value, datetime) else value.isoformat()
    # Profile enums, including risk tolerance, are validated by the existing
    # profile schema rather than by generic text-form parsing.
    path = _profile_path(field)
    if path and path != 'basic_profile.age':
        from agent.supervisor.tools.profile_fields import validate_profile
        domain, leaf = path.split('.')
        if leaf in _RECORDS:
            return False
        try:
            validate_profile(domain, {leaf: value})
            return True
        except (ValueError, TypeError, KeyError):
            return False
    try:
        if field_info(field)[1] == 'unsupported':
            return False
        checked_answer(field, value)
        return True
    except (ValueError, TypeError, KeyError):
        return False


def _valid_consultation(field, row, facts):
    from agent.consultation.clarification import valid_fact
    if field in ('age', 'basic_profile.age') and _mapping(row).get('self_reported') is not True:
        return False
    return valid_fact(field, row, facts) and _scalar(field, row.get('value'))


def reported_profile_values(context):
    """Reuse the template gate's existing source and schema rules, never infer
    a DB field from a planned amount or a non-self-reported age.
    """
    from agent.supervisor.tools.profile_fields import validate_overlay
    result = {}
    for field, row in _mapping(_mapping(context).get('facts')).items():
        if not isinstance(field, str) or not isinstance(row, Mapping):
            continue
        if row.get('source') != 'user_reported' or row.get('value') is None:
            continue
        path = _profile_path(field)
        if not path:
            continue
        leaf = path.split('.')[1]
        if leaf in _RECORDS or (leaf == 'age' and row.get('self_reported') is not True):
            continue
        try:
            validate_overlay({leaf: row['value']}, supplied=True)
        except (ValueError, TypeError, KeyError):
            continue
        result[leaf] = row['value']
    return result


def project_reported_profile(snapshot, task, *, branched):
    """Temporary view only. Preserve existing scenario overrides and DB State.

    An explicitly reported age/location must not be combined with an old
    incompatible birthday/district. Only the already scoped, server-owned facts
    can fill the view. Existing AgentBinding.prepare still chooses its fields.
    """
    if (branched or task.get('scenario_id') is not None
            or (task.get('agent') in ('product', 'policy')
                and _mapping(task.get('search_spec')).get('mode') == 'facts')):
        return snapshot
    reported = reported_profile_values(snapshot.get('consultation_context'))
    if not reported:
        return snapshot
    intent = dict(snapshot.get('intent') or {})
    supplied = dict(intent.get('supplied_values') or {})
    basic = dict(snapshot.get('basic_profile') or {})
    if 'age' in reported:
        # Age is a view-only statement; never write/derive a birth date.
        basic.pop('birth_date', None)
        supplied.pop('birth_date', None)
    if 'region_sido' in reported and 'region_sigungu' not in reported:
        old_region = supplied.get('region_sido', basic.get('region_sido'))
        if old_region != reported['region_sido']:
            basic.pop('region_sigungu', None)
            supplied.pop('region_sigungu', None)
    drop_unpaired_sido(basic, supplied, reported)
    intent['supplied_values'] = {**supplied, **reported}
    return {**snapshot, 'basic_profile': basic, 'intent': intent}



def drop_unpaired_sido(basic, supplied, reported):
    """A district reported without its province keeps a saved province only when
    the saved district is the same one; otherwise the pair would mix two places."""
    if 'region_sigungu' not in reported or 'region_sido' in reported:
        return
    if supplied.get('region_sigungu', basic.get('region_sigungu')) != reported['region_sigungu']:
        basic.pop('region_sido', None)
        supplied.pop('region_sido', None)


def _profile_names(view, *, agent):
    found = set()
    for domain in ('basic_profile', 'financial_profile'):
        for key, value in _mapping(_mapping(view).get(domain)).items():
            if not isinstance(key, str):
                continue
            path = domain + '.' + key
            if _profile_path(path) == path and _scalar(path, value):
                found.add(path)
    # The search engine computes age from a valid birth date and treats an
    # already supplied age as sufficient for the age-related birth_date question.
    # Do not use this equivalence for a true birth-date requirement in other agents.
    if agent in ('product', 'policy') and found.intersection({'basic_profile.age', 'basic_profile.birth_date'}):
        found.update({'basic_profile.age', 'basic_profile.birth_date'})
    return found


def _delivery_manifest(payload, agent):
    """Collect names from the actual final AgentInput (not all MainState)."""
    facts = _mapping(payload.get('consultation_inputs'))
    known = {_name(field) for field, row in facts.items()
             if isinstance(field, str) and _valid_consultation(field, row, facts)}
    known.update(_profile_names(payload.get('profile_view'), agent=agent))
    for answers in _mapping(payload.get('extra_answers')).values():
        for field, value in _mapping(answers).items():
            if isinstance(field, str) and _scalar(field, value):
                known.add(_name(field))
    if agent in ('product', 'policy') and known.intersection({'basic_profile.age', 'basic_profile.birth_date'}):
        known.update({'basic_profile.age', 'basic_profile.birth_date'})
    return {'run_id': payload.get('run_id'), 'plan_revision': payload.get('plan_revision'),
            'scenario_id': payload.get('scenario_id'), 'fields': sorted(known)}


def delivery_manifest(payload, agent):
    # This diagnostic must not turn an otherwise valid dispatch into a failure.
    # A missing manifest is not evidence that a user supplied or omitted a value.
    try:
        return _delivery_manifest(payload, agent)
    except (ValueError, TypeError, KeyError, AttributeError, ArithmeticError):
        return None


def current_manifest(state, task):
    report = _mapping(state.get('workflow_report'))
    item = _mapping(_mapping(report.get('input_availability')).get(task.get('task_id')))
    revision = _mapping(state.get('execution_plan')).get('revision')
    if (not task.get('run_id') or item.get('run_id') != task['run_id']
            or item.get('plan_revision') != revision or item.get('scenario_id') != task.get('scenario_id')):
        return None
    fields = item.get('fields')
    return frozenset(fields) if isinstance(fields, list) and all(isinstance(v, str) for v in fields) else None


def _requires_correction(output, field):
    """Keep genuine schema validation/correction questions. An available value
    does not mean a tool accepted it (e.g. zero for a strictly positive input).
    """
    errors = _mapping(output.get('data')).get('missing_requirements') or []
    validation = {'greater_than', 'greater_than_equal', 'less_than', 'less_than_equal',
                  'int_type', 'int_parsing', 'int_from_float', 'float_type', 'float_parsing',
                  'decimal_type', 'decimal_parsing', 'decimal_max_digits', 'decimal_max_places',
                  'literal_error', 'value_error', 'string_type', 'string_too_short',
                  'string_too_long', 'bool_type', 'bool_parsing', 'date_type', 'date_parsing',
                  'date_from_datetime_parsing', 'finite_number', 'multiple_of', 'enum'}
    return any(isinstance(row, Mapping) and row.get('source') in ('input', 'profile')
               and isinstance(row.get('field'), str) and _name(row['field']) == _name(field)
               and row.get('reason') in validation for row in errors)


def _available_profile_names(state, task):
    """Known authenticated/scenario profile scalars, not arbitrary unscoped facts.

    A value available upstream but missing in AgentInput is a projection/replan
    problem, not grounds to ask the user again. Public common tasks in a branched
    plan must not receive private profile assumptions from an unrelated branch.
    """
    scenario = _mapping(state.get('scenario_state')).get('scenarios') or []
    branch_id = task.get('scenario_id')
    if scenario:
        if branch_id is None:
            return set()
        matches = [b for b in scenario if b.get('id') == branch_id]
        if len(matches) != 1:
            return set()
        overrides = _mapping(matches[0].get('overrides'))
    elif branch_id is not None:
        return set()
    else:
        overrides = {}
    supplied = dict(_mapping(_mapping(state.get('intent')).get('supplied_values')))
    if not scenario:
        supplied.update(reported_profile_values(state.get('consultation_context')))
    overlay = {**supplied, **overrides}
    view = {d: dict(_mapping(state.get(d))) for d in ('basic_profile', 'financial_profile')}
    for field, value in overlay.items():
        path = _profile_path(field)
        if path:
            domain, leaf = path.split('.')
            view[domain][leaf] = value
    return _profile_names(view, agent=task.get('agent'))


def input_state(state, task, field, output, *, scoped_facts=None, scoped_answers=None):
    """Classify a requested scalar; never promote needs_input to completed.

    'delivered' means a field was actually passed; 'available_upstream' means
    planner/projection recovery is needed. Missing/invalid can be asked. A
    manifest is ignored when task/run/revision/scenario no longer match.
    """
    if not isinstance(field, str):
        return 'missing'
    if _requires_correction(output, field):
        return 'invalid'
    name = _name(field)
    manifest = current_manifest(state, task)
    if manifest is not None and name in manifest:
        return 'delivered'
    # Existing resumed results may predate the availability manifest. Only the
    # original task-scoped context projection (not whole user State) is consulted.
    facts = _mapping(scoped_facts)
    if any(isinstance(k, str) and _name(k) == name and _valid_consultation(k, row, facts)
           for k, row in facts.items()):
        return 'available_upstream'
    if any(isinstance(k, str) and _name(k) == name and _scalar(k, v)
           for answers in _mapping(scoped_answers).values()
           for k, v in _mapping(answers).items()):
        return 'available_upstream'
    if _profile_path(field) and name in _available_profile_names(state, task):
        return 'available_upstream'
    return 'missing'


def clarification_origin(result, status):
    """Only a diagnostic label, no new user or graph State fields."""
    report = _mapping(result.get('workflow_report'))
    if report.get('intake_only'):
        return 'clarification_resume'
    if status not in ('waiting_for_user', 'partial'):
        return None
    pending = [q for q in result.get('pending_input') or [] if isinstance(q, Mapping) and q.get('status') == 'pending']
    if not pending:
        if any(isinstance(c, Mapping) and c.get('status') == 'needs_confirmation'
               for key in ('basic_profile_changes', 'financial_profile_changes')
               for c in result.get(key) or []):
            return 'profile_approval'
        return None
    if any(q.get('target') not in ('profile', 'supervisor') for q in pending):
        return 'agent_required_input'
    if any(q.get('target') == 'profile' for q in pending):
        return 'profile_required_input'
    return 'supervisor_required_input'


def normalize_followup_field(field):
    """Profile tools may return either a canonical path or its unique leaf."""
    path = _profile_path(field)
    return path if path and path != 'basic_profile.age' else field


def read_scoped_answer(answers, path):
    """Read the literal field key after the question ID, including dots.

    AgentInput.extra_answers is {question_id: {field: scalar}}, not a nested
    copy of MainState. Keep the existing scope selected by Dispatcher and never
    read from another question, profile or scenario.
    """
    if not isinstance(path, str):
        raise ValueError('invalid answer reference')
    question_id, separator, field = path.partition('.')
    if not question_id or not separator or not field:
        raise ValueError('invalid answer reference')
    row = _mapping(_mapping(answers).get(question_id))
    if field not in row or row[field] is None or type(row[field]) not in (str, int, float, bool):
        raise KeyError('answer unavailable')
    value = row[field]
    if isinstance(value, str) and not value.strip():
        raise ValueError('answer unavailable')
    return value
