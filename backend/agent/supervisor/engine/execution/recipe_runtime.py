"""Native template commands, validated before publication.

Standard unbranched recommendations use the existing recipe compiler, not a
second planning LLM. Protected or unrepresentable cases retain native guidance.
"""
from copy import deepcopy
from agent.supervisor.context.continuity.session import (
    CONTEXTUAL_TEMPLATES, TARGET_DOMAINS, context_for_choice,
)


SIMPLE={'saving_recommendation','deposit_allocation'}
POLICY={'policy_eligibility','policy_portfolio'}


def blueprint_facts(choice, selection):
    context = context_for_choice(choice, selection)
    return {'resolved_targets': {'value': deepcopy(context['targets'])},
            'target_reference_status': {'value': context['target_status']},
            'recommend_savings': {'value': context['recommend_savings']}}


def _same_target(expected, actual):
    if expected.get('kind') != actual.get('kind'):
        return False
    if expected['kind'].endswith('_id'):
        domain = expected['kind'].removesuffix('_id')
        e, a = expected.get('id'), actual.get('id')
        return isinstance(e, str) and isinstance(a, str) and e.removeprefix(domain + ':') == a.removeprefix(domain + ':')
    return (expected.get('name') == actual.get('name')
            and (not expected.get('institution_name')
                 or expected['institution_name'] == actual.get('institution_name')))


def validate_recipe_plan(selection, tasks):
    """Validate target and dependency contracts for contextual recipes.

    Mixed plans lack per-template task ownership in the native contract; keep
    existing scoped validation instead of falsely attributing every Fund task.
    This checks dependencies/targets only, not success of specialist execution.
    """
    choices = selection.route.selections
    # Native mixed plans do not identify each task's template owner. If a
    # selected target-dependent follow-up is still ambiguous, do not publish
    # a plan that might silently substitute a different target.
    if len(choices) != 1:
        for c in choices:
            if c.template_id not in TARGET_DOMAINS:
                continue
            ctx = context_for_choice(c, selection)
            domain = 'policy' if c.template_id == 'policy_benefit_projection' else 'product'
            targets = ctx['targets']
            status = ctx['target_status']
            if not any(t.get('kind', '').startswith(domain + '_') for t in targets) and (
                    domain == 'product' or status in {'reference_required', 'ambiguous_prior_identity'}):
                raise ValueError('FOLLOWUP_TARGET_REFERENCE_REQUIRED')
        return
    if choices[0].template_id not in CONTEXTUAL_TEMPLATES:
        return
    choice = choices[0]
    tid = choice.template_id
    context = context_for_choice(choice, selection)
    expected = context['targets']
    status = context['target_status']
    by_id = {t.get('task_id'): t for t in tasks if isinstance(t, dict)}
    if len(by_id) != len(tasks) or None in by_id:
        raise ValueError('FOLLOWUP_INVALID_TASK_IDS')
    def ancestors(t):
        stack = list(t.get('depends_on') or [])
        seen = set()
        while stack:
            key = stack.pop()
            if key in seen or key not in by_id:
                continue
            seen.add(key)
            stack.extend(by_id[key].get('depends_on') or [])
        return [by_id[k] for k in seen]
    def targets_of(t):
        return (t.get('search_spec') or {}).get('targets') or []
    def matches(t, target):
        return any(_same_target(target, a) for a in targets_of(t) if isinstance(a, dict))
    fund = [t for t in tasks if t.get('agent') == 'fund']
    product = [t for t in tasks if t.get('agent') == 'product']
    policy = [t for t in tasks if t.get('agent') == 'policy']
    if tid in TARGET_DOMAINS:
        domain = 'policy' if tid == 'policy_benefit_projection' else 'product'
        main = policy if domain == 'policy' else product
        required = [t for t in expected if t.get('kind', '').startswith(domain + '_')]
        if not required and (domain == 'product' or status in {'reference_required', 'ambiguous_prior_identity'}):
            raise ValueError('FOLLOWUP_TARGET_REFERENCE_REQUIRED')
        if not main:
            raise ValueError('FOLLOWUP_EVIDENCE_TASK_REQUIRED')
        # An explicit name or verified prior ID is not interchangeable with
        # a broad candidate search. Additional unrelated targets are forbidden.
        for t in expected:
            domain_tasks = product if t['kind'].startswith('product_') else policy
            if not any(matches(node, t) for node in domain_tasks):
                raise ValueError('FOLLOWUP_TARGET_MISMATCH')
        for domain_tasks in (product, policy):
            if not domain_tasks:
                continue
            domain_name = domain_tasks[0]['agent']
            scoped = [t for t in expected if t['kind'].startswith(domain_name + '_')]
            if scoped:
                for node in domain_tasks:
                    actual = targets_of(node)
                    if not actual or any(not any(_same_target(e, a) for e in scoped) for a in actual):
                        raise ValueError('FOLLOWUP_TARGET_MISMATCH')
        if tid == 'policy_benefit_projection' and product and not any(
                t.get('kind', '').startswith('product_') for t in expected):
            raise ValueError('FOLLOWUP_UNREQUESTED_PRODUCT_SEARCH')
        if tid == 'product_eligibility' and fund:
            raise ValueError('FOLLOWUP_UNREQUESTED_CALCULATION')
        if tid in {'product_based_calculation', 'policy_benefit_projection'}:
            for node in fund:
                upstream = ancestors(node)
                if not any(t.get('agent') == domain for t in upstream):
                    raise ValueError('FOLLOWUP_EVIDENCE_DEPENDENCY_REQUIRED')
                if tid == 'policy_benefit_projection' and product and not any(t.get('agent') == 'product' for t in upstream):
                    raise ValueError('FOLLOWUP_PRODUCT_DEPENDENCY_REQUIRED')
            # If actual calculations are submitted, every named target must be
            # represented in some Fund task's verified upstream chain.
            if fund and any(not any(matches(u, target) for f in fund for u in ancestors(f)) for target in expected):
                raise ValueError('FOLLOWUP_TARGET_DEPENDENCY_MISSING')
    elif tid == 'savings_capacity_planning':
        if not fund:
            raise ValueError('FOLLOWUP_CAPACITY_CALCULATION_REQUIRED')
        if product and not context['recommend_savings']:
            raise ValueError('FOLLOWUP_UNREQUESTED_PRODUCT_SEARCH')
        for node in product:
            if not any(t.get('agent') == 'fund' for t in ancestors(node)):
                raise ValueError('FOLLOWUP_CAPACITY_DEPENDENCY_REQUIRED')


