"""Bind requested long-term recommendations to a locked, current catalog plan.

This layer consumes the authenticated Profile response only. A retrieved memory
is an identity, never a current contract, rate, entitlement or reusable result.
No model call and no database access occur here.
"""
from copy import deepcopy
from dataclasses import replace
import re

from agent.supervisor.context.continuity.historical import (
    compact, has_historical_reference, latest_strategy, validate_reference_targets,
)
from agent.supervisor.engine.semantic_contracts import ContractError, Selection

LOOKUP_DOMAINS = {
    'product_lookup': {'product'}, 'product_facts_lookup': {'product'},
    'policy_lookup': {'policy'}, 'policy_facts_lookup': {'policy'},
    'info_compare': {'product', 'policy'},
    'product_eligibility': {'product'}, 'product_based_calculation': {'product'},
    'policy_eligibility': {'policy'}, 'policy_portfolio': {'policy'},
    'policy_benefit_projection': {'policy', 'product'},
    'saving_recommendation': {'product'}, 'deposit_allocation': {'product'},
    'product_search': {'product'}, 'policy_search': {'policy'},
    'loan_eligibility': {'product'},
}
CONTEXTUAL = {'product_eligibility', 'product_based_calculation', 'policy_benefit_projection'}
DISCOVERY = {'saving_recommendation', 'deposit_allocation', 'product_search', 'policy_search',
             'policy_eligibility', 'policy_portfolio', 'loan_eligibility'}
DIRECT = set(LOOKUP_DOMAINS) - DISCOVERY - CONTEXTUAL
CATEGORY_BY_TEMPLATE = {'saving_recommendation': 'savings', 'deposit_allocation': 'deposit',
                        'loan_eligibility': 'loan'}


def promote_recall(route, question):
    """Recover a legacy resolve_reference response only for pure generic recall.

    A known purpose must otherwise be selected by the Decision Model before
    Profile; never reclassify a complex question from memory content.
    """
    if route.kind != 'resolve_reference' or route.memory_opt_out or not route.reference:
        return route
    q = compact(question).rstrip('?!.,')
    ref = compact(route.reference).rstrip('?!.,')
    if not has_historical_reference(question) or ref not in q:
        return route
    if not any(q == ref + suffix for suffix in ('', '알려줘', '다시알려줘', '뭐였지', '다시보여줘', '보여줘')):
        return route
    strategy = latest_strategy(route.reference)
    if not strategy:
        return route
    tid = 'policy_lookup' if strategy['recommendation_category'] == 'youth_policy' else 'product_lookup'
    choice = Selection(tid, question, '과거 추천 대상의 최신 공개 정보 재조회',
                       reference=route.reference, memory_policy='required')
    return replace(route, kind='template', selections=(choice,), ambiguity='')


def required_specs(selection):
    return [m for m in (selection.request or {}).get('memory', {}).get('scopes', [])
            if m['policy'] == 'required' and m.get('reference')]


def _current_comparison(quote):
    return bool(re.search(r'비교|대비|보다', quote) and re.search(r'새(?:로|로운)?|신규|다른|현재|지금|요즘', quote))


def new_discovery(choice):
    return choice.template_id in DISCOVERY and _current_comparison(choice.quote)


def historical_targets(selection):
    """None means no required history. Empty/unsupported means safe clarification."""
    specs = required_specs(selection)
    if not specs:
        return None
    ctx = selection.prepared_context
    if ctx is None or selection.route.memory_opt_out or selection.scenario_template:
        return {}
    choices = {c.scope: c for c in selection.route.selections}
    result = {}
    for spec in specs:
        choice = choices.get(spec['scope'])
        row = ctx['memory'].get(spec['scope'])
        if choice is None or choice.scenario_branch or choice.template_id not in LOOKUP_DOMAINS or not row:
            return {}
        # Old Profile installations are compatible, but a summary alone cannot
        # authorize a lookup. Never silently substitute broad recommendations.
        validate_reference_targets(row, spec)
        targets = row.get('reference_targets') or []
        domains = LOOKUP_DOMAINS[choice.template_id]
        if not targets or any(t['agent'] not in domains for t in targets):
            return {}
        expected = CATEGORY_BY_TEMPLATE.get(choice.template_id)
        if expected and any(t['category'] != expected for t in targets):
            return {}
        # Do not silently choose one of several remembered candidates when the
        # calculation/eligibility request identifies a single unnamed target.
        if (choice.template_id in CONTEXTUAL | {'policy_eligibility', 'loan_eligibility'}
                and len(targets) > 1 and not new_discovery(choice)
                and not re.search(r'각각|모두|전부|후보들|상품들|정책들', choice.quote)):
            return {}
        if choice.template_id in DISCOVERY and not new_discovery(choice) and choice.template_id not in {
            'policy_eligibility', 'policy_portfolio', 'loan_eligibility'}:
            return {}
        if choice.template_id == 'policy_benefit_projection' and not any(t['agent'] == 'policy' for t in targets):
            # Product-only historical reference is safe only when the current
            # question also names the policy, not an unspecified past subsidy.
            from agent.supervisor.context.continuity.session import explicit_targets
            if not any(t['kind'] == 'policy_name' for t in explicit_targets(choice)):
                return {}
        if (choice.template_id == 'info_compare' and len(targets) == 1):
            if not any(compact(r['name']) not in {compact(t['name']) for t in targets} for r in named_targets(choice)):
                return {}
        result[choice.scope] = deepcopy(targets)
    return result


