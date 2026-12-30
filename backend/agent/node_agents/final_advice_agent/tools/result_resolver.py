"""현재 계획의 검수 통과 결과만 선별하고 원본 참조를 구성한다."""
from __future__ import annotations
from collections import Counter
from copy import deepcopy
from decimal import Decimal, InvalidOperation
from typing import Any, Mapping
from agent.node_agents.search.contracts import rate_option_evidence_matches
from ..contracts import AdviceContractError, AdviceBlocked
from .source_text import add_source_texts, policy_field_evidence, safe_public_url, safe_source_text

MAX_TASKS = 12
MAX_ITEMS = 1000
IDENTITY = ('task_id', 'run_id', 'plan_revision', 'scenario_id')
KINDS = {'actual', 'estimated', 'planned', 'assumed'}


def require(condition, code):
    if not condition:
        raise AdviceContractError(code)


def text(value):
    return isinstance(value, str) and bool(value.strip())


def obj(value):
    return value if isinstance(value, dict) else {}


def rows(value):
    return value if isinstance(value, list) else []


def number(value):
    if type(value) not in (int, float, str, Decimal):
        return None
    try:
        d = Decimal(str(value))
        return d if d.is_finite() and abs(d) <= Decimal('1e18') else None
    except (InvalidOperation, ValueError):
        return None


def string_list(value):
    return isinstance(value, list) and all(isinstance(x, str) for x in value)


def latest_question(state):
    for msg in reversed(rows(state.get('messages'))):
        if isinstance(msg, dict):
            role = msg.get('role', msg.get('type'))
            content = msg.get('content')
        else:
            role, content = getattr(msg, 'type', None), getattr(msg, 'content', None)
        if role in ('user', 'human'):
            if isinstance(content, list):
                content = '\n'.join(x['text'] for x in content if isinstance(x, dict) and isinstance(x.get('text'), str) and x.get('type') in ('text', 'input_text'))
            require(text(content) and len(content) <= 16000, 'INVALID_USER_QUESTION')
            from agent.consultation.clarification import combined_query
            return combined_query(state.get('consultation_context'),content.strip())
    raise AdviceContractError('MISSING_USER_QUESTION')


def _valid_output(task, result, revision):
    return (isinstance(result, dict) and text(task.get('run_id'))
            and all(k in result for k in IDENTITY)
            and result['task_id'] == task['task_id'] and result['run_id'] == task['run_id']
            and type(result['plan_revision']) is int and result['plan_revision'] == revision
            and result['scenario_id'] == task['scenario_id'] and result.get('status') == 'completed'
            and isinstance(result.get('data'), dict) and isinstance(result.get('summary'), str)
            and all(string_list(result.get(k)) for k in ('evidence_refs', 'warnings', 'needed_fields'))
            and not result['needed_fields'])


def _valid_review(review, run):
    return (isinstance(review, dict) and review.get('target_run_id') == run
            and all(isinstance(review.get(k), dict) and review[k].get('status') == 'passed'
                    and string_list(review[k].get('issues'))
                    for k in ('acceptance',)))


def _source(out):
    return {'source_task_id': out['task_id'], 'source_run_id': out['run_id'],
            'plan_revision': out['plan_revision'], 'scenario_id': out['scenario_id']}


def _meta(out, row, keys):
    return {**_source(out), **{k: deepcopy(row[k]) for k in keys if k in row}}


def _exclude_candidate_disclosure_gaps(resolved, tasks, results):
    """A per-candidate calculation that its own disclosure cannot support (e.g. no
    compounding period, amount outside the disclosed limit) is an excluded
    alternative, not missing work, while another candidate of the same template
    answered. Its reason is stated next to the candidate name."""
    from agent.candidates.partial_fund import catalog_only_gap
    for t in tasks:
        tid, scope, out = t['task_id'], t.get('candidate_scope'), results.get(t['task_id'])
        if (resolved.blocked.get(tid) != 'TASK_NOT_COMPLETED' or t.get('status') != 'needs_input'
                or not isinstance(scope, dict) or obj(out).get('run_id') != t.get('run_id')
                or not catalog_only_gap(out) or any(tid in s['depends_on'] for s in tasks)):
            continue
        siblings = [s['task_id'] for s in tasks if s is not t and s.get('scenario_id') == t.get('scenario_id')
                    and obj(s.get('candidate_scope')).get('template_task_id') == scope.get('template_task_id')]
        if not any(s in resolved.accepted for s in siblings):
            continue
        reasons = list(dict.fromkeys(i['reason'] for i in out['data']['missing_requirements'] if text(i.get('reason'))))
        source = obj(obj(resolved.accepted.get(scope.get('source_task_id'))).get('data'))
        name = next((c.get('name') for c in rows(source.get('candidates'))
                     if isinstance(c, dict) and c.get('candidate_id') == scope.get('candidate_id') and text(c.get('name'))), None)
        del resolved.blocked[tid]
        resolved.excluded[tid] = reasons
        resolved.warnings.append(f"{name or '일부 후보'}: 공시 조건상 계산에서 제외했습니다"
                                 + (f" ({', '.join(reasons)})." if reasons else '.'))


