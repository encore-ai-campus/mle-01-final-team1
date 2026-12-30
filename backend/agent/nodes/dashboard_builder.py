"""Read-only presentation contract from current, reviewed Fund results (no LLM).

Existing dashboard.v1 fields remain compatible. presentation_version=2 adds
calculation identity, safe metadata, baseline, events and exact result values.
"""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
from math import isfinite
from urllib.parse import urlsplit
import json
from .review_common import obj, rows
from agent.node_agents.search.display_details import candidate_details_for_card, optional_display


# Only finance/display fields; never expose arbitrary input/provenance, profile,
# prompt, source quotes, account identifiers or the whole AgentOutput.
_INPUT_FIELDS = frozenset('''horizon_months term_months months max_months paid_months
 target_amount_krw initial_goal_assets_krw allocated_initial_krw usable_support_krw
 principal_krw monthly_contribution_krw monthly_budget_krw monthly_limit_krw
 principal_limit_krw annual_rate_pct assumed_early_termination_rate_pct tax_rate_pct
 amount_basis interest_type rate_kind repayment_type repayment_method contribution_timing
 compounds_per_year total_assets_krw available_assets_krw total_debt_krw
 monthly_net_income_krw monthly_living_expenses_krw monthly_debt_payment_krw
 existing_monthly_contribution_krw additional_monthly_expense_krw eligible_expense_monthly_krw
 deposit_total_krw emergency_reserve_krw jeonse_deposit_krw own_funds_krw
 fees_krw prepayment_krw after_term_months prepayment_fee_krw confirmed_refund_krw
 clawback_krw include_assumed_benefits include_assumed assume_other_assets_constant
 target_date target_date_precision as_of goal_ref priority frequency start_month
 payment_count delivery_type status amount_krw kind month
 additional_monthly_income_krw new_monthly_debt_payment_krw monthly_cash_support_krw monthly_reserve_krw
 additional_initial_cost_krw usable_initial_support_krw monthly_payment_budget_krw
 interest_krw position_id event_id benefit_id effect_id'''.split())
_NESTED_FIELDS = ('deposits', 'savings', 'loans', 'benefits', 'events', 'goals', 'existing_debt_schedule')
_TOOL_NAMES = {
    'project_future_assets': '자산 변화 계획', 'calculate_deposit_maturity': '예금 계획',
    'calculate_savings_maturity': '적금 계획', 'calculate_loan_schedule': '대출 상환 계획',
    'calculate_goal_amount': '목표 달성 계획', 'solve_savings_goal': '목표 저축 계획',
    'allocate_goal_schedule': '목표별 저축 계획', 'allocate_goals': '목표별 배분 계획',
    'calculate_goal_roadmap': '목표별 배분 계획', 'calculate_policy_benefit': '정책 지원 계획',
    'calculate_deposit_allocation': '예치 자금 배분', 'calculate_savings_principal': '적립 원금 계획',
    'calculate_housing_funding_gap': '주거 자금 계획',
    'calculate_cashflow': '월 현금흐름',
    'calculate_net_worth': '순자산', 'calculate_savings_capacity': '저축 가능액',
    'calculate_debt_burden': '부채 부담률', 'calculate_funding_gap': '필요 자금',
    'calculate_early_termination': '해지 정산', 'estimate_savings_termination': '적금 해지 추정',
    'calculate_switch_break_even_rate': '해지 손익분기 금리',
    'calculate_early_repayment': '중도상환 비교', 'solve_loan_capacity': '상환 가능 대출금',
    'allocate_goal_budget': '목표별 예산 배분', 'solve_goal_period': '목표 도달 기간',
    'calculate_target_horizon': '목표까지 남은 기간',
}


def _texts(values):
    return list(dict.fromkeys(x for x in values if isinstance(x, str) and x.strip()))


def _scalar(value):
    return value is None or type(value) in (bool, int, str) or (type(value) is float and isfinite(value))


