"""Server-owned metadata for the existing memory_candidates channel.

This is not a persistence command. No DB, model call, profile write or new
MainState channel is introduced. A missing reality classification fails closed.
"""
from dataclasses import replace
from copy import deepcopy

from agent.consultation.clarification import actual_text
from agent.supervisor.services.memory import latest_user_text
from agent.supervisor.planning.tasks.registry import REGISTRY, INFO, LOOKUPS, CALCULATIONS

RECOMMENDATION = frozenset({
    'saving_recommendation', 'deposit_allocation', 'product_eligibility',
    'loan_eligibility', 'policy_eligibility', 'policy_portfolio',
    'product_policy_combination', 'maintain_and_add',
})
PLANNING = frozenset({
    'savings_capacity_planning', 'product_based_calculation',
    'policy_benefit_projection',
})
KINDS = frozenset({'recommendation', 'financial_planning', 'information_lookup', 'general', 'unknown'})
FIELDS = frozenset({'consultation_kind', 'consultation_purpose', 'is_hypothetical'})


def consultation_kind(template_ids):
    """Classify from registered intents, not agent names or raw keywords."""
    ids = set(template_ids)
    if not ids or not ids <= REGISTRY.keys():
        return 'unknown'
    if ids & {'custom', 'profile_update', 'context_correction'}:
        return 'unknown'
    # A financial strategy/roadmap is the primary purpose, even with optional
    # public lookup or recommendation work. User-specified arithmetic is not
    # a personal strategy just because fixed_rate_comparison has branches.
    if any(t not in CALCULATIONS and REGISTRY[t].mode in {'strategy_compare', 'roadmap'}
           for t in ids) or ids & PLANNING:
        return 'financial_planning'
    if ids & RECOMMENDATION:
        return 'recommendation'
    if ids <= set(INFO) | set(LOOKUPS) | {'public_rate'}:
        return 'information_lookup'
    if ids <= set(CALCULATIONS) | {'general'}:
        return 'general'
    return 'unknown'


def valid_candidate(row):
    return (isinstance(row, dict) and set(row) == FIELDS
            and isinstance(row['consultation_kind'], str)
            and row['consultation_kind'] in KINDS
            and isinstance(row['consultation_purpose'], str)
            and 0 < len(row['consultation_purpose'].strip()) <= 1200
            and type(row['is_hypothetical']) is bool)


def candidates(source, patch, selection, next_node):
    """Only a validated semantic selection can introduce a new save candidate.

    Replanning within one graph turn keeps that turn's candidate. A new turn,
    unresolved question, protected legacy path or unclassified input must not
    inherit a previous consultation's save eligibility. A restored Profile
    route can reuse its classification for structured clarification replies;
    a free-form reply may change the reality/consent and is not saved blindly.
    """
    if next_node not in {'plan_validator', 'final_advice'}:
        return []
    if selection is None:
        previous = source.get('memory_candidates')
        if (source.get('phase') in {'executing', 'composing'}
                and isinstance(previous, list) and len(previous) == 1
                and valid_candidate(previous[0])):
            return deepcopy(previous)
        return []
    route = selection.route
    request = selection.request or {}
    query = request.get('user_query')
    latest = latest_user_text(source)
    if (route.kind != 'template' or route.consultation_reality not in {'actual', 'hypothetical'}
            or route.memory_opt_out or route.memory_storage_opt_out
            or not isinstance(query, str) or not query
            or not isinstance(route.reality_quote, str) or not route.reality_quote.strip()
            or route.reality_quote not in query):
        return []
    if latest != query:
        if (source.get('phase') != 'waiting_for_user' or actual_text(latest)
                or not latest or not source.get('pending_input')
                or any(q.get('status') != 'resolved' or not q.get('answers')
                       for q in source['pending_input'])):
            return []
    intent = patch.get('intent') or source.get('intent') or {}
    purpose = intent.get('purpose') if isinstance(intent, dict) else None
    row = {'consultation_kind': consultation_kind(c.template_id for c in route.selections),
           'consultation_purpose': purpose.strip() if isinstance(purpose, str) else purpose,
           'is_hypothetical': route.consultation_reality == 'hypothetical'}
    return [row] if valid_candidate(row) else []


def attach_memory_candidates(outcome, source, selection):
    """Publish only at the trusted Supervisor return boundary, after validators.

    The internal LLM/node State allowlist stays closed to memory_candidates.
    Empty output clears an old candidate but does not add noise to legacy tests.
    """
    rows = candidates(source, outcome.update, selection, outcome.next_node)
    if rows or source.get('memory_candidates'):
        return replace(outcome, update={**outcome.update, 'memory_candidates': rows})
    return outcome