def named_targets(choice):
    """Ground current names exactly; do not treat a remembered name as a quote."""
    from agent.supervisor.context.continuity.session import _literal
    allowed = LOOKUP_DOMAINS.get(choice.template_id, set())
    rows = []
    for item in (choice.info or {}).get('targets', []):
        if not isinstance(item, dict):
            continue
        domain, name = item.get('domain'), item.get('name')
        if domain not in allowed or not _literal(name, choice.quote):
            continue
        row = {'kind': domain + '_name', 'name': name.strip()}
        institution = item.get('institution_name')
        if institution:
            if domain != 'product' or not _literal(institution, choice.quote):
                continue
            row['institution_name'] = institution.strip()
        if row not in rows:
            rows.append(row)
    return rows


def target_specs(targets):
    return [{'kind': t['agent'] + '_id', 'id': t['candidate_id']} for t in targets]


def contextual_history(choice, targets):
    """Reuse the original targeted Fund/eligibility recipes and their validator."""
    from agent.supervisor.context.continuity.session import explicit_targets
    rows = target_specs(targets)
    # A current explicitly named other target is allowed only on the policy +
    # product combination, or an explicitly comparative calculation. Avoid
    # reading the old named product again under a duplicate name target.
    names = {compact(t['name']) for t in targets}
    for row in explicit_targets(choice):
        if compact(row['name']) in names:
            continue
        if choice.template_id == 'policy_benefit_projection' or '비교' in choice.quote:
            rows.append(row)
        else:
            raise ContractError('HISTORICAL_EXPLICIT_TARGET_CONFLICT')
    return {'targets': rows, 'target_status': 'verified_historical_identity', 'recommend_savings': False}


def history_tasks(choice, targets, *, include_named=False, used_ids=()):
    """Public fact lookup uses stable IDs and explicit requested fields only.

    Search specs include exact IDs and fields, allowing the existing
    search engine to bypass its planning model for ID-only tasks. No memory summary is interpolated in a query.
    """
    from agent.supervisor.planning.tasks.commands import PRODUCT_FIELDS, POLICY_FIELDS
    from agent.supervisor.planning.tasks.info_catalog import ASPECTS
    from agent.supervisor.planning.tasks.command_policy import grounded_aspects, POLICY_ELIGIBILITY_FIELDS
    rows = target_specs(targets)
    names = {(t['agent'], compact(t['name'])) for t in targets}
    if include_named:
        for r in named_targets(choice):
            if (r['kind'].removesuffix('_name'), compact(r['name'])) not in names and r not in rows:
                rows.append(r)
    tasks = []
    for domain, defaults in (('product', PRODUCT_FIELDS), ('policy', POLICY_FIELDS)):
        selected = [t for t in rows if t['kind'].startswith(domain + '_')]
        if not selected:
            continue
        aspects = grounded_aspects(choice.quote, (choice.info or {}).get('aspects') or [])
        requested = [field for aspect in aspects for field in ASPECTS[domain].get(aspect, ())]
        identities = ['product_name', 'institution_name'] if domain == 'product' else ['policy_name']
        eligibility = choice.template_id in {'policy_eligibility', 'policy_portfolio', 'loan_eligibility'}
        if eligibility:
            required = list(POLICY_ELIGIBILITY_FIELDS) if domain == 'policy' else list(defaults)
            fields = identities + required + requested
        elif requested:
            fields = identities + requested
        else:
            # A general recall needs a compact public summary, not all contract
            # facts. Exact ID lookups remain executable without a search LLM.
            fields = identities + (['rate_options', 'eligible_member', 'special_condition'] if domain == 'product'
                                   else ['benefits', 'eligibility_conditions', 'application_status', 'application_period', 'application_method', 'application_url'])
        # Keep current named references separate from historic exact ID work;
        # the name interpretation planner cannot change the historical IDs.
        id_rows = [t for t in selected if t['kind'].endswith('_id')]
        name_rows = [t for t in selected if t['kind'].endswith('_name')]
        for suffix, group in (('past', id_rows), ('current', name_rows)):
            if not group:
                continue
            key = f'historical__{choice.template_id}__{domain}__{suffix}'
            if key in used_ids:
                raise ContractError('HISTORICAL_TASK_COLLISION')
            task = {'task_id': key, 'agent': domain, 'scenario_id': None, 'depends_on': [],
                'objective': ('과거 추천 기록으로 식별한 대상의 현재 공개 정보 재조회. '
                              '기억은 식별에만 사용하고 과거 금리·자격·지원금·계약 여부를 재사용하지 않음. '
                              '현재 조회 실패는 과거 추천의 현재 유효성을 보장하지 않음. '
                              '현행 가입·신청 조건과 확인 가능한 개인 조건을 구분. 사용자 요청: ' + choice.quote),
                'search_spec': {'mode': 'facts', 'targets': group,
                                'fact_fields': list(dict.fromkeys(fields))}}
            tasks.append(task)
    return tasks


def prepare_bindings(selection):
    history = historical_targets(selection)
    if not history:
        return history
    for choice in selection.route.selections:
        targets = history.get(choice.scope)
        if targets and choice.template_id in CONTEXTUAL:
            if selection.template_context is None:
                selection.template_context = {}
            selection.template_context[choice.scope] = contextual_history(choice, targets)
    return history