def _public_inputs(inputs):
    result = {k: deepcopy(v) for k, v in inputs.items() if k in _INPUT_FIELDS and _scalar(v)}
    for key in _NESTED_FIELDS:
        if key in inputs and inputs[key] is None:
            result[key] = None
        elif isinstance(inputs.get(key), list):
            result[key] = [_public_inputs(v) for v in inputs[key] if isinstance(v, dict)]
    if isinstance(inputs.get('included_effect_ids'), list):
        result['included_effect_ids'] = _texts(inputs['included_effect_ids'])
    for key in ('terms', 'benefit'):
        if isinstance(inputs.get(key), dict):
            result[key] = _public_inputs(inputs[key])
    return result


def _record(out, ref, alias):
    records = [r for r in rows(out['data'].get('calculations'))
               if r.get('alias') == alias and r.get('status') == 'completed'
               and r.get('evidence_ref') == ref.get('evidence_ref')]
    if len(records) != 1:
        raise ValueError('INVALID_CALCULATION_REFERENCE')
    record = records[0]
    evidence = obj(obj(out['data'].get('calculation_evidence')).get(ref.get('evidence_ref')))
    if evidence.get('tool') != record.get('tool') or evidence.get('result_alias') != alias:
        raise ValueError('INVALID_CALCULATION_EVIDENCE')
    return record, evidence


def _candidate_refs(item):
    p = item['payload']
    values = [p.get('candidate_ref'), *rows(p.get('candidate_refs'))]
    for source in rows(obj(item.get('internal')).get('provenance')):
        if isinstance(source, dict):
            values.extend([source.get('candidate_ref'), *rows(source.get('candidate_refs'))])
    return _texts(values)


def _baseline(tool, inputs, data):
    if tool != 'project_future_assets':
        return None
    mapping = {'available_assets_krw': 'cash_krw', 'total_assets_krw': 'projected_total_assets_krw',
               'total_debt_krw': 'total_debt_krw'}
    values = {dst: inputs[src] for src, dst in mapping.items() if type(inputs.get(src)) is int}
    if type(inputs.get('total_assets_krw')) is int and type(inputs.get('available_assets_krw')) is int:
        values['other_assets_krw'] = inputs['total_assets_krw'] - inputs['available_assets_krw']
        # The projection initializes new positions empty, not the user's actual portfolio.
        values['unmatured_principal_krw'] = 0
    if type(data.get('opening_net_worth_krw')) is int:
        values['net_worth_krw'] = data['opening_net_worth_krw']
    return {'month': 0, **values} if values else None


