"""Consultation inputs owned by one of several independent selected templates.

``consultation_context['facts']`` has a single slot per field, so two selected
templates cannot both keep a ``term_months`` there. When independent templates
are combined, the server stores each template's verified inputs here instead,
and binds every published task to exactly one of them.

Only the Supervisor writes this record. Readers below never fall back to the
common facts: a task without a binding receives no financial input at all.
"""
from __future__ import annotations

from copy import deepcopy

KEY = 'template_inputs_v1'


def record_for(context):
    record = (context or {}).get(KEY)
    return record if isinstance(record, dict) and record.get('version') == 1 else None


def bound_scope(context, task):
    """The owning template. Expanded candidate work inherits its search task's."""
    tasks = (record_for(context) or {}).get('tasks') or {}
    return tasks.get(task.get('task_id')) or tasks.get(task.get('candidate_source_task_id'))


def bound_facts(context, task):
    """This task's inputs, or None when the consultation has a single scope."""
    record = record_for(context)
    if record is None:
        return None
    from agent.consultation.requirements import _profile_path
    # A stated age or region describes the person and is valid for every scope.
    facts = {field: row for field, row in (context.get('facts') or {}).items()
             if (_profile_path(field) or '').startswith('basic_profile.')}
    scope = bound_scope(context, task)
    if scope is not None:
        facts.update(record['scopes'][scope]['facts'])
    return deepcopy(facts)


def bound_quotes(context, task):
    """The user's own words for this scope, then any later scoped answers."""
    scope = bound_scope(context, task)
    if scope is None:
        return None
    entry = record_for(context)['scopes'][scope]
    later = [row['quote'] for row in entry['facts'].values()
             if row.get('quote') and row['quote'] not in entry['quote']]
    return list(dict.fromkeys([entry['quote'], *later]))


def question_scopes(context):
    """Question IDs whose field exists in more than one scope -> owning scope."""
    return (record_for(context) or {}).get('questions') or {}