class Resolved:
    def __init__(self, question, intent, scenarios, baseline, *, general=False):
        self.question = question
        self.intent = intent
        self.scenarios = scenarios
        self.baseline_ref = baseline
        self.general = general
        self.info_template = None
        self.task_owners = {}
        self.scoped_inputs = None
        self.items = {}
        self.accepted = {}
        self.blocked = {}
        self.excluded = {}  # candidate tasks left out by their own disclosure, not missing work
        self.warnings = []
        self.omissions = []
        self.outcomes = []
        self.optional = set()  # supplementary lookups outside every calculation
        self._counts = {}

    def add(self, kind, payload, *, context=None, internal=None):
        require(len(self.items) < MAX_ITEMS, 'REFERENCE_LIMIT_EXCEEDED')
        self._counts[kind] = self._counts.get(kind, 0) + 1
        key = f'{kind}{self._counts[kind]:04d}'
        self.items[key] = {'kind': kind, 'payload': deepcopy(payload),
                           'context': deepcopy(context if context is not None else payload),
                           'internal': deepcopy(internal or {})}
        return key

    def omit(self, task_id, code):
        item = {'task_id': task_id, 'code': code}
        if item not in self.omissions:
            self.omissions.append(item)


def _candidate_metrics(resolved, out, candidate, cid, candidate_key):
    """선택된 옵션/정책 혜택의 근거가 있는 구조화 숫자만 참조한다."""
    refs = set(out['evidence_refs']) & set(candidate['evidence_refs'])
    attrs = obj(candidate.get('key_attributes'))
    locations = []
    selected = candidate.get('selected_rate_option_id')
    options = [(i, x) for i, x in enumerate(rows(attrs.get('rate_options')))
               if isinstance(x, dict) and text(selected) and x.get('rate_option_id') == selected]
    if len(options) == 1:
        i, option = options[0]
        locations.append((f'key_attributes.rate_options.{i}', option, ('base_rate', 'max_rate', 'min_rate', 'average_rate', 'term_months'),
                          {'option': option}))
    for i, benefit in enumerate(rows(attrs.get('benefits'))[:30]):
        if isinstance(benefit, dict):
            locations.append((f'key_attributes.benefits.{i}', benefit,
                              tuple(k for k in benefit if isinstance(benefit[k], dict)), {}))
    locations.append(('key_attributes', attrs, ('min_subscription_amount_krw', 'monthly_limit_krw', 'max_limit_krw'), {}))
    for path, entry, fields, extra in locations:
        for field in fields:
            v = obj(entry.get(field))
            if number(v.get('value')) is None or not text(v.get('unit')) or v.get('evidence_ref') not in refs:
                continue
            if field in ('base_rate','max_rate','min_rate','average_rate') and v['unit'] != '%/year':
                continue
            payload = {**_source(out), 'name': field, 'value': deepcopy(v['value']), 'unit': v['unit'],
                       'evidence_ref': v['evidence_ref'], 'value_kind': 'estimated', 'candidate_id': cid,
                       'source_path': f'{path}.{field}', 'candidate_ref': deepcopy(resolved.items[candidate_key]['payload'])}
            if text(v.get('as_of') or candidate.get('as_of')):
                payload['as_of'] = v.get('as_of') or candidate.get('as_of')
            if text(entry.get(field+'_basis')):
                payload['rate_basis'] = entry[field+'_basis']
            resolved.add('M', payload, internal={'candidate_key': candidate_key,
                'source_agent': resolved.items[candidate_key]['context']['agent'], **extra})


