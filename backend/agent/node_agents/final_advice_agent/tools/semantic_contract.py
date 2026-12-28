"""Server-owned, evidence-bound meaning plan.

A contract selects conclusions, conditions and interpretation from an accepted
calculation and its authoritative template binding. It is not a financial
calculator, a classifier or an optimizer. The model cannot remove its clauses.
Output Guard recompiles it from the same state, not model-provided metadata.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation
import re

from .section_presentation import DisplayBlock, compact_calculations, distinguish_headings
from .semantic_rules import (RULES, TEMPLATE_MEANINGS, TEMPLATE_PRIORITIES,
                             TEMPLATE_CONDITIONS, QUESTION_TERMS)
from .input_conditions import _FIELDS, input_catalog, calculation_families, shared_input_groups
from .metric_display import label_for, metric_relevance
from .source_text import safe_source_text
from .calculation_inputs import iter_fields, path_text
from .semantic_delivery import DeliveryLedger, ProseUnit, compact_reference_clauses
from .native_relations import CODE_PREFIX, relation_for_scope
from .goal_targets import attach_goal_context, goal_label
from .result_owners import owner_of, product_name

VERSION = 'final_advice.semantic_contract.v2'


@dataclass(frozen=True)
class Clause:
    code: str
    role: str
    text: str
    refs: tuple = ()
    # A result that is already explicitly narrated need not be narrated again.
    result_refs: tuple = ()
    evidence_mode: str = 'result'
    # (calculation scope, exact native input path) pairs; no raw input dump.
    input_proofs: tuple = ()


@dataclass(frozen=True)
class Block:
    scope: tuple
    title: str
    template_id: str | None
    tool: str
    clauses: tuple
    primary: tuple
    # For common rows this is the full set of original scenario M refs.
    common: bool = False


@dataclass(frozen=True)
class Contract:
    blocks: tuple = ()
    common_refs: tuple = ()
    primary: tuple = ()


def unique(values):
    return tuple(dict.fromkeys(values))


def token(key):
    return '[[' + key + ']]'


def decimal(value):
    if type(value) not in (int, float, str):
        return None
    if isinstance(value, str) and not re.fullmatch(r'-?\d{1,16}(?:\.\d{1,12})?', value):
        return None
    try:
        d = Decimal(str(value))
    except InvalidOperation:
        return None
    return d if d.is_finite() and abs(d) <= Decimal('1e16') else None


def metric_scope(item):
    p = item['payload']
    return (p.get('source_task_id'), p.get('source_run_id'),
            item.get('internal', {}).get('alias'), p.get('scenario_id'))


def verified_inputs(resolved, item):
    """Read exactly the accepted Fund evidence record backing this M reference."""
    p, internal = item['payload'], item['internal']
    tid, run, alias, sid = metric_scope(item)
    out = resolved.accepted.get(tid)
    tool = internal.get('tool') or ('allocate_goal_budget' if goal_label(item) else None)
    if (not isinstance(out, dict) or out.get('run_id') != run or out.get('scenario_id') != sid
            or not alias or not tool):
        return None
    data = out.get('data')
    if not isinstance(data, dict):
        return None
    evidence = data.get('calculation_evidence')
    record = evidence.get(p.get('evidence_ref')) if isinstance(evidence, dict) else None
    if (not isinstance(record, dict) or record.get('result_alias') != alias
            or record.get('tool') != tool or not isinstance(record.get('inputs'), dict)):
        return None
    return record['inputs']


def template_binding(resolved, scope):
    tid, _, _, sid = scope
    matches = set()
    for branch in getattr(resolved, 'advice_hierarchy', {}).get('branches', []):
        if branch.get('scenario_id') != sid:
            continue
        for e in branch.get('evaluations', []):
            if (e.get('binding') in ('direct_stage', 'explicit') and tid in e.get('task_ids', [])
                    and e.get('template_id')):
                matches.add(e['template_id'])
    return next(iter(matches)) if len(matches) == 1 else None


HEADING = '계산 결과와 해석'


def _strategy_name(resolved, sid):
    label = next((s.get('label') for s in resolved.scenarios if s.get('id') == sid), None)
    if safe_source_text(label) and len(label) <= 120 and not any(c in label for c in '\n\r\t'):
        return label
    # No raw identifier or arbitrary untrusted label in user-facing prose.
    index = next((i for i, s in enumerate(resolved.scenarios) if s.get('id') == sid), -1)
    return ('첫 번째', '두 번째', '세 번째')[index] + ' 전략' if 0 <= index < 3 else None


def _label(resolved, sid, product=None):
    """The heading states every owner: the strategy, then the product it used."""
    strategy = None if sid is None else _strategy_name(resolved, sid)
    if sid is not None and strategy is None:
        return ' · '.join([*([product] if product else []), '전략별 ' + HEADING])
    return ' · '.join([part for part in (strategy, product) if part] + [HEADING])


def _condition_keys(resolved, scope):
    tid, run, alias, sid = scope
    by_path = defaultdict(list)
    for key, item in input_catalog(resolved).items():
        c = item['context']
        if (c.get('source') == 'calculation_input' and c.get('source_task_id') == tid
                and c.get('source_run_id') == run and c.get('calculation_alias') == alias
                and c.get('scenario_id') == sid and c.get('source_path')):
            by_path[c['source_path']].append(key)
    return {path: values[0] for path, values in by_path.items() if len(values) == 1}


def _input_proofs(tool, inputs):
    result = defaultdict(list)
    for value in iter_fields(tool, inputs, _FIELDS):
        result[value.field].append(value)
    return result


def _conditions(resolved, scope, fields, proofs):
    keys = _condition_keys(resolved, scope)
    out = []
    for field in unique(fields):
        for value in proofs.get(field, ()):
            path = path_text(value.path)
            key = keys.get(path)
            if key is None:
                continue
            out.append(Clause('input:' + path, 'condition', '', (key,),
                              evidence_mode='observed', input_proofs=((scope, path),)))
    return out


def _meaning_clause(meaning, by_name, primary, scope, proofs, condition_keys):
    """Activate a factual statement only with actual named, typed evidence."""
    present = [by_name[name] for name in meaning.outputs if name in by_name]
    if meaning.outputs and not present:
        return None
    if any(name not in by_name for name in meaning.all_outputs):
        return None
    if any(not proofs.get(name) for name in meaning.inputs):
        return None
    anchors = unique((*present, *(by_name[name] for name in meaning.all_outputs))) or primary[:1]
    if not anchors:
        return None
    # Proofs come from the very same accepted evidence record, not a scenario
    # name, a planned condition, another alias, or a question quotation.
    paths = unique(path_text(v.path) for name in meaning.inputs for v in proofs[name])
    if meaning.evidence_mode == 'observed' and not (paths or meaning.all_outputs):
        return None
    refs = unique((*anchors, *(condition_keys[path] for path in paths if path in condition_keys)))
    return Clause(meaning.code, meaning.role, meaning.text, refs,
                  evidence_mode=meaning.evidence_mode, input_proofs=tuple((scope, path) for path in paths))


def _relevance(name, question):
    compact = re.sub(r'\s+', '', question or '')
    return max(metric_relevance(name, question),
               max((len(term) for term in QUESTION_TERMS.get(name, ()) if term in compact), default=0))


def _conventions(inputs, scope, anchor):
    """Only express native input enums or an explicitly zero numeric rate."""
    parts = []
    interest = {'simple': '단리', 'compound': '복리'}.get(inputs.get('interest_type'))
    if interest:
        parts.append(interest)
    timing = {'end': '월말 납입', 'begin': '월초 납입', 'start': '월초 납입'}.get(inputs.get('contribution_timing'))
    if timing:
        parts.append(timing)
    method = {'equal_principal': '원금균등 상환', 'equal_payment': '원리금균등 상환',
              'bullet': '만기일시상환'}.get(inputs.get('repayment_method', inputs.get('loan_repayment_method')))
    if method:
        parts.append(method)
    rates = [decimal(inputs[k]) for k in ('annual_rate_pct', 'loan_annual_rate_pct') if k in inputs]
    if rates and all(rate == 0 for rate in rates):
        parts.append('무이자 가정')
    if inputs.get('rate_kind') == 'fixed':
        parts.append('고정금리 가정')
    proof_names = tuple(name for name in ('interest_type', 'contribution_timing', 'repayment_method',
                       'loan_repayment_method', 'annual_rate_pct', 'loan_annual_rate_pct', 'rate_kind')
                        if name in inputs and inputs[name] is not None)
    return Clause('conventions', 'condition', '계산 방식은 ' + ', '.join(parts) + '입니다.',
                  (anchor,), evidence_mode='observed', input_proofs=tuple((scope, name) for name in proof_names)) if parts else None


def _tied_groups(resolved, comparison):
    """Find only already-authorized, exactly equal comparison rows.

    Equal values across unrelated tools or unverified branches are NOT ties.
    Retain every M and D payload through existing comparison/section fields.
    """
    if not comparison or comparison.get('kind') != 'scenario' or comparison.get('status') != 'comparable_metrics':
        return []
    result = []
    ids = [s['id'] for s in resolved.scenarios]
    for row in comparison.get('rows', []):
        cells, ds = row.get('cells', []), row.get('differences', [])
        if len(ids) < 2 or [c.get('scenario_id') for c in cells] != ids or len(ds) != len(ids) - 1:
            continue
        if any(decimal(d.get('value')) != 0 for d in ds):
            continue
        vals = [decimal(c['metric'].get('value')) for c in cells]
        if any(v is None for v in vals) or len(set(vals)) != 1:
            continue
        keys = []
        for cell in cells:
            matches = [k for k, i in resolved.items.items() if i['kind'] == 'M' and i['payload'] == cell['metric']]
            if len(matches) != 1:
                break
            keys.append(matches[0])
        if len(keys) == len(ids):
            result.append(tuple(keys))
    return result


def _difference_primary(resolved, comparison, preferred):
    """Select an approved nonzero D relevant to the chosen result; no new math."""
    if not comparison or comparison.get('kind') != 'scenario' or comparison.get('status') != 'comparable_metrics':
        return ()
    names = {resolved.items[key]['payload'].get('name') for key in preferred if resolved.items[key]['kind'] == 'M'}
    matches = []
    for key, item in resolved.items.items():
        if (item['kind'] == 'D' and item['context'].get('name') in names
                and decimal(item['payload'].get('value')) not in (None, Decimal(0))):
            matches.append(key)
    order = {name: index for index, name in enumerate(dict.fromkeys(resolved.items[k]['payload']['name']
             for k in preferred if resolved.items[k]['kind'] == 'M'))}
    matches.sort(key=lambda k: (-_relevance(resolved.items[k]['context']['name'], resolved.question),
                                order.get(resolved.items[k]['context']['name'], len(order))))
    return tuple(matches[:2])


def _fact_blocks(resolved, state):
    """Exact requested scalar facts only; retain native option selection."""
    if resolved.info_template not in ('product_facts_lookup', 'policy_facts_lookup', 'info_compare') or not isinstance(state, dict):
        return []
    plan = state.get('execution_plan') or {}
    result = []
    for task in plan.get('tasks', []):
        if not isinstance(task, dict):
            continue
        tid = task.get('task_id')
        source = resolved.accepted.get(tid)
        if not source or source.get('run_id') != task.get('run_id'):
            continue
        spec = task.get('search_spec') or {}
        fields = spec.get('fact_fields')
        if spec.get('mode') != 'facts' or not isinstance(fields, list) or not fields:
            continue
        by_target = defaultdict(list)
        for key, item in resolved.items.items():
            p = item['payload']
            if (item['kind'] != 'F' or p.get('source_task_id') != tid
                    or p.get('source_run_id') != source['run_id']
                    or p.get('field') not in fields or p.get('status') != 'verified'
                    or 'rate_option' in item['internal']):
                continue
            value = item['internal'].get('value')
            if not (type(value) in (int, float, bool) or (safe_source_text(value) and len(value) <= 1200)):
                continue
            target = item['context'].get('target_name')
            by_target[target if isinstance(target, str) else ''].append(key)
        for keys in by_target.values():
            scope = metric_scope(resolved.items[keys[0]])
            clauses = tuple(Clause('fact:' + key, 'conclusion', token(key), (key,), (key,)) for key in keys)
            result.append(Block(scope, '요청한 조회 정보', resolved.info_template, 'exact_lookup', clauses, tuple(keys)))
    return result


def compile_contract(resolved, comparison, state=None):
    if resolved.general:
        return Contract()
    attach_goal_context(resolved)
    grouped = defaultdict(list)
    def native_tool(item):
        return item['internal'].get('tool') or ('allocate_goal_budget' if goal_label(item) else None)
    for key, item in resolved.items.items():
        if item['kind'] != 'M' or item['payload'].get('candidate_id') or native_tool(item) not in RULES:
            continue
        # The accepted evidence record is mandatory even for generic semantics.
        if verified_inputs(resolved, item) is not None:
            grouped[metric_scope(item)].append(key)
    from .delivery_policy import requested_metric_plan
    request_plan = requested_metric_plan(resolved, grouped, native_tool, RULES)
    blocks, all_primary = [], []
    # One product needs no repeated name; parallel candidates each need theirs.
    several_products = len({owner_of(resolved.items[k], 'candidate') for kk in grouped.values() for k in kk} - {None}) > 1
    for scope, keys in grouped.items():
        first = resolved.items[keys[0]]
        tool = native_tool(first)
        inputs = verified_inputs(resolved, first)
        # Refuse to combine an unexpected same-alias collision.
        if any(native_tool(resolved.items[k]) != tool or verified_inputs(resolved, resolved.items[k]) != inputs for k in keys):
            continue
        rule = RULES[tool]
        by_name = defaultdict(list)
        for key in keys:
            by_name[resolved.items[key]['payload']['name']].append(key)
        by_name = {name: kk[0] for name, kk in by_name.items() if len(kk) == 1}
        tid = template_binding(resolved, scope)
        preferred = TEMPLATE_PRIORITIES.get(tid, ())
        requested = request_plan.get(scope, ())
        explicit = unique((*requested, *(name for name in (*rule.primary, *rule.supporting)
                                        if name in by_name and _relevance(name, resolved.question))))
        if tool == 'project_future_assets':
            base = preferred or explicit or ('projected_net_worth_krw', 'projected_total_assets_krw')
            priority = unique((*base, *explicit))
        else:
            priority = unique((*preferred, *rule.primary, *explicit))
        chosen = [by_name[name] for name in priority if name in by_name]
        if not chosen:
            chosen = [by_name[name] for name in unique((*rule.primary, *rule.supporting)) if name in by_name]
        requested_order = {name: i for i, name in enumerate(requested)}
        chosen.sort(key=lambda k: (requested_order.get(resolved.items[k]['payload']['name'], len(requested_order)),
                                   -_relevance(resolved.items[k]['payload']['name'], resolved.question)))
        if tool == 'allocate_goal_budget':
            # Repeated metric names are legitimate across distinct roadmap
            # goals. The native goal row identity, not the name, is the key.
            allocations = [k for k in keys if goal_label(resolved.items[k])
                           and resolved.items[k]['payload'].get('name') == 'monthly_allocation_krw']
            if allocations:
                chosen = allocations
        if not chosen:
            continue
        primary = tuple(chosen)
        all_primary.extend(primary)
        clauses = [Clause('result:' + resolved.items[k]['payload']['name'], 'conclusion', token(k) + '입니다.', (k,), (k,)) for k in primary]
        for name in requested:
            # Do not describe a repeated goal row as a missing result. For an
            # absent requested role, retain the accepted scope as the anchor.
            if not any(resolved.items[k]['payload']['name'] == name for k in keys):
                clauses.append(Clause('requested_missing:' + name, 'limitation',
                    '요청하신 ' + label_for(name) + '은 이 계산 범위에서 확인된 결과가 없습니다.',
                    primary[:1], evidence_mode='observed'))
        for name in rule.supporting:
            if (tool == 'project_future_assets' or (tool == 'calculate_scoped_housing_cost'
                    and name in ('monthly_housing_cost_krw', 'refundable_deposit_krw'))) and not _relevance(name, resolved.question):
                continue
            k = by_name.get(name)
            if k and k not in primary:
                clauses.append(Clause('result:' + name, 'supporting', token(k) + '입니다.', (k,), (k,)))
        relation = relation_for_scope(resolved, scope, tool)
        if relation is not None:
            spec, relation_keys = relation
            # One complete conclusion replaces three independent result lines.
            # Native result refs, primary priority and structured evidence stay.
            relation_clause = Clause(CODE_PREFIX + tool, 'conclusion',
                                     spec.sentence.format(*relation_keys), relation_keys,
                                     relation_keys, evidence_mode='observed')
            clauses = [relation_clause, *(c for c in clauses
                         if not set(c.result_refs).intersection(relation_keys))]
        if any(resolved.items[k]['payload'].get('feasible') is False for k in primary):
            invalid = tuple(k for k in primary if resolved.items[k]['payload'].get('feasible') is False)
            clauses.append(Clause('infeasible_scope', 'limitation',
                '현재 입력 조건에서 실행 불가로 계산된 개별 결과입니다. 실행 가능한 전략의 우위를 입증하는 값으로 사용할 수 없습니다.',
                invalid, evidence_mode='observed'))
        proofs = _input_proofs(tool, inputs)
        condition_fields = unique((*rule.conditions, *TEMPLATE_CONDITIONS.get(tid, ())))
        clauses.extend(_conditions(resolved, scope, condition_fields, proofs))
        convention = _conventions(inputs, scope, primary[0])
        if convention:
            clauses.append(convention)
        condition_keys = _condition_keys(resolved, scope)
        for meaning in (*rule.meaning, *TEMPLATE_MEANINGS.get(tid, ())):
            if meaning.code == 'allocation_execution_order' and sum(
                    1 for k in keys if goal_label(resolved.items[k])
                    and resolved.items[k]['payload'].get('name') == 'monthly_allocation_krw'
                    and (decimal(resolved.items[k]['payload'].get('value')) or 0) > 0) < 2:
                continue
            if meaning.code == 'asset_categories' and not any(by_name.get(name) in primary for name in meaning.outputs):
                continue
            clause = _meaning_clause(meaning, by_name, primary, scope, proofs, condition_keys)
            if clause is not None:
                clauses.append(clause)
        product = product_name(resolved, first) if several_products else None
        blocks.append(Block(scope, _label(resolved, scope[3], product), tid, tool, tuple(clauses), primary))

    # Only collapse rows whose original comparison permission has survived.
    selected = {k for block in blocks for c in block.clauses for k in c.result_refs}
    common_groups = [group for group in _tied_groups(resolved, comparison) if set(group) & selected]
    priority_index = {key: index for index, key in enumerate(all_primary)}
    common_groups.sort(key=lambda group: (min((priority_index[k] for k in group if k in priority_index), default=len(priority_index)),
                                          -_relevance(resolved.items[group[0]]['payload']['name'], resolved.question)))
    common_refs = unique(k for group in common_groups for k in group)
    if common_groups:
        common_clauses = [Clause('common:' + resolved.items[group[0]]['payload']['name'],
                                 'conclusion' if set(group).intersection(all_primary) else 'supporting',
                                 token(group[0]) + '입니다.', group, group) for group in common_groups]
        blocks = [Block(b.scope, b.title, b.template_id, b.tool,
                        tuple(c for c in b.clauses if not set(c.result_refs).intersection(common_refs)),
                        tuple(k for k in b.primary if k not in common_refs)) for b in blocks]
        common_primary = tuple(group[0] for group in common_groups if set(group).intersection(all_primary))
        blocks.insert(0, Block((), '모든 전략의 공통 결과', None, 'verified_comparison', tuple(common_clauses), common_primary, True))
    # Match equivalent calculation children by authoritative scope, not by
    # branch count. This works for the two-level scenario/template layout as
    # well as simple single-calculation alternatives. No new ranking or
    # inferred child binding is produced.
    blocks = _merge_shared_clauses(resolved, blocks)
    facts = _fact_blocks(resolved, state)
    blocks.extend(facts)
    all_primary.extend(k for b in facts for k in b.primary)
    all_primary = unique(all_primary)
    diffs = _difference_primary(resolved, comparison, all_primary)
    if diffs:
        blocks.append(Block((), '검증된 차이', None, 'verified_comparison', tuple(Clause('difference:' + k, 'conclusion', token(k) + '입니다.', (k,), (k,)) for k in diffs), (), True))
    return Contract(tuple(block for block in blocks if block.clauses), common_refs, all_primary)


def _merge_shared_clauses(resolved, blocks):
    groups = shared_input_groups(resolved)
    input_index = {key: group for group in groups for key in group}
    by_scope = {b.scope: b for b in blocks if b.scope and not b.common}
    removed = defaultdict(set)
    common_blocks = []
    families = calculation_families(resolved)
    for family in families:
        shared_clauses = []
        if not all(scope in by_scope for scope in family):
            continue
        children = [by_scope[scope] for scope in family]
        # Match by meaning ID/role/text only after every child has separately
        # activated the rule using its own evidence. Input-only clauses must
        # be members of exactly the same typed/path-bound input group.
        def signature(c):
            if c.role == 'condition' and not c.text and len(c.refs) == 1:
                group = input_index.get(c.refs[0])
                return ('input', group) if group else None
            if c.role in ('interpretation', 'limitation') or (c.role == 'condition' and c.text):
                return ('meaning', c.code, c.role, c.text, c.evidence_mode)
            return None

        maps = []
        for child in children:
            candidates = defaultdict(list)
            for clause in child.clauses:
                sig = signature(clause)
                if sig is not None:
                    candidates[sig].append(clause)
            maps.append({k: v[0] for k, v in candidates.items() if len(v) == 1})
        common = set.intersection(*(set(m) for m in maps))
        for sig, first in maps[0].items():
            if sig not in common:
                continue
            matched = [m[sig] for m in maps]
            shared_clauses.append(replace(first,
                refs=unique(k for c in matched for k in c.refs),
                input_proofs=unique(proof for c in matched for proof in c.input_proofs)))
            for child, clause in zip(children, matched):
                # Use index identities, not only code names: the same meaning
                # code can legitimately occur in different child calculations.
                removed[child.scope].add(child.clauses.index(clause))
        if shared_clauses:
            title = '공통 계산 조건과 해석'
            if len(families) > 1:
                # Preserve the child identity in the displayed heading. The
                # label is the existing native metric label, never a guessed
                # template or a raw internal task identifier.
                anchor = next((k for clause in shared_clauses for k in clause.refs
                               if k in resolved.items and resolved.items[k]['kind'] == 'M'), None)
                if anchor:
                    title += ' · ' + label_for(resolved.items[anchor]['payload']['name'])
            common_blocks.append(Block((), title, children[0].template_id,
                                       'shared_conditions', tuple(shared_clauses), (), True))
    if not common_blocks:
        return blocks
    result = [replace(b, clauses=tuple(c for index, c in enumerate(b.clauses)
                                     if index not in removed.get(b.scope, ()))) if b.scope else b for b in blocks]
    return result + common_blocks


def context_view(contract):
    """Compact meaning vocabulary and scoped role assignments.

    This is a projection of the same v2 contract. Every required clause and
    reference remains in the private plan used by the output builder/guard.
    """
    meanings = {}
    vocabulary = {}
    blocks = []
    for b in contract.blocks:
        required = []
        for c in b.clauses:
            if (c.role not in ('interpretation', 'limitation') and not (c.role == 'condition' and c.text)
                    and not c.code.startswith(CODE_PREFIX)):
                continue
            sig = (c.code, c.role, c.text, c.evidence_mode)
            if sig not in vocabulary:
                mid = f'meaning_{len(vocabulary) + 1}'
                vocabulary[sig] = mid
                meanings[mid] = {'id': c.code, 'role': c.role, 'text': c.text, 'evidence_mode': c.evidence_mode}
            required.append({'meaning_id': vocabulary[sig], 'refs': list(c.refs)})
        role_refs = {role: list(unique(k for c in b.clauses if c.role == role for k in c.refs))
                     for role in unique(c.role for c in b.clauses) if role in ('conclusion', 'supporting', 'condition')}
        block = {'template_id': b.template_id, 'scenario_id': b.scope[3] if b.scope else None,
                 'role_refs': role_refs, 'required_meaning': required}
        if b.scope:
            block['task_id'] = b.scope[0]
            block['calculation_alias'] = b.scope[2]
        if b.common:
            block['common'] = True
        blocks.append(block)
    return {'version': VERSION, 'server_owned': True, 'primary_refs': list(contract.primary),
            'common_result_refs': list(contract.common_refs), 'meaning_catalog': meanings, 'blocks': blocks}


def _render_condition(resolved, clause):
    contexts = [input_catalog(resolved)[key]['context'] for key in clause.refs]
    c = contexts[0]
    # This is trusted server text from the whitelisted, verified I catalogue,
    # not a model number. Other branches are represented by their own refs.
    label = c.get('label') or _FIELDS[c['field']][0]
    return label + ' ' + c['literal']


def _section_target(resolved, block, sections, section_keys, keys, body):
    """One calculation/lookup scope per merge; never mix rate options."""
    scopes = {metric_scope(resolved.items[key]) for key in keys if key in resolved.items
              and resolved.items[key]['kind'] not in ('D', 'C')}
    for index, existing in enumerate(section_keys):
        if not existing or len(set(existing + keys)) > 80:
            continue
        section = sections[index]
        if len(section['body']) + len(body) + 2 > 24000 or 'comparison' in section:
            continue
        items = [resolved.items[k] for k in existing if k in resolved.items]
        if not items or any(i['kind'] not in ('M', 'F', 'S', 'G', 'A', 'R', 'D')
                            or 'rate_option' in i['internal'] for i in items):
            continue
        own = {metric_scope(i) for i in items if i['kind'] != 'D'}
        if not block.common:
            # Do not add a result under a heading explicitly naming a different strategy.
            if block.scope[3] is not None and any(s['id'] != block.scope[3]
                    and safe_source_text(s.get('label')) and s['label'] in section['title'] for s in resolved.scenarios):
                continue
            if own == {block.scope} and all(i['kind'] != 'D' for i in items):
                return index
        elif block.common and block.tool in ('shared_conditions', 'verified_comparison') and block.title != '검증된 차이':
            # A common server-owned section can carry shared conditions. Never
            # attach a multi-scope interpretation to a single unrelated branch.
            from .input_conditions import common_claim
            if common_claim(section['title']) and own and own <= scopes:
                return index
        elif block.title == '검증된 차이':
            if section['title'] == '모든 전략의 공통 결과':
                return index
    return None


def _plain_result_sentence(resolved, block, clause, body):
    """Only canonical, same-calculation, non-goal result sentences may join."""
    if block.common or clause.role not in ('conclusion', 'supporting') or len(clause.result_refs) != 1:
        return False
    key = clause.result_refs[0]
    item = resolved.items.get(key, {})
    return bool(item.get('kind') == 'M' and not item['payload'].get('candidate_id')
                and metric_scope(item) == block.scope and not goal_label(item)
                and clause.text == token(key) + '입니다.'
                and body.endswith('입니다.') and '\n' not in body)


def compose_delivery_lines(resolved, block, entries):
    """Connect at most two adjacent same-role results; never hide a clause."""
    lines = []
    previous = None
    for clause, body in entries:
        eligible = _plain_result_sentence(resolved, block, clause, body)
        if (eligible and previous is not None and previous.role == clause.role
                and _plain_result_sentence(resolved, block, previous, lines[-1])
                and all(resolved.items[previous.result_refs[0]]['payload'].get(k)
                        == resolved.items[clause.result_refs[0]]['payload'].get(k)
                        for k in ('amount_basis', 'value_kind', 'feasible'))):
            lines[-1] = lines[-1].removesuffix('입니다.') + '이며, ' + body
            previous = None  # do not grow a long enumeration
        else:
            lines.append(body)
            previous = clause if eligible else None
    return lines


def append_contract(resolved, contract, sections, section_keys, narrated, section_refs, render_text, *, units=None):
    """Use the contract as completion conditions, not a second answer writer.

    The builder supplies validated token occurrences, field ownership and
    headings. Only known, scoped meaning signatures are considered covered.
    Unknown or ambiguous paraphrases conservatively receive the canonical
    required explanation. All structured data remains in the existing schema.
    """
    if units is None:  # compatibility for independent callers
        units = [ProseUnit(section['body'], tuple(keys), section['title'])
                 for section, keys in zip(sections, section_keys)]
    # Keep repeated server explanations together, independent of whether a draft
    # happened to mention just the first metric or all of them.
    def group_key(block):
        return (block.scope[3], block.template_id, block.tool) if block.scope and block.tool in RULES else None

    counts = Counter(group_key(b) for b in contract.blocks if group_key(b))
    generated = {}
    lookups = []
    ledger = DeliveryLedger(resolved, units)
    visible = set(narrated)
    appended = []
    delivered = already_present = 0
    relation_delivery = {'already_present': 0, 'server_rendered': 0}
    role_counts = defaultdict(lambda: {'server_rendered': 0, 'already_present': 0})
    for block in contract.blocks:
        entries, keys, conditions = [], [], []
        block_delivered = 0
        common_result = block.tool == 'verified_comparison' and block.title == '모든 전략의 공통 결과'
        for clause in block.clauses:
            output = [k for k in clause.refs if k in resolved.items]
            # Retain common rows' original payloads even when one representative
            # is already visible in the summary. Ordinary refs are retained by
            # existing sections/evidence retention.
            if common_result:
                keys.extend(output)
            if ledger.covered(block, clause):
                visible.update(clause.result_refs)
                already_present += 1
                if clause.code.startswith(CODE_PREFIX):
                    relation_delivery['already_present'] += 1
                role_counts[clause.role]['already_present'] += 1
                continue
            if clause.role == 'condition' and not clause.text:
                source = input_catalog(resolved)[clause.refs[0]]['context']
                # Nested positions may have identical values and different owners.
                owner = block.scope if source.get('position_kind') else None
                identity = (clause.code, source.get('role'), source.get('field'), source.get('value'), owner)
                conditions.append((identity, _render_condition(resolved, clause)))
            else:
                body = render_text(resolved, clause.text, list(clause.refs), field='semantic_contract.body', max_len=6000)
                entries.append((clause, body))
            keys.extend(output)
            visible.update(clause.result_refs)
            ledger.record_delivery(block, clause)
            if clause.text and clause.role in ('interpretation', 'limitation'):
                ledger.add(ProseUnit(clause.text, tuple(clause.refs), block.title,
                                     server_refs=tuple(clause.refs), common=block.common, role=clause.role))
            block_delivered += 1
            if clause.code.startswith(CODE_PREFIX):
                relation_delivery['server_rendered'] += 1
            role_counts[clause.role]['server_rendered'] += 1
        lines = compose_delivery_lines(resolved, block, entries)
        if conditions:
            lines.insert(0, ('공통 계산 입력 조건은 ' if block.common else '계산 입력 조건은 ')
                         + ', '.join(dict.fromkeys(text for _, text in conditions)) + '입니다.')
        if not lines:
            continue
        if common_result:
            lines.insert(0, '다음 지표는 모든 전략에서 동일합니다(동률).')
        if not keys:
            keys.extend(block.primary)
        if not keys:
            keys.extend(k for c in block.clauses for k in c.refs if k in resolved.items)
        if not keys:
            input_scopes = {tuple(scope) for c in block.clauses for scope, _ in c.input_proofs}
            for scope in sorted(input_scopes, key=str):
                anchor = next((k for k, i in resolved.items.items() if i['kind'] == 'M' and metric_scope(i) == scope), None)
                if anchor:
                    keys.append(anchor)
        if not keys:
            raise ValueError('SEMANTIC_CONTRACT_UNBOUND_SECTION')
        keys = list(unique(keys))
        body = '\n'.join(lines)
        if len(body) > 24000 or len(keys) > 80:
            raise ValueError('SEMANTIC_CONTRACT_SECTION_LIMIT')
        target = (None if counts[group_key(block)] > 1 else
                  _section_target(resolved, block, sections, section_keys, keys, body))
        if target is not None and block.scope and block.title != HEADING and sections[target]['title'] != block.title:
            # The model's generic heading is not a proof of branch identity.
            # Make the added subparagraph explicitly owned instead of creating
            # a second section for the same accepted calculation.
            body = block.title.removesuffix(' · ' + HEADING) + ':\n' + body
            if len(sections[target]['body']) + len(body) + 2 > 24000:
                target = None
        if target is None:
            if not block.common and block.tool in RULES:
                primary_text = ''
                if (counts[group_key(block)] > 1 and conditions and len(block.primary) == 1
                        and block.primary[0] in keys
                        and not any(block.primary[0] in c.result_refs for c, _ in entries)):
                    key = block.primary[0]
                    primary_text = render_text(resolved, token(key), [key],
                                               field='semantic_contract.body', max_len=6000)
                generated[len(sections)] = DisplayBlock(block, body, tuple(conditions), tuple(entries), primary_text)
            sections.append({'title': block.title, 'body': body, **section_refs(resolved, keys)})
            if block.tool == 'exact_lookup':
                lookups.append(sections[-1])
            section_keys.append(keys)
        else:
            merged = list(unique((*section_keys[target], *keys)))
            sections[target]['body'] += '\n\n' + body
            sections[target].update(section_refs(resolved, merged))
            section_keys[target] = merged
        appended.extend(keys)
        delivered += block_delivered
    distinguish_headings(lookups)
    if len(generated) > 1:
        compact_calculations(resolved, sections, section_keys, generated, section_refs, compose_delivery_lines)
    resolved.semantic_delivery = {'server_rendered': delivered, 'already_present': already_present,
                                  'total': delivered + already_present, 'by_role': dict(role_counts)}
    if any(relation_delivery.values()):
        resolved.semantic_delivery['native_relations'] = relation_delivery
    if delivered + already_present != sum(len(b.clauses) for b in contract.blocks):
        raise ValueError('SEMANTIC_CONTRACT_DELIVERY_INCOMPLETE')
    return list(unique((*narrated, *sorted(visible)))), list(unique(appended))


def summary_addition(resolved, contract, summary_keys, render_text):
    """Prioritize actual requested conclusions over incidental common rows."""
    if not contract.primary:
        return '', []
    allocations = [k for k in contract.primary if k in resolved.items
                   and goal_label(resolved.items[k])
                   and resolved.items[k]['payload'].get('name') == 'monthly_allocation_krw']
    if allocations and len(resolved.scenarios) <= 1:
        # All target allocations are required in the body; keep the lead small.
        missing = [k for k in allocations if k not in summary_keys]
        if not missing:
            return '', []
        limit = max(0, 8 - len(set(summary_keys)))
        selected = missing[:min(limit, 4)]
        if selected:
            lead = '목표별 월 배정 계획: ' + '; '.join(token(k) for k in selected) + '.'
            return render_text(resolved, lead, selected, field='semantic_contract.summary', max_len=1200), selected
        return '', []
    if set(summary_keys).intersection(contract.primary):
        return '', []
    if len(resolved.scenarios) > 1:
        differences = [key for b in contract.blocks if b.tool == 'verified_comparison'
                       for c in b.clauses for key in c.result_refs if key.startswith('D')]
        if set(summary_keys).intersection(differences):
            return '', []
        # Relevant nonzero differences precede incidental ties (e.g. zero debt).
        if differences:
            key = differences[0]
            return render_text(resolved, token(key) + '입니다.', [key], field='semantic_contract.summary', max_len=1200), [key]
        common = next((b for b in contract.blocks if b.title == '모든 전략의 공통 결과' and b.primary), None)
        if common is not None:
            priority = {k: i for i, k in enumerate(contract.primary)}
            key = min(common.primary, key=lambda k: (-_relevance(resolved.items[k]['payload']['name'], resolved.question),
                                                      priority.get(k, len(priority))))
            return '모든 전략의 공통 결과는 ' + render_text(resolved, token(key) + '입니다.', [key], field='semantic_contract.summary', max_len=1200), [key]
        return '', []
    candidates = [k for k in contract.primary if k in resolved.items and resolved.items[k]['kind'] == 'M']
    candidates.sort(key=lambda k: -_relevance(resolved.items[k]['payload']['name'], resolved.question))
    if not candidates:
        return '', []
    if len({metric_scope(resolved.items[k]) for k in candidates}) > 1:
        best = _relevance(resolved.items[candidates[0]]['payload']['name'], resolved.question)
        scopes = {metric_scope(resolved.items[k]) for k in candidates if _relevance(resolved.items[k]['payload']['name'], resolved.question) == best}
        if not best or len(scopes) != 1:
            return '', []
    key = candidates[0]
    return render_text(resolved, token(key) + '입니다.', [key], field='semantic_contract.summary', max_len=1200), [key]


def compact_common_lines(body, declared, contract):
    return compact_reference_clauses(body, declared, contract.common_refs,
                                     fallback='공통 계산 결과는 아래에 정리했습니다.')


def diagnostics(contract):
    return {'version': VERSION, 'blocks': len(contract.blocks), 'required_clauses': sum(len(b.clauses) for b in contract.blocks),
            'common_metric_refs': len(contract.common_refs), 'primary_metric_refs': len(contract.primary),
            'evidence_bound_meanings': sum(c.evidence_mode == 'observed' for b in contract.blocks for c in b.clauses),
            'caution_clauses': sum(c.evidence_mode == 'caution' for b in contract.blocks for c in b.clauses)}


def observed_comparison_conditions(resolved):
    """Explain only independently observed differences in accepted inputs.

    A missing comparable row does not mean that the original values or
    their individual tax basis are absent. This never authorizes a delta.
    """
    if len(resolved.scenarios) < 2:
        return []
    specs = (
        (('horizon_months',), '전망 기간'),
        (('term_months',), '계산 기간'),
        (('months',), '목표 계산 기간'),
        (('monthly_contribution_krw',), '월 납입액'),
        (('principal_krw',), '납입 원금'),
        (('total_assets_krw',), '시작 총자산'),
        (('available_assets_krw', 'available_cash_krw'), '시작 가용자산'),
        (('total_debt_krw',), '시작 부채'),
    )
    by_sid = {s['id']: [] for s in resolved.scenarios}
    bases = {sid: set() for sid in by_sid}
    seen = set()
    for item in resolved.items.values():
        if item['kind'] != 'M':
            continue
        p = item['payload']
        sid = p.get('scenario_id')
        if sid not in by_sid or p.get('candidate_id'):
            continue
        if p.get('amount_basis') in ('gross', 'net'):
            bases[sid].add(p['amount_basis'])
        scope = metric_scope(item)
        if scope in seen:
            continue
        inputs = verified_inputs(resolved, item)
        if inputs is not None:
            by_sid[sid].append(inputs)
            seen.add(scope)
    different = []
    for fields, label in specs:
        values = []
        for records in by_sid.values():
            native = set()
            if not records or any(not any(k in record and decimal(record[k]) is not None for k in fields) for record in records):
                break
            for record in records:
                value = next((decimal(record[k]) for k in fields if k in record and decimal(record[k]) is not None), None)
                if value is not None:
                    native.add(value)
            if len(native) != 1:
                break
            values.append(next(iter(native)))
        if len(values) == len(by_sid) and len(set(values)) > 1:
            different.append(label)
    if all(len(b) == 1 for b in bases.values()) and len({next(iter(b)) for b in bases.values()}) > 1:
        different.append('세전·세후 금액 기준')
    return different