def _events(tool, inputs):
    """Relative schedule only. No invented absolute application/maturity dates."""
    result = []
    def add(kind, month, **extra):
        if type(month) is int and month >= 1:
            result.append({'kind': kind, 'month': month, **extra})
    if tool == 'project_future_assets':
        for field, kind in [('deposits', 'deposit'), ('savings', 'savings'), ('loans', 'loan')]:
            for p in rows(inputs.get(field)):
                p = obj(p); start = p.get('start_month'); terms = obj(p.get('terms')); term = terms.get('term_months')
                position = {'position_id': p.get('position_id')}
                add(kind + '_start', start, **position)
                if type(start) is int and type(term) is int and term > 0:
                    add(kind + '_end', start + term - 1, **position)
        for e in rows(inputs.get('events')):
            e = obj(e)
            if e.get('kind') in ('expense', 'asset_transfer', 'debt_prepayment'):
                add(e['kind'], e.get('month'), amount_krw=e.get('amount_krw'), event_id=e.get('event_id'))
        benefits = rows(inputs.get('benefits'))
    else:
        benefits = [obj(inputs.get('benefit'))] if tool == 'calculate_policy_benefit' else []
        end = {'calculate_deposit_maturity': 'deposit_end', 'calculate_savings_maturity': 'savings_end',
               'calculate_loan_schedule': 'loan_end'}.get(tool)
        if end:
            add(end, inputs.get('term_months'))
        if tool in ('calculate_goal_amount', 'solve_savings_goal'):
            add('goal_target', inputs.get('term_months', inputs.get('months')))
        if tool in ('allocate_goal_schedule', 'allocate_goal_budget'):
            for goal in rows(inputs.get('goals')):
                if isinstance(goal, dict):
                    add('goal_target', goal.get('term_months', goal.get('months')), goal_ref=goal.get('goal_ref'))
    for b in benefits:
        b = obj(b)
        if b.get('status') not in ('confirmed', 'assumed'):
            continue
        if b.get('status') == 'assumed' and not inputs.get('include_assumed_benefits', inputs.get('include_assumed', False)):
            continue
        add('benefit_start', b.get('start_month'), benefit_status=b.get('status'), delivery_type=b.get('delivery_type'), benefit_id=b.get('benefit_id'), amount_krw=b.get('amount_krw'))
        if type(b.get('start_month')) is int and type(b.get('payment_count')) is int:
            add('benefit_end', b['start_month'] + b['payment_count'] - 1,
                benefit_status=b.get('status'), delivery_type=b.get('delivery_type'), benefit_id=b.get('benefit_id'), amount_krw=b.get('amount_krw'))
    horizon = inputs.get('horizon_months')
    if type(horizon) is int:
        for event in result:
            event['within_horizon'] = event['month'] <= horizon
    return sorted(result, key=lambda e: e['month'])


# Do not flatten nested loan before/after into a single numeric series. Return
# all public scalars, including explicit nulls/flags, without exposing raw records.
_OUTPUT_FIELDS = frozenset({
    'months', 'amount_basis', 'goal_achieved', 'limit_verified',
    'achievable_within_horizon', 'feasible', 'benefit_status', 'delivery_type',
    'benefit_id', 'effect_id', 'as_of', 'target_date', 'target_date_precision',
})


def _public_outputs(data):
    result = {k: deepcopy(v) for k, v in data.items()
              if (k in _OUTPUT_FIELDS or k.endswith(('_krw', '_pct', '_months')))
              and _scalar(v)}
    for key in ('warnings', 'assumptions'):
        if isinstance(data.get(key), list):
            result[key] = _texts(data[key])
    for key in ('before', 'after'):
        if key in data and (data[key] is None or isinstance(data[key], dict)):
            result[key] = _public_outputs(data[key]) if data[key] is not None else None
    return result


def _unit(key):
    if key == 'month' or key == 'months' or key.endswith('_months'):
        return 'month'
    if key == 'annual_rate_pct' or key == 'assumed_early_termination_rate_pct':
        return '%/year'
    if key.endswith('_pct'):
        return '%'
    if key.endswith('_krw'):
        return 'KRW/month' if key.startswith('monthly_') or key.endswith(('_fixed_krw', '_liquid_krw')) else 'KRW'
    return None


def _columns(points):
    keys = dict.fromkeys(k for point in points for k in point if k != 'month' and _unit(k))
    return [{'key': k, 'unit': _unit(k)} for k in keys]