def _resolve_catalog_rate_options(resolved, payload, fact):
    """Expose each public rate option as a selectable, source-backed answer reference."""
    options = [o for o in rows(fact['value']) if isinstance(o, dict) and text(o.get('rate_option_id'))]
    id_counts = Counter(o['rate_option_id'] for o in options)
    product_id = obj(fact.get('entity_ref')).get('id')
    if not text(product_id):
        return False
    added = False
    for index, option in enumerate(rows(fact['value'])):
        option = obj(option)
        rate_id = option.get('rate_option_id')
        disclosure_id = option.get('disclosure_id')
        if (not text(rate_id) or id_counts[rate_id] != 1 or not text(disclosure_id)
                or not rate_id.startswith(disclosure_id + ':')):
            continue
        owner, _, month = disclosure_id.rpartition(':')
        if (owner != product_id or len(month) != 6 or not month.isascii() or not month.isdigit()
                or not 1 <= int(month[4:]) <= 12 or int(month[:4]) == 0):
            continue

        rates = {}
        evidence = {}
        bases = {}
        for field in ('base_rate', 'max_rate', 'min_rate', 'average_rate'):
            rate = obj(option.get(field))
            value, ref = rate.get('value'), rate.get('evidence_ref')
            basis = option.get(field + '_basis')
            if basis in ('advertised_base_rate', 'advertised_max_rate', 'advertised_range', 'average_new_loans'):
                bases[field] = basis
            if type(value) not in (int, float) or number(value) is None or rate.get('unit') != '%/year':
                continue
            if not rate_option_evidence_matches(ref, rate_id, field):
                if text(ref):
                    resolved.omit(payload['source_task_id'], 'RATE_OPTION_EVIDENCE_MISMATCH')
                continue
            rates[field] = value
            evidence[field] = ref
        if not rates:
            continue

        details = {'disclosure_month': month, 'rates': rates}
        visible_bases = {field: bases[field] for field in rates if field in bases}
        if visible_bases:
            details['rate_bases'] = visible_bases
        if option.get('average_rate_status') == 'not_provided' and 'average_rate' not in option:
            details['average_rate_status'] = 'not_provided'
            if 'average_rate' in bases:
                details.setdefault('rate_bases', {})['average_rate'] = bases['average_rate']
        term = obj(option.get('term_months'))
        if (type(term.get('value')) is int and 1 <= term['value'] <= 600
                and term.get('unit') == 'month'
                and rate_option_evidence_matches(term.get('evidence_ref'), rate_id, 'term_months')):
            details['term_months'] = term['value']
            evidence['term_months'] = term['evidence_ref']
        for field in ('rate_type', 'saving_type', 'repayment_type'):
            label = option.get(field)
            if safe_source_text(label) and len(label) <= 80:
                details[field] = label

        for field in ('target_name', 'institution_name'):
            label = fact.get(field)
            if safe_source_text(label) and len(label) <= 200:
                details[field] = label
        option_payload = {**payload, 'rate_option_id': rate_id, 'disclosure_month': month,
                          'source_path': f'value.{index}', 'rate_evidence_refs': evidence}
        resolved.add('F', option_payload, context={**payload, **details}, internal={'rate_option': details})
        added = True
    return added


RANKABLE_RATES = frozenset(('base_rate', 'max_rate', 'min_rate', 'average_rate'))


def rank_basis(data, agent):
    """The rate the search ranked product candidates by, only when it was requested.

    The default order (no requested sort) and combined plans with different sorts
    have no single rate basis to present.
    """
    meta = obj(data.get('search_meta'))
    specs = rows(meta.get('executed_specs')) or [obj(meta.get('executed_spec'))]
    sorts = [rows(obj(spec).get('sort')) for spec in specs]
    if agent != 'product' or not sorts[0] or any(s != sorts[0] for s in sorts):
        return None
    first = obj(sorts[0][0])
    if first.get('field') not in RANKABLE_RATES or first.get('direction') not in ('asc', 'desc'):
        return None
    return {'field': first['field'], 'direction': first['direction']}