def build_blueprints(selection, source):
    from agent.supervisor.planning.tasks.compiler import compile_template
    from agent.supervisor.context.requirements import derive, conflicts
    req=selection.request or {}
    rows=(selection.prepared_context or {}).get('resolved',{})
    native=(source.get('consultation_context') or {}).get('facts') or {}
    fields=req.get('required_information',[])+req.get('optional_information',[])
    out=[]
    for choice in selection.route.selections:
        if choice.scenario_branch:
            continue  # Server attaches verified optional work after native validation.
        facts={}
        for r in fields:
            if r['scope']!=choice.scope:continue
            field=r['field']; resolved=rows.get((choice.scope,field))
            # Native common facts can seed only a unique consumer.
            if resolved is None and sum(1 for x in fields if x['field']==field and x['scope']!='authenticated_profile')==1:
                resolved=native.get(field)
            if isinstance(resolved,dict) and resolved.get('value') is not None:
                facts[field]={'value':deepcopy(resolved['value'])}
                from agent.consultation.reference_budget import FIELD, SCOPE, budget_value
                if choice.scope == SCOPE and field == FIELD:
                    quote = ((selection.prepared_context or {}).get('source_quotes') or {}).get((choice.scope, field))
                    if not quote:
                        old = native.get(field) or {}
                        if old.get('source') == 'user_reported' and old.get('value') == resolved['value']:
                            quote = old.get('quote')
                    if budget_value(choice.scope, field, quote) == resolved['value']:
                        facts[field]['quote'] = quote
        try:
            from agent.supervisor.planning.tasks.info_catalog import INFO, verify_info
            if choice.template_id in INFO:
                verified=verify_info(choice.quote, {'template_id':choice.template_id, **(choice.info or {})})
                if verified is None: continue
                facts=verified[1]
            if choice.template_id in CONTEXTUAL_TEMPLATES:
                facts.update(blueprint_facts(choice, selection))
            derive(facts,choice.template_id,choice.quote)
            if conflicts(facts,choice.template_id):continue
            draft=compile_template(choice.template_id,choice.quote,facts)
            out.append({'template_id':choice.template_id,'scope':choice.scope,
                        'node_commands':draft.get('node_commands',[]),'waves':draft.get('waves',[]),
                        'checks':draft.get('checks',[]),'scenario_state':draft.get('scenario_state'),
                        'scenario_execution_policy':draft.get('scenario_execution_policy','native_validated'),
                        'execution_blocker':draft.get('execution_blocker'),
                        'branch_template_ids':draft.get('branch_template_ids',{}),
                        'scenario_composition':draft.get('scenario_composition'),
                        'branch_work_manifest':draft.get('branch_work_manifest',{}),
                        'conditional_tasks':draft.get('conditional_tasks',{}),
                        'advice_flow':draft.get('advice_flow')})
        except (ValueError,TypeError,KeyError):continue
    return out