def _stable_id(prefix, values):
    return prefix + sha256(json.dumps(values, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()[:32]


def _url(value):
    if not isinstance(value, str) or len(value) > 2048 or any(c.isspace() or ord(c) < 32 for c in value):
        return None
    try:
        u = urlsplit(value)
        return value if u.scheme in ('http', 'https') and u.hostname and u.username is None and u.password is None else None
    except ValueError:
        return None


def _extra_series(view, cid, item, record, meta):
    # These original schedules do not have native Fund series descriptors in
    # the current main. A surviving validated alias is required for each one.
    # Preserve the source arrays unchanged; never synthesize missing points.
    tool = record['tool']; data = record['data']; p = item['payload']
    if tool == 'allocate_goal_schedule':
        sources = [('schedule', 'goal_allocation', data.get('schedule'))]
    elif tool == 'calculate_early_repayment':
        sources = [(side + '.schedule', 'loan_repayment_' + side, obj(data.get(side)).get('schedule'))
                   for side in ('before', 'after')]
    else:
        return
    for path, kind, points in sources:
        if points is None or points == []:
            continue
        if not isinstance(points, list) or any(not isinstance(row, dict) or type(row.get('month')) is not int for row in points):
            raise ValueError('INVALID_EXTRA_SERIES')
        if any(x['ref'].get('dashboard_calculation_id') == cid and obj(x['ref'].get('source')).get('field') == path for x in view['series']):
            continue
        ref = {k: deepcopy(p.get(k)) for k in ('source_task_id', 'source_run_id', 'plan_revision', 'scenario_id', 'as_of', 'value_kind', 'evidence_ref')}
        ref.update(series_id=_stable_id('series_', [cid, path]), calculation_id=cid,
                   dashboard_calculation_id=cid, kind=kind,
                   source={'calculation_alias': item['internal']['alias'], 'field': path},
                   time_key='month', time_unit='month', point_count=len(points), columns=_columns(points),
                   candidate_refs=meta['candidate_refs'][:], amount_basis=meta['amount_basis'], feasible=meta['feasible'])
        view['series'].append({'ref': ref, 'points': deepcopy(points)})


def _candidate_rate_basis(evidence):
    """The disclosed rate (base/max) a candidate calculation used, when it is one."""
    bases = {prov.get('rate_basis') for prov in rows(evidence.get('provenance'))
             if isinstance(prov, dict) and prov.get('candidate_ref')}
    return next(iter(bases)) if len(bases) == 1 and bases <= {'base_rate', 'max_rate'} else None


def _descriptor(item, record, evidence, cid):
    p = item['payload']; data = record['data']; inputs = obj(evidence.get('inputs')); tool = record['tool']
    assumptions = _texts([*rows(data.get('assumptions')), *[a for prov in rows(evidence.get('provenance'))
                     if isinstance(prov, dict) for a in rows(prov.get('calculation_assumptions'))]])
    warnings = _texts([*rows(data.get('warnings')), *[w for prov in rows(evidence.get('provenance'))
                     if isinstance(prov, dict) for w in rows(prov.get('warnings'))]])
    return {'calculation_id': cid, 'tool': tool, 'label': _TOOL_NAMES.get(tool),
            'scenario_id': p.get('scenario_id'), 'source_task_id': p['source_task_id'],
            'source_run_id': p['source_run_id'], 'plan_revision': p.get('plan_revision'),
            'calculation_alias': item['internal']['alias'], 'evidence_ref': p.get('evidence_ref'),
            'as_of': p.get('as_of'), 'value_kind': p.get('value_kind'),
            'amount_basis': data.get('amount_basis'), 'feasible': data.get('feasible'),
            'candidate_refs': _candidate_refs(item), 'rate_basis': _candidate_rate_basis(evidence),
            'inputs': _public_inputs(inputs),
            'outputs': _public_outputs(data),
            'assumptions': assumptions, 'warnings': warnings,
            'baseline': _baseline(tool, inputs, data), 'events': _events(tool, inputs),
            'first_cash_deficit': {k: v for k, v in obj(data.get('first_cash_deficit')).items()
                                   if k in ('month', 'phase', 'cash_deficit_krw') and _scalar(v)} or None}


def _get(data, key):
    return data.get(key) if isinstance(key, str) else None


def build_dashboard(resolved, selected_metrics=()):
    """All *verified* financial display references, not the raw state or unverified results.

    Schedule arrays are unchanged, including their point count. The baseline is
    a separate input-derived view. All calculations have a unique display ID.
    """
    view = {'schema_version': 'dashboard.v1', 'presentation_version': 2, 'scope': 'consultation',
            'scenarios': deepcopy(resolved.scenarios), 'metrics': [], 'series': [], 'goals': [],
            'asset_snapshots': [], 'roadmap': [], 'calculations': [], 'warnings': [],
            'limitations': [], 'limitation_details': [], 'candidate_catalog': [],
            'baseline_ref': getattr(resolved, 'baseline_ref', None)}
    # Preserve only the existing scoped scenario label / horizon contract.
    view['scenarios'] = [{k: s.get(k) for k in ('id', 'label', 'horizon_months')}
                         for s in rows(view['scenarios']) if isinstance(s, dict)]
    selected = list(selected_metrics); calculations = {}; source_records = {}; seen_metrics = set()
    for item in resolved.items.values():
        kind = item['kind']; p = item['payload']; tid = p.get('source_task_id')
        alias = obj(item.get('internal')).get('alias')
        if kind not in ('M', 'S', 'G', 'A', 'R') or tid not in resolved.accepted or not alias:
            continue
        out = resolved.accepted[tid]
        try:
            record, evidence = _record(out, p, alias); data = record['data']; inputs = evidence['inputs']
            # Use an opaque stable ID, avoiding separator collisions in source IDs.
            cid = _stable_id('calculation_', [tid, p['source_run_id'], p.get('plan_revision'), alias])
            if cid not in calculations:
                calculations[cid] = _descriptor(item, record, evidence, cid)
                source_records[cid] = (item, record)
            meta = calculations[cid]
            meta['candidate_refs'] = _texts([*meta['candidate_refs'], *_candidate_refs(item)])
            ref = {**deepcopy(p), 'dashboard_calculation_id': cid}
            ref.setdefault('calculation_id', cid)
            if kind == 'M':
                # Roadmap-derived metrics use source_path rather than metric_id.
                mid = p.get('metric_id') or _stable_id('metric_', [cid, p.get('source_path'), p.get('name')])
                ref['metric_id'] = mid
                if mid in seen_metrics:
                    continue
                seen_metrics.add(mid)
                metric = {**ref, 'selected_for_answer': p in selected}
                if meta['assumptions']:
                    metric['calculation_assumptions'] = meta['assumptions'][:]
                view['metrics'].append(metric)
            elif kind == 'S':
                schedule = deepcopy(data.get('schedule'))
                if (obj(p.get('source')).get('field') != 'schedule' or not isinstance(schedule, list)
                        or len(schedule) != p['point_count'] or any(not isinstance(row, dict) for row in schedule)):
                    raise ValueError('INVALID_SERIES_LENGTH')
                view['series'].append({'ref': ref, 'points': schedule})
            elif kind == 'G':
                values = {k: v for k, v in {
                    'target_amount_krw': _get(inputs, p.get('target_input_field')),
                    'projected_goal_amount_krw': _get(data, p.get('amount_field')),
                    'funding_gap_krw': _get(data, p.get('gap_field')),
                    'goal_achieved': _get(data, p.get('achieved_field')),
                    'required_monthly_contribution_krw': _get(data, p.get('required_monthly_field')),
                    'achievement_pct': _get(data, p.get('achievement_field'))}.items() if v is not None}
                if not values:
                    raise ValueError('EMPTY_GOAL_REFERENCE')
                view['goals'].append({'ref': ref, 'values': deepcopy(values)})
            elif kind == 'A':
                matches = [r for r in rows(data.get('schedule')) if r.get('month') == p.get('month')]
                if len(matches) != 1:
                    raise ValueError('INVALID_SNAPSHOT_MONTH')
                row = matches[0]; keys = [*rows(p.get('asset_fields')), p.get('total_assets_field'), p.get('debt_field'), p.get('net_worth_field')]
                view['asset_snapshots'].append({'ref': ref, 'values': {k: deepcopy(row[k]) for k in keys if isinstance(k, str) and k in row}})
            elif kind == 'R':
                path = p['source_path'].split('.')
                if len(path) != 3 or path[:2] != ['data', 'roadmap']:
                    raise ValueError('INVALID_ROADMAP_PATH')
                row = rows(data.get('roadmap'))[int(path[2])]
                if row.get('goal_ref') != p.get('goal_ref'):
                    raise ValueError('INVALID_ROADMAP_GOAL')
                view['roadmap'].append({'ref': ref, 'values': deepcopy(row)})
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            view['warnings'].append({'source_task_id': tid, 'kind': kind, 'reason': type(exc).__name__})
    for cid, (item, record) in source_records.items():
        try:
            _extra_series(view, cid, item, record, calculations[cid])
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            view['warnings'].append({'source_task_id': item['payload']['source_task_id'], 'kind': 'S', 'reason': type(exc).__name__})
    view['calculations'] = list(calculations.values())
    # Report existence of blocked/omitted work without exposing diagnostic data,
    # unverified fields, prompt fragments or private observations.
    if resolved.blocked:
        view['limitations'].append('일부 작업은 필요한 정보가 부족하거나 완료되지 않았습니다.')
        view['limitation_details'].extend({'source_task_id': tid, 'code': reason} for tid, reason in resolved.blocked.items() if isinstance(reason, str))
    if resolved.omissions:
        view['limitations'].append('검증되지 않은 데이터는 대시보드에서 제외했습니다.')
        for omission in resolved.omissions:
            if not isinstance(omission, dict):
                continue
            code = omission.get('reason') or omission.get('code')
            tid = omission.get('task_id') or omission.get('source_task_id')
            if isinstance(code, str) and code.isascii() and code.replace('_', '').isalnum():
                view['limitation_details'].append({'source_task_id': tid, 'code': code})
    # A reviewed calculation with no surviving display reference (e.g. all-null
    # output, omitted invalid references) is never promoted to a public result.
    # Surface the limitation without copying its input or result.
    known = {(c['source_task_id'], c['calculation_alias']) for c in view['calculations']}
    for tid, out in resolved.accepted.items():
        for r in rows(obj(out.get('data')).get('calculations')):
            if isinstance(r, dict) and r.get('status') == 'completed' and (tid, r.get('alias')) not in known:
                view['limitation_details'].append({'source_task_id': tid, 'code': 'NO_VERIFIED_DISPLAY_REFERENCE'})
    if any(d['code'] == 'NO_VERIFIED_DISPLAY_REFERENCE' for d in view['limitation_details']):
        view['limitations'].append('일부 계산은 표시 가능한 검증 참조가 없어 수치를 제공하지 않습니다.')
    # Candidate labels from the same verified reference resolver; not new recommendations.
    needed = {ref for c in view['calculations'] for ref in c['candidate_refs']}
    for item in resolved.items.values():
        if item['kind'] != 'C':
            continue
        p = item['payload']; key = '/'.join(str(p.get(k, '')) for k in ('source_task_id', 'source_run_id', 'candidate_id'))
        c = obj(item.get('context')); raw = obj(obj(item.get('internal')).get('candidate'))
        card = {'key': key, 'ref': deepcopy(p), 'name': c.get('name'),
            'linked_to_calculation': key in needed, 'agent': c.get('agent'),
            'institution_name': raw.get('institution_name') or obj(raw.get('key_attributes')).get('institution_name'), 'scenario_id': c.get('scenario_id'),
            'category': c.get('category'), 'availability': c.get('availability'), 'as_of': c.get('as_of'),
            'eligibility_status': obj(c.get('eligibility')).get('status'),
            'eligibility': deepcopy(obj(c.get('eligibility'))), 'summary_reason': c.get('summary_reason'),
            'key_attributes': deepcopy(obj(raw.get('key_attributes'))), 'evidence_refs': deepcopy(rows(raw.get('evidence_refs')))}
        for field in ('official_url', 'application_url'):
            if url := _url(raw.get(field)):
                card[field] = url
        details = optional_display(candidate_details_for_card, resolved.accepted.get(p.get('source_task_id')), p, raw, c.get('scenario_id'))
        if details is not None: card['display_details'] = details
        view['candidate_catalog'].append(card)
    return view