def _resolve_search(resolved, out, agent):
    data = out['data']
    refs = set(out['evidence_refs'])
    outcome = obj(data.get('search_meta')).get('outcome')
    basis = rank_basis(data, agent)
    resolved.outcomes.append({**_source(out), 'agent': agent, 'outcome': outcome or 'unknown', 'mode': data.get('mode')})
    has_lookup_facts = resolved.info_template in ('product_lookup', 'policy_lookup', 'product_facts_lookup', 'policy_facts_lookup', 'info_compare') and any(
        isinstance(f, dict) and f.get('status') == 'verified' for f in rows(data.get('facts'))
    )
    if agent=='policy' and data.get('mode')=='facts':
        names = {}
        for fact in rows(data.get('facts')):
            if isinstance(fact,dict) and fact.get('status')=='verified' and fact.get('target_name'):
                names.setdefault(fact['target_name'],set()).add(obj(fact.get('entity_ref')).get('id'))
        if any(len(ids)>1 for ids in names.values()):
            resolved.warnings.append('같은 이름의 정책이 여러 건입니다. 기관과 지역, 갱신일을 확인하고 원하는 공고를 선택해 주세요.')
    if outcome != 'found' and not has_lookup_facts:
        resolved.warnings.append('검색 결과가 전체 상품·정책의 존재 여부를 확정하지 않습니다.')
    cs = rows(data.get('candidates'))
    ids = [x.get('candidate_id') for x in cs if isinstance(x, dict) and text(x.get('candidate_id'))]
    for c in cs:
        if not isinstance(c, dict):
            resolved.omit(out['task_id'], 'INVALID_CANDIDATE'); continue
        cid = c.get('candidate_id')
        eligibility = obj(c.get('eligibility'))
        # ineligible/expired/upcoming candidates may be factual, but not recommendation cards.
        if (not text(cid) or ids.count(cid) != 1 or not safe_source_text(c.get('name')) or len(c['name']) > 400
                or any(ch in c['name'] for ch in '\n\r\t')
                or not string_list(c.get('evidence_refs')) or not c['evidence_refs']
                or not set(c['evidence_refs']) <= refs
                or eligibility.get('status') not in ('eligible', 'needs_check')
                or c.get('availability') not in ('active', 'unknown')):
            resolved.omit(out['task_id'], 'INVALID_OR_NONRECOMMENDABLE_CANDIDATE'); continue
        ref = {k: v for k, v in _source(out).items() if k in ('source_task_id','source_run_id')}
        ref['candidate_id'] = cid
        attrs = obj(c.get('key_attributes'))
        context = {**ref, 'name': c['name'][:400], 'agent': agent,
                   'category': c.get('product_type') or c.get('policy_category'), 'scenario_id': out['scenario_id'],
                   'eligibility': {k: deepcopy(eligibility[k]) for k in ('status','matched_conditions','unverified_conditions','checks','assessment_scope') if k in eligibility},
                   'availability': c['availability'], 'summary_reason': str(c.get('summary_reason',''))[:500],
                   'as_of': c.get('as_of'), 'benefit_descriptions': [str(b.get('description',''))[:400] for b in rows(attrs.get('benefits'))[:10] if isinstance(b,dict)],
                   'selected_rate_option_id': c.get('selected_rate_option_id')}
        if basis and type(c.get('rank')) is int and c['rank'] >= 1:
            context['rank'] = c['rank']
            context['rank_basis'] = dict(basis)
        if agent == 'policy':
            context['has_application_url'] = bool(
                safe_public_url(c.get('application_url'))
                and policy_field_evidence(c, 'application_url', refs.intersection(c['evidence_refs']))
            )
        key = resolved.add('C', ref, context=context, internal={'candidate': c, 'source': _source(out), 'agent': agent})
        # Canonical condition details are carried to cards and the composer;
        # avoid a second generic warning per candidate. Keep legacy fail-closed.
        from agent.node_agents.search.catalog_conditions import catalog_records
        if catalog_records(c) is None:
            from .text_display import candidate_caveats
            resolved.warnings.extend(f'{c["name"]}: {caveat}' for caveat in candidate_caveats(context))
        _candidate_metrics(resolved, out, c, cid, key)
        add_source_texts(resolved, out, c, key)
    facts = rows(data.get('facts'))
    fids = [f.get('fact_id') for f in facts if isinstance(f,dict) and text(f.get('fact_id'))]
    for f in facts:
        if not isinstance(f, dict): continue
        fid = f.get('fact_id')
        if (not text(fid) or fids.count(fid) != 1 or f.get('status') not in ('verified','user_reported')
                or f.get('value') is None or not text(f.get('field'))):
            resolved.omit(out['task_id'], 'FACT_NOT_VERIFIED'); continue
        if f['status'] == 'verified' and f.get('evidence_ref') not in refs:
            resolved.omit(out['task_id'], 'FACT_EVIDENCE_MISSING'); continue
        if f['status'] == 'user_reported' and f.get('evidence_ref') is not None and f['evidence_ref'] not in refs:
            resolved.omit(out['task_id'], 'FACT_EVIDENCE_MISMATCH'); continue
        payload = _meta(out, f, ('fact_id','field','status','source_kind','unit','as_of','evidence_ref','baseline_ref','entity_ref'))
        if agent == 'product' and f['field'] == 'rate_options' and f.get('source_kind') == 'catalog' and f['status'] == 'verified':
            if not _resolve_catalog_rate_options(resolved, payload, f):
                resolved.omit(out['task_id'], 'RATE_OPTION_EVIDENCE_MISSING')
            continue
        value = f['value']
        # Large nested facts remain available via source reference; don't dump full contracts into LLM.
        context = {**payload, 'value': deepcopy(value) if type(value) in (int,float,bool) or isinstance(value,str) and len(value)<=1200 else None,
                   'target_name': f.get('target_name'), 'institution_name': f.get('institution_name')}
        resolved.add('F', payload, context=context, internal={'value': deepcopy(value)})


def _fund_calculations(out):
    data = out['data']; records = rows(data.get('calculations')); result = {}
    aliases = [r.get('alias') for r in records if isinstance(r,dict) and text(r.get('alias'))]
    for r in records:
        if not isinstance(r,dict) or r.get('status') != 'completed' or not text(r.get('alias')):
            continue
        alias = r['alias']; ev = r.get('evidence_ref'); evidence = obj(obj(data.get('calculation_evidence')).get(ev))
        if (aliases.count(alias) == 1 and text(ev) and ev in out['evidence_refs'] and isinstance(r.get('data'),dict)
                and evidence.get('result_alias') == alias and evidence.get('tool') == r.get('tool') and isinstance(evidence.get('inputs'),dict)):
            result[alias] = (r,evidence)
    return result


def _provenance(record, evidence):
    # Original Fund records and evidence use the same provenance; retain reference metadata only.
    fields=('candidate_ref','candidate_refs','source_task_id','source_run_id','entity_ref','fact_status','evidence_refs','calculation_evidence_ref')
    return [{k:p[k] for k in fields if k in p} for p in rows(record.get('provenance'))+rows(evidence.get('provenance')) if isinstance(p,dict)]


