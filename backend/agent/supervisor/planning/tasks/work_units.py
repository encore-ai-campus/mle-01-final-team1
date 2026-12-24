"""Reusable leaf work units for normal and scenario recipes.

These functions retain native Builder task shapes, and do not choose search
terms, call agents, or introduce new state fields.
"""


def candidate_search(builder, task_id, kind, *, term=None, limit=3, sid=None,
                     objective=None, deps=(), term_op='eq'):
    return builder.product(task_id, kind, term, limit, sid, objective=objective, deps=deps, term_op=term_op)


def policy_search(builder, task_id, question, *, limit=3, sid=None, objective=None):
    return builder.policy(task_id, question, sid, limit, objective=objective)


def projection(builder, task_id, objective, *, deps=(), sid=None, source=None):
    return builder.fund(task_id, objective, deps, sid, source=source)


def contract_terms(builder, task_id, name, *, sid=None, loan=False):
    return builder.contract_fact(task_id, name, sid, loan=loan)
