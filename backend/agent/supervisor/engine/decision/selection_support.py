"""Request-local evidence and scenario purpose checks (no model or database I/O)."""
from copy import deepcopy
import re

from agent.supervisor.engine.semantic_contracts import ContractError


def contract_error(code, *, stage, field):
    """Machine-readable, value-free diagnostic; retain the existing error code."""
    exc = ContractError(code)
    exc.diagnostic_context = {'stage': stage, 'field': field}
    return exc


def grounded_span(value, source, *, optional=False, stage='decision', field='quote'):
    """Return literal source text, allowing only whitespace-run equivalence.

    Do not delete spaces, normalize numbers, punctuation, case or negation,
    or use similarity. A nonliteral match must resolve to a unique occurrence.
    """
    if isinstance(value, str):
        if optional and not value:
            return ''
        if isinstance(source, str) and value.strip() and len(value) <= 16000:
            if value in source:
                return value
            words = re.split(r'\s+', value.strip())
            pattern = r'\s+'.join(re.escape(w) for w in words)
            matches = list(re.finditer(pattern, source))
            if len(matches) == 1:
                return matches[0].group(0)
    raise contract_error('UNSUPPORTED_USER_QUOTE', stage=stage, field=field)


def normalize_selection_evidence(item, source, *, stage, scope_slots=False):
    """Canonicalize evidence, not summaries. The caller still validates schema."""
    row = deepcopy(item)
    if not isinstance(row, dict):
        return row
    if 'quote' in row:
        row['quote'] = grounded_span(row['quote'], source, stage=stage, field='selection.quote')
    scope = row.get('quote', source) if scope_slots else source
    if 'reference' in row:
        row['reference'] = grounded_span(row['reference'], scope, optional=True, stage=stage, field='selection.reference')
    if isinstance(row.get('constraints'), list):
        for constraint in row['constraints']:
            if isinstance(constraint, dict) and 'quote' in constraint:
                constraint['quote'] = grounded_span(constraint['quote'], scope, stage=stage, field='constraints.quote')
    info = row.get('info')
    if isinstance(info, dict):
        if 'institution_name' in info:
            info['institution_name'] = grounded_span(info['institution_name'], scope, optional=True, stage=stage, field='info.institution_name')
        if isinstance(info.get('targets'), list):
            for target in info['targets']:
                if not isinstance(target, dict):
                    continue
                for key in ('name', 'institution_name'):
                    if key in target:
                        target[key] = grounded_span(target[key], scope, optional=key != 'name', stage=stage, field='info.targets.' + key)
    return row


# Narrow literal grammar, not an intent classifier or product-name dictionary.
# A complete leading product-name phrase (or explicitly quoted product name)
# followed by an explicit amount statement can recover an omitted target.
# The search specialist must still establish whether that exact name exists.
_NAME_CHARS = r'[가-힣A-Za-z0-9 .·()_\-]'
_KIND = r'(?:적금|예금)'
_PRIOR_OR_AMBIGUOUS = re.compile(r'아까|방금|직전|지난번|저번|추천한|추천해\s*준|그\s*상품|그\s*적금|그\s*예금|말고|제외|아니라|정정|또는|혹은|각각|둘\s*다|둘\s*중|중에서|중에')
_GENERIC_WORDS = re.compile(r'^(?:(?:그|이|저|어떤|아무|새로운|새|일반|정기|자유|자유적립식|금리\s*높은|좋은|은행|시중은행)\s*)*(?:적금|예금)$')


def recover_product_calculation(question):
    """Exact, single named target from an unambiguous calculation statement.

    Do not infer institution boundaries or create a name from a type/ordinal.
    Missing or ambiguous input remains unresolved.
    """
    from agent.consultation.amounts import MONEY
    from agent.supervisor.planning.tasks.command_policy import grounded_aspects
    from agent.supervisor.planning.tasks.info_catalog import ASPECTS

    if not isinstance(question, str) or len(question) > 16000 or _PRIOR_OR_AMBIGUOUS.search(question):
        return None
    amount = rf'(?:(?:매달|매월|월)\s*)?{MONEY}'
    pattern = rf'^\s*(?:금융상품\s+|상품\s+)?(?:["“「](?P<quoted>{_NAME_CHARS}{{2,80}})["”」]|(?P<bare>{_NAME_CHARS}{{2,80}}{_KIND}))\s*(?:에|으로|을|를)\s*{amount}'
    m = re.match(pattern, question)
    if not m:
        return None
    name = (m['quoted'] or m['bare']).strip()
    # Unquoted generic descriptions or multiple targets must not become IDs.
    if not m['quoted'] and (' ' not in name or _GENERIC_WORDS.fullmatch(name)
                            or re.match(r'(?:나는|저는|제가|내가|내\s|우리\s|만약|가령|예를\s*들어)\s*', name)):
        return None
    if re.search(r'\s+(?:및|와|과|또는|혹은)\s+|[,/;]|(?:적금|예금)\s*(?:과|와)\s*', name):
        return None
    if _GENERIC_WORDS.fullmatch(name):
        return None
    kinds = ['savings'] if name.endswith('적금') else ['deposit'] if name.endswith('예금') else []
    if not kinds:
        return None
    return {'targets': [{'domain': 'product', 'name': name, 'institution_name': ''}],
            'product_types': kinds, 'aspects': grounded_aspects(question, ASPECTS['product'])}