def _resolve_fund(resolved, out):
    data = out['data']; calculations = _fund_calculations(out)
    if data.get('result_schema_version') != 'fund.v3':
        resolved.omit(out['task_id'], 'UNSUPPORTED_FUND_SCHEMA'); return
    # Preserve the original assumptions of accepted scoped calculations;
    # never pass untrusted memory summaries or fabricated finance assumptions.
    for record, _ in calculations.values():
        if record.get('tool') in ('calculate_scoped_housing_cost', 'calculate_scoped_reallocation',
                                  'calculate_scoped_goal_debt', 'calculate_scoped_goal_funding'):
            for note in rows(record['data'].get('assumptions')):
                if safe_source_text(note) and len(note) <= 500 and note not in resolved.warnings:
                    resolved.warnings.append(note)
    metrics = rows(data.get('metrics'))
    ids = [m.get('metric_id') for m in metrics if isinstance(m,dict) and text(m.get('metric_id'))]
    for m in metrics:
        if not isinstance(m,dict): continue
        alias = m.get('calculation_alias'); record = calculations.get(alias) if isinstance(alias,str) else None
        name = m.get('name'); mid = m.get('metric_id')
        if (not record or not text(name) or not text(mid) or ids.count(mid) != 1
                or any(k not in m or m[k] != out[k] for k in IDENTITY)
                or m.get('evidence_ref') != record[0]['evidence_ref'] or m.get('value_kind') not in KINDS
                or not text(m.get('unit')) or number(m.get('value')) is None):
            resolved.omit(out['task_id'], 'INVALID_FUND_METRIC'); continue
        r, e = record; original = r['data'].get(name)
        expected = number(original)
        if name.endswith('_pct') and isinstance(original,str) and expected is not None:
            expected = number(float(expected))
        if expected is None or expected != number(m['value']):
            resolved.omit(out['task_id'], 'FUND_METRIC_VALUE_MISMATCH'); continue
        if m.get('as_of') != data.get('as_of') or not text(m.get('as_of')):
            resolved.omit(out['task_id'], 'FUND_METRIC_DATE_MISMATCH'); continue
        if 'feasible' in r['data'] and m.get('feasible') != r['data']['feasible']:
            resolved.omit(out['task_id'], 'FUND_FEASIBILITY_MISMATCH'); continue
        if r['data'].get('amount_basis') in ('gross','net') and m.get('amount_basis') != r['data']['amount_basis']:
            resolved.omit(out['task_id'], 'FUND_AMOUNT_BASIS_MISMATCH'); continue
        p = _meta(out,m,('metric_id','name','value','unit','value_kind','evidence_ref','as_of','amount_basis','feasible','calculation_alias','candidate_ref','candidate_refs','goal_ref'))
        comparison_fields = ('horizon_months','term_months','months','total_assets_krw','available_assets_krw','total_debt_krw','principal_krw','monthly_contribution_krw','contribution_timing','target_amount_krw','initial_goal_assets_krw','interest_type','compounding','compounding_period','tax_rate_pct')
        # Keep all legacy fields, and derive new common-basis fields from the
        # actual comparison rules rather than maintaining two registries.
        from .comparison import comparison_input_fields
        comparison_fields = tuple(dict.fromkeys((*comparison_fields, *comparison_input_fields(r['tool']))))
        from .metric_display import explicit_feasibility_reason
        reason = explicit_feasibility_reason(r['data'], r['tool'], number)
        # A strategy total names the calculations it sums (valued at its horizon).
        positions = [x.get('position_id') for x in rows(e['inputs'].get('positions'))
                     if isinstance(x, dict) and text(x.get('position_id'))] if r['tool'] == 'calculate_strategy_assets' else []
        resolved.add('M', p, internal={'tool':r['tool'],'inputs':{k:e['inputs'][k] for k in comparison_fields if k in e['inputs']},
            'alias':alias,'provenance':_provenance(r,e), 'feasibility_reason': reason,
            **({'position_aliases': positions} if positions else {})})
    series_rows = rows(data.get('series'))
    series_ids = [s.get('series_id') for s in series_rows if isinstance(s,dict) and text(s.get('series_id'))]
    for s in series_rows:
        if not isinstance(s,dict): continue
        source = obj(s.get('source')); alias = source.get('calculation_alias'); record = calculations.get(alias) if isinstance(alias,str) else None
        sid = s.get('series_id')
        if (not record or not text(sid) or series_ids.count(sid)!=1 or any(k not in s or s[k]!=out[k] for k in IDENTITY)
                or source.get('field') != 'schedule' or s.get('evidence_ref') != record[0]['evidence_ref']
                or s.get('as_of') != data.get('as_of') or s.get('value_kind') not in KINDS
                or not isinstance(record[0]['data'].get('schedule'),list)
                or type(s.get('point_count')) is not int or s['point_count']<=0 or s['point_count']!=len(record[0]['data']['schedule'])):
            resolved.omit(out['task_id'],'INVALID_SERIES'); continue
        p = _meta(out,s,('series_id','kind','evidence_ref','as_of','value_kind','amount_basis','feasible','point_count','source','time_key','time_unit','columns','candidate_refs'))
        if any(k in record[0]['data'] and s.get(k)!=record[0]['data'][k] for k in ('feasible','amount_basis')):
            resolved.omit(out['task_id'],'SERIES_METADATA_MISMATCH'); continue
        resolved.add('S', p, internal={'alias':alias,'provenance':_provenance(*record)})
    # Fund goal_results / asset_snapshots are original descriptors, not newly calculated values.
    for name, kind in [('goal_results','G'),('asset_snapshots','A')]:
        seen = set()
        for item in rows(data.get(name)):
            if not isinstance(item,dict): continue
            source = obj(item.get('source')); alias = source.get('calculation_alias'); record = calculations.get(alias) if isinstance(alias,str) else None
            identity = item.get('calculation_id')
            if (not record or not text(identity) or identity in seen or any(k not in item or item[k]!=out[k] for k in IDENTITY)
                    or item.get('evidence_ref') != record[0]['evidence_ref'] or item.get('as_of') != data.get('as_of')
                    or item.get('value_kind') not in KINDS):
                resolved.omit(out['task_id'],'INVALID_FUND_DESCRIPTOR'); continue
            if kind == 'A' and (source.get('field') != 'schedule' or not rows(record[0]['data'].get('schedule'))):
                resolved.omit(out['task_id'],'INVALID_FUND_DESCRIPTOR'); continue
            seen.add(identity)
            p = _meta(out,item,('calculation_id','source','evidence_ref','as_of','value_kind','amount_basis','feasible','month','kind','goal_ref','candidate_refs','target_input_field','amount_field','gap_field','achieved_field','required_monthly_field','achievement_field','asset_fields','total_assets_field','debt_field','net_worth_field'))
            if any(k in record[0]['data'] and item.get(k)!=record[0]['data'][k] for k in ('feasible','amount_basis')):
                resolved.omit(out['task_id'],'DESCRIPTOR_METADATA_MISMATCH'); continue
            resolved.add(kind,p,internal={'alias':alias,'provenance':_provenance(*record)})
    # Roadmap rows are already calculated by Fund; expose direct row references and exact values.
    for alias,(record,evidence) in calculations.items():
        for index,row in enumerate(rows(record['data'].get('roadmap'))):
            if not isinstance(row,dict) or not text(row.get('goal_ref')): continue
            payload={**_source(out),'calculation_alias':alias,'evidence_ref':record['evidence_ref'],'source_path':f'data.roadmap.{index}',
                     'goal_ref':row['goal_ref'],'as_of':data.get('as_of'),'value_kind':'assumed' if out['scenario_id'] is not None or any(isinstance(p,dict) and p.get('value_kind')=='assumed' for p in rows(record.get('provenance'))) else 'planned'}
            provenance=_provenance(record,evidence)
            resolved.add('R',payload,context={**payload,'fields':[k for k in row if k.endswith(('_krw','_months','_pct'))]},internal={'alias':alias,'provenance':provenance})
            for key,value in row.items():
                if not key.endswith(('_krw','_months','_pct')) or number(value) is None: continue
                unit='KRW/month' if key.startswith('monthly_') or key=='required_monthly_contribution_krw' else 'KRW' if key.endswith('_krw') else 'month' if key.endswith('_months') else '%'
                metric={**payload,'name':key,'value':value,'unit':unit,'source_path':payload['source_path']+'.'+key}
                resolved.add('M',metric,internal={'alias':alias,'provenance':provenance})