def build_direct_decision(selection, source, question):
    from agent.supervisor.engine.nodes.template_gate import direct_decision, _validated_plan
    from agent.supervisor.engine.contracts import validate_decision, validate_questions
    ids=[c.template_id for c in selection.route.selections]
    if (selection.route.reference or any(c.reference for c in selection.route.selections)
            or selection.scope_collision or source.get('execution_plan') or source.get('scenario_state')
            or any(q.get('status')=='pending' for q in source.get('pending_input') or [])
            or (source.get('intent') or {}).get('profile_update_status') in {'pending','waiting'}
            or any(c['strength']=='excluded' for s in selection.route.selections for c in s.constraints)):
        return None
    # Exactly one monetary scope, optionally paired with a policy search. Two
    # different monetary scopes cannot use the existing common Dispatcher input.
    single=len(ids)==1 and ids[0] in SIMPLE|POLICY
    combined=len(ids)==2 and len(set(ids)&SIMPLE)==1 and len(set(ids)&POLICY)==1
    if not (single or combined):return None
    ctx=selection.prepared_context
    if ctx is not None:
        questions=(selection.resolved_guidance or {}).get('pending_questions',[])
        if questions:
            d={'kind':'ask_user','reason':'통합 Profile의 필수 정보 확인',
               'intent':{'purpose':question,'operation':'new','analysis_mode':'candidate_compare','supplied_values':{}},
               'pending_input':validate_questions(questions)}
            validate_decision(d);return d
        required={(r['scope'],r['field']) for r in selection.request['required_information']}
        if any(k not in ctx['resolved'] for k in required):return None
        if ctx['status']=='context_unavailable' and required:return None
    if combined:
        # Reuse the established combined recipe; its search and Fund tasks are
        # independent of the policy result. Only one monetary fact namespace.
        # The original recipe distinguishes savings/deposit from the question.
        target=next(x for x in ids if x in SIMPLE)
        if ('예금' in question and '적금' in question) or (target=='deposit_allocation' and '예금' not in question) or (target=='saving_recommendation' and '예금' in question):return None
        tid='product_policy_combination'
    else:
        tid=ids[0]
        if tid=='policy_portfolio':tid='policy_eligibility'
        # Explicit direct promotion of a fresh single task is grounded by the
        # native intake facts and the semantic selection; no extra LLM planner.
        if tid in SIMPLE:
            kind=(source.get('consultation_context') or {}).get('guided_kind')
            expected='savings' if tid=='saving_recommendation' else 'deposit'
            if kind and kind!=expected:return None
            if ctx is None and kind!=expected:return None
            if ('예금' in question and '적금' in question):return None
    d=direct_decision(tid,question,source,simple_proven=True)
    if not d:return None
    if d['kind']=='ask_user' and ctx is not None:
        # The new Profile service owns questioning; never re-ask after decline,
        # service failure, or an already resolved value.
        return None
    if d['kind']!='submit_plan':return d
    excluded={x['agent'] for x in selection.route.excluded_agents}
    tasks=d['execution_plan']['tasks']
    if any(t['agent'] in excluded for t in tasks):return None
    for task in tasks:
        choices=[s for s in selection.route.selections if (task['agent']=='policy')==(s.template_id in POLICY)]
        if len(choices)!=1:return None
        choice=choices[0]
        # Preserve verbatim constraints without dictating search implementation.
        quotes=list(dict.fromkeys([choice.quote,*[c['quote'] for c in choice.constraints]]))
        task['objective']+=' 사용자 요청 범위(원문): '+' / '.join(quotes)+'. 이 요청 범위만 수행하며 검색 및 계산 구현은 담당 Agent에 위임.'
    return _validated_plan(d)