def preserve_primary_info(first, question):
    """Repair only omitted slots of a single selected named calculation.

    Never choose/change a template or overwrite conflicting supplied targets.
    """
    choices = first.get('selections') or []
    if (first.get('route') != 'template' or len(choices) != 1 or first.get('reference')
            or first.get('excluded_agents') or choices[0].get('reference')):
        return first
    choice = choices[0]
    if choice.get('template_id') != 'product_based_calculation' or choice.get('constraints'):
        return first
    info = choice.get('info')
    if (not isinstance(info, dict) or set(info) != {'targets', 'product_types', 'institution_name', 'aspects', 'requested_limit'}
            or not isinstance(info['targets'], list) or not isinstance(info['product_types'], list)
            or not isinstance(info['aspects'], list) or not isinstance(info['institution_name'], str)):
        return first
    recovery = recover_product_calculation(question)
    if not recovery:
        return first
    # Only fill missing slots; conflicting reported kind/institution is not
    # silently repaired. Keep the literal complete request as evidence.
    if info.get('product_types') and info['product_types'] != recovery['product_types']:
        return first
    if info.get('institution_name') and info['institution_name'] not in recovery['targets'][0]['name']:
        return first
    if info['targets']:
        # Existing target(s) are authoritative only if they match this proven
        # single literal name; never replace a model-supplied conflicting target.
        if len(info['targets']) != 1 or not isinstance(info['targets'][0], dict):
            return first
        target = info['targets'][0]
        composed = ' '.join(x for x in (target.get('institution_name'), target.get('name')) if isinstance(x, str) and x)
        if target.get('domain') != 'product' or recovery['targets'][0]['name'] not in (target.get('name'), composed):
            return first
    else:
        info['targets'] = recovery['targets']
        if info.get('institution_name'):
            info['targets'][0]['institution_name'] = info['institution_name']
    if not info.get('product_types'):
        info['product_types'] = recovery['product_types']
    if not info.get('aspects'):
        info['aspects'] = recovery['aspects']
    choice['quote'] = question
    return first


def core_candidate_kinds(scenario):
    """Read the same server-owned core work registry used by the compiler."""
    from agent.supervisor.planning.scenarios.composition import CORE

    return frozenset(step.template_id.removesuffix('_candidate_search')
                     for branch in CORE.get(scenario, ()) for step in branch.steps
                     if step.template_id.endswith('_candidate_search'))


def core_purpose_view(catalog):
    return {tid: sorted(kinds) for tid in catalog if (kinds := core_candidate_kinds(tid))}


# Only suppress a fully matched replacement clause, not a search request that
# happens to use the same agent. Any residual/additive purpose stays eligible.
_CORE_REPLACEMENT = re.compile(
    r'\s*(?:(?:기존\s*(?:적금|예금|대출)(?:을|를)?\s*)?(?:해지|해약|대환)\s*(?:해서|하고|한\s*뒤|후|하여)\s*)?'
    r'(?:(?:더\s*)?(?:좋은|유리한|나은)|새(?:로운)?|신규|다른)\s*(?P<kind>예금|적금|대출)'
    r'\s*(?:에|으로|을|를)\s*(?:넣을지|옮길지|갈아탈지|전환할지|가입할지|바꿀지|대환할지)'
    r'\s*(?:비교\s*(?:해줘|해주세요|해줄래|해\s*줘|할까))?\s*[.?!。]*\s*'
)


def core_covers_extra(scenario, extra):
    """A conservative proof; false means the additional selector may be needed."""
    if not isinstance(extra, str):
        return False
    m = _CORE_REPLACEMENT.fullmatch(extra)
    if not m:
        return False
    kind = {'예금': 'deposit', '적금': 'savings', '대출': 'loan'}[m['kind']]
    return kind in core_candidate_kinds(scenario)


def compact_template_view(template):
    """Preserve every nonempty semantic discriminator, omit empty containers."""
    return {key: value for key, value in template.selection_view().items()
            if value not in ([], (), {}, '', None)}


def compact_wire_schema(schema):
    """Factor only identical repeated subschemas. JSON Schema semantics stay exact.

    Keep anyOf, template enums, required keys, branch pairing and slot bounds.
    No provider-specific extensions; local $defs/$ref are supported by the API.
    """
    import json

    result = deepcopy(schema)
    item = result['properties']['selections']['items']
    groups = {}
    for variant in item.get('anyOf', [item]):
        props = variant['properties']
        info = props['info']['properties']
        candidates = [(props, 'constraints'), (props, 'memory_policy'),
                      (info, 'product_types'), (info, 'aspects'),
                      (info['targets'], 'items'), (info, 'requested_limit')]
        for parent, key in candidates:
            value = parent.get(key)
            if not isinstance(value, dict):
                continue
            signature = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
            groups.setdefault(signature, []).append((parent, key))
    defs = result.setdefault('$defs', {})
    for signature, places in groups.items():
        if len(places) < 2:
            continue
        name = 'shared_' + str(len(defs))
        while name in defs:
            name += '_'
        ref = {'$ref': '#/$defs/' + name}
        ref_size = len(json.dumps(ref, separators=(',', ':')))
        if (len(places) - 1) * len(signature) <= len(places) * ref_size + len(name) + 16:
            continue
        parent, key = places[0]
        defs[name] = deepcopy(parent[key])
        for parent, key in places:
            parent[key] = deepcopy(ref)
    if not defs:
        result.pop('$defs', None)
    return result