def confirmed_inputs(pending, scenario_ids):
    """Only typed answers declared by a resolved prompt, with their original scope."""
    from agent.consultation.field_labels import CHOICES
    from agent.consultation.context import field_info
    from math import isfinite

    confirmed = {}
    for row in pending:
        if not isinstance(row, dict) or row.get('status') != 'resolved':
            continue
        sid = row.get('scenario_id')
        if sid is not None and sid not in scenario_ids:
            continue
        for field in rows(row.get('fields')):
            if not isinstance(field, str):
                continue
            value = obj(row.get('answers')).get(field)
            if type(value) in (int, float) and abs(value) < 10**16 and isfinite(value):
                unit = next((unit for suffix, unit in (('_months', '개월'), ('_krw', '원'), ('_pct', '%'))
                             if field.endswith(suffix)), None)
                if not unit:
                    continue
                display = f'{value}{unit}'
            else:
                display = next((label for code, label, _ in CHOICES.get(field, ()) if code == value), None)
                if not display:
                    continue
            confirmed[sid, field] = {'scenario_id': sid, 'field': field, 'label': field_info(field)[0], 'answer': display}
    return list(confirmed.values())


def resolve_state(state: Mapping[str, Any], *, general=False):
    require(isinstance(state,Mapping), 'INVALID_STATE')
    question = latest_question(state)
    intent = obj(state.get('intent')); scenario = obj(state.get('scenario_state'))
    pending = rows(state.get('pending_input'))
    if any(isinstance(q,dict) and q.get('status')=='pending' for q in pending) or state.get('phase') == 'waiting_for_user':
        raise AdviceBlocked('PENDING_USER_INPUT',needs_input=True)
    if intent.get('profile_update_status') in ('pending','waiting') or any(isinstance(c,dict) and c.get('status')=='needs_confirmation' for k in ('basic_profile_changes','financial_profile_changes') for c in rows(state.get(k))):
        raise AdviceBlocked('PENDING_PROFILE_CONFIRMATION',needs_input=True)
    scenarios = rows(scenario.get('scenarios'))
    require(len(scenarios)<=3 and all(isinstance(s,dict) and text(s.get('id')) and text(s.get('label')) for s in scenarios), 'INVALID_SCENARIOS')
    sids = [s['id'] for s in scenarios]; require(len(set(sids)) == len(sids),'DUPLICATE_SCENARIO')
    baseline = scenario.get('baseline_ref')
    require(baseline is None or text(baseline),'INVALID_BASELINE')
    resolved = Resolved(question,{k:deepcopy(intent[k]) for k in ('purpose','operation','analysis_mode','strategy_preference') if k in intent},
                        [{'id':s['id'],'label':s['label'],'horizon_months':obj(s.get('assumptions')).get('horizon_months')} for s in scenarios],baseline,general=general)
    confirmed = confirmed_inputs(pending, sids)
    if confirmed and not general:
        resolved.intent['confirmed_inputs'] = confirmed
    gate = obj(obj(state.get('workflow_report')).get('template_gate'))
    # A native single-scope recommendation has one current contribution, not
    # every amount mentioned in its original question. Do not infer a profile
    # fact or flatten independent template / scenario amounts.
    if not general and not scenarios:
        from agent.consultation.amounts import parse_money
        from agent.consultation.reference_budget import budget_value
        from agent.consultation.template_inputs import record_for
        context = obj(state.get('consultation_context'))
        selected = {item for item in rows(gate.get('continuity_template_ids')) if isinstance(item, str)}
        if isinstance(gate.get('template_id'), str):
            selected.add(gate['template_id'])
        fact = obj(obj(context.get('facts')).get('monthly_contribution_krw'))
        if (selected == {'saving_recommendation'} and record_for(context) is None
                and fact.get('source') == 'user_reported' and text(fact.get('source_turn_id'))
                and type(fact.get('value')) is int
                and (parse_money(fact.get('quote')) == fact['value']
                     or budget_value('template:saving_recommendation', 'monthly_contribution_krw',
                                     fact.get('quote')) == fact['value'])):
            resolved.current_monthly_contribution = fact['value']
            resolved.current_contribution_quote = fact['quote']
    if not general and not scenarios and gate.get('decision') == 'direct' and gate.get('template_id') in (
        'product_lookup', 'policy_lookup', 'institution_products', 'product_search', 'policy_search',
        'product_facts_lookup', 'policy_facts_lookup', 'info_compare'
    ):
        resolved.info_template = gate['template_id']
    plan = state.get('execution_plan'); results = obj(state.get('agent_results')); reviews = obj(state.get('review_results'))
    if general:
        require(not plan and not results and not reviews and not scenarios, 'GENERAL_ROUTE_WITH_ANALYSIS_STATE')
        return resolved
    if not isinstance(plan,dict) or not isinstance(plan.get('tasks'),list) or not plan['tasks']:
        raise AdviceBlocked('NO_CURRENT_PLAN')
    revision = plan.get('revision'); tasks = plan['tasks']
    require(type(revision) is int and revision>=0 and len(tasks)<=MAX_TASKS,'INVALID_PLAN')
    require(all(isinstance(t,dict) and text(t.get('task_id')) and t.get('agent') in ('product','policy','fund') and 'scenario_id' in t and (t['scenario_id'] is None or t['scenario_id'] in sids) and isinstance(t.get('depends_on'),list) for t in tasks),'INVALID_TASK')
    tids = [t['task_id'] for t in tasks]; require(len(set(tids))==len(tids),'DUPLICATE_TASK')
    by_id={t['task_id']:t for t in tasks}
    for t in tasks:
        deps=t['depends_on']; require(all(text(d) and d in by_id and d!=t['task_id'] for d in deps),'INVALID_DEPENDENCY')
        require(all(by_id[d]['scenario_id'] in (None,t['scenario_id']) for d in deps),'CROSS_SCENARIO_DEPENDENCY')
    from agent.supervisor.planning.scenarios.composition import optional_task_ids
    resolved.optional = optional_task_ids(plan)
    # Topological verification; don't accept orphaned, cyclic or rejected dependency chains.
    remaining = set(tids)
    while remaining:
        ready=[t for t in tasks if t['task_id'] in remaining and not set(t['depends_on']) & remaining]
        require(bool(ready),'CYCLIC_DEPENDENCY')
        for t in ready:
            tid=t['task_id']; remaining.remove(tid); result=results.get(tid); review=reviews.get(tid)
            if t.get('status')!='completed': resolved.blocked[tid]='TASK_NOT_COMPLETED'
            elif not _valid_output(t,result,revision): resolved.blocked[tid]='STALE_OR_INVALID_RESULT'
            elif not _valid_review(review,t.get('run_id')): resolved.blocked[tid]='REVIEW_NOT_PASSED'
            elif any(d not in resolved.accepted for d in t['depends_on']): resolved.blocked[tid]='UNVERIFIED_DEPENDENCY'
            else:
                resolved.accepted[tid]=result
                for k in ('acceptance',):
                    resolved.warnings.extend(review[k]['issues'])
    if any(t.get('status')=='running' for t in tasks):
        raise AdviceBlocked('ACTIVE_TASKS_RUNNING')
    _exclude_candidate_disclosure_gaps(resolved,tasks,results)
    if not resolved.accepted:
        return resolved
    from agent.consultation.template_inputs import record_for
    record = record_for(obj(state.get('consultation_context')))
    if record is not None:
        # An unbound or stale task must never fall back to the entire question.
        resolved.scoped_inputs = {}
        if text(state.get('consultation_id')) and record.get('consultation_id') == state['consultation_id']:
            for tid in resolved.accepted:
                task = by_id[tid]
                bindings = obj(record.get('tasks'))
                owner = bindings.get(tid) or bindings.get(task.get('candidate_source_task_id'))
                if not text(owner) or owner not in obj(record.get('scopes')):
                    continue
                resolved.task_owners[tid] = owner
                entry = obj(record['scopes'][owner])
                resolved.scoped_inputs[owner] = obj(entry.get('facts'))
    for tid,out in resolved.accepted.items():
        resolved.warnings.extend(out['warnings'])
        if by_id[tid]['agent']=='fund':
            _resolve_fund(resolved,out)
            if (out.get('data') or {}).get('candidate_calculation_omissions'):
                resolved.omit(tid,'CANDIDATE_CALCULATION_OMITTED')
        else: _resolve_search(resolved,out,by_id[tid]['agent'])
    # Validate Fund metadata AND original calculation provenance. Applies to metrics/series/goal/assets/roadmap.
    candidates={(v['payload']['source_task_id'],v['payload']['source_run_id'],v['payload']['candidate_id']):v for v in resolved.items.values() if v['kind']=='C'}
    facts=[v['payload'] for v in resolved.items.values() if v['kind']=='F']
    invalid_aliases=set()
    def valid_references(item):
        p=item['payload']; internal=item['internal']
        entries=[p,*internal.get('provenance',[])]
        for entry in entries:
            candidate_refs=rows(entry.get('candidate_refs'))+([entry['candidate_ref']] if isinstance(entry.get('candidate_ref'),str) else [])
            for ref in candidate_refs:
                parts=ref.split('/',2) if isinstance(ref,str) else []
                v=candidates.get(tuple(parts)) if len(parts)==3 else None
                if not v or v['internal']['source']['scenario_id'] not in (None,p['scenario_id']): return False
            # Source task identities on provenance (not on the metric envelope itself).
            if entry is not p and ('source_task_id' in entry or 'source_run_id' in entry):
                source=resolved.accepted.get(entry.get('source_task_id'))
                if not source or source['run_id']!=entry.get('source_run_id') or source['scenario_id'] not in (None,p['scenario_id']): return False
                if entry.get('fact_status'):
                    matches=[f for f in facts if f['source_task_id']==source['task_id'] and f['source_run_id']==source['run_id']
                             and f.get('entity_ref')==entry.get('entity_ref') and f.get('status')==entry['fact_status']]
                    refs=rows(entry.get('evidence_refs'))
                    if refs: matches=[f for f in matches if f.get('evidence_ref') in refs]
                    if not matches: return False
        return True
    fund_items=[(k,v) for k,v in resolved.items.items() if 'alias' in v['internal']]
    for key,item in fund_items:
        if not valid_references(item):
            p=item['payload']; invalid_aliases.add((p['source_task_id'],item['internal']['alias']))
    # If an alias depends on an invalid calculation, suppress its derivative references too.
    changed=True
    while changed:
        changed=False
        invalid_evidence={v['payload']['evidence_ref'] for _,v in fund_items if (v['payload']['source_task_id'],v['internal']['alias']) in invalid_aliases}
        for _,v in fund_items:
            alias=(v['payload']['source_task_id'],v['internal']['alias'])
            if alias not in invalid_aliases and any(p.get('calculation_evidence_ref') in invalid_evidence for p in v['internal'].get('provenance',[])):
                invalid_aliases.add(alias); changed=True
    for key,item in fund_items:
        p=item['payload']
        if (p['source_task_id'],item['internal']['alias']) in invalid_aliases:
            resolved.omit(p['source_task_id'],'UNVERIFIED_METRIC_CANDIDATE_REFERENCE'); del resolved.items[key]
    return resolved
