"""필요할 때만 비교 기준을 정렬한다. 금융 재계산·검색·최적 전략 결정은 하지 않는다."""
from __future__ import annotations
from collections import defaultdict
from .result_resolver import number, obj, text

# 같은 원본 계산의 기간, 시작 자산/목표 등 동일 비교 기준을 검증한다.
# 복잡한 계약 변경의 새로운 해지 손실/금융 계산은 반드시 Fund에 위임한다.
_RULES = {
    'project_future_assets': ('horizon_months', ('total_assets_krw','available_assets_krw','total_debt_krw'),
        {'projected_net_worth_krw','projected_total_assets_krw','projected_total_debt_krw','ending_cash_krw','total_product_interest_krw','total_loan_interest_krw','total_cash_support_krw','total_expense_offset_krw'}),
    'calculate_deposit_maturity': ('term_months', ('principal_krw',), {'gross_maturity_krw','net_maturity_krw','gross_interest_krw','net_interest_krw'}),
    'calculate_savings_maturity': ('term_months', ('monthly_contribution_krw','contribution_timing'), {'gross_maturity_krw','net_maturity_krw','gross_interest_krw','net_interest_krw'}),
    # Scoped calculations compare only identical, explicitly verified starting conditions.
    'calculate_scoped_housing_cost': ('horizon_months', ('available_cash_krw',),
        {'housing_total_cost_krw','monthly_housing_cost_krw','locked_own_deposit_krw','remaining_loan_principal_krw'}),
    'calculate_scoped_reallocation': ('horizon_months', ('available_cash_krw','monthly_free_budget_krw',
        'a_keep_value_krw','a_net_refund_krw','a_monthly_due_krw','b_keep_value_krw','b_net_refund_krw','b_monthly_due_krw'),
        {'comparison_assets_krw','remaining_cash_krw','retained_contract_value_krw','monthly_required_krw'}),
    'calculate_scoped_goal_debt': ('horizon_months', ('target_amount_krw','initial_goal_assets_krw','monthly_free_budget_krw',
        'loan_balance_krw','loan_annual_rate_pct','loan_term_months','loan_repayment_method','extra_repayment_fee_krw','extra_repayment_permission'),
        {'projected_goal_amount_krw','funding_gap_krw','remaining_debt_krw','net_position_krw','total_interest_krw','total_prepayment_fees_krw'}),
    # Same horizon and same total invested principal: strategy totals are directly comparable.
    'calculate_strategy_assets': ('horizon_months', ('principal_krw',), {'projected_total_assets_krw','total_product_interest_krw'}),
    'calculate_goal_amount': ('months', ('target_amount_krw','initial_goal_assets_krw'), {'projected_goal_amount_krw','funding_gap_krw','achievement_pct','required_monthly_contribution_krw'}),
    'solve_savings_goal': ('term_months', ('target_amount_krw','initial_goal_assets_krw'), {'projected_goal_amount_krw','funding_gap_krw','achievement_pct','required_monthly_contribution_krw'}),
}


_MATURITY_CONVENTIONS = ('interest_type', 'compounding', 'compounding_period', 'compounds_per_year', 'tax_rate_pct')


def comparison_input_fields(tool):
    """Internal-only original evidence fields needed by the comparison rule."""
    rule = _RULES.get(tool)
    if rule is None:
        return ()
    period, common, _ = rule
    extra = _MATURITY_CONVENTIONS if tool in (
        'calculate_deposit_maturity', 'calculate_savings_maturity') else ()
    return tuple(dict.fromkeys((period, *common, *extra)))


def _decimal_value(d):
    # Preserve exact decimal subtraction; no floating-point re-calculation.
    return int(d) if d == d.to_integral_value() else format(d, 'f')


def _eq_value(v):
    n=number(v)
    return n if n is not None else v if isinstance(v,str) else None


def _metric_compatibility_reason(group, resolved):
    """Explain the same compatibility gates; do not authorize new comparisons."""
    items = [resolved.items[key] for key in group]
    payloads = [item['payload'] for item in items]
    tool = items[0]['internal']['tool']
    period_key, base_fields, allowed = _RULES[tool]
    if payloads[0]['name'] not in allowed:
        return 'UNSUPPORTED_METRIC'
    reason_by_field = {
        'name': 'METRIC_MISMATCH', 'unit': 'UNIT_MISMATCH',
        'value_kind': 'VALUE_KIND_MISMATCH', 'amount_basis': 'AMOUNT_BASIS_MISMATCH',
        'as_of': 'DATE_MISMATCH',
    }
    for field, reason in reason_by_field.items():
        if len(set(m.get(field) for m in payloads)) != 1:
            return reason
    if not text(payloads[0].get('as_of')):
        return 'MISSING_DATE'
    if payloads[0]['value_kind'] != 'assumed':
        return 'UNVERIFIED_COMPARISON_ASSUMPTION'
    if any(p.get('feasible') is False for p in payloads):
        return 'FEASIBILITY_FAILED'
    if tool == 'calculate_scoped_reallocation' and any(p.get('feasible') is not True for p in payloads):
        return 'FEASIBILITY_UNCONFIRMED'
    expected = [s.get('horizon_months') for s in resolved.scenarios]
    if not expected or any(type(x) is not int or x <= 0 for x in expected):
        return 'MISSING_HORIZON'
    if len(set(expected)) != 1:
        return 'HORIZON_MISMATCH'
    inputs = [item['internal']['inputs'] for item in items]
    if any(number(x.get(period_key)) is None for x in inputs):
        return 'MISSING_CALCULATION_PERIOD'
    if any(number(x.get(period_key)) != number(expected[0]) for x in inputs):
        return 'CALCULATION_PERIOD_MISMATCH'
    for field in base_fields:
        values = [_eq_value(x.get(field)) for x in inputs]
        if any(v is None for v in values):
            return 'MISSING_COMMON_INPUT:' + field
        if len(set(values)) != 1:
            return 'COMMON_INPUT_MISMATCH:' + field
    if tool in ('calculate_deposit_maturity', 'calculate_savings_maturity'):
        for field in _MATURITY_CONVENTIONS:
            if any(field in x for x in inputs):
                if not all(field in x for x in inputs):
                    return 'MISSING_CONVENTION:' + field
                if any(x[field] != inputs[0][field] for x in inputs[1:]):
                    return 'CONVENTION_MISMATCH:' + field
    if tool == 'project_future_assets':
        if payloads[0].get('amount_basis') not in ('gross', 'net'):
            return 'MISSING_AMOUNT_BASIS'
        if any(p.get('feasible') is not True for p in payloads):
            return 'FEASIBILITY_UNCONFIRMED'
    if tool == 'solve_savings_goal' and payloads[0].get('amount_basis') not in ('gross', 'net'):
        return 'MISSING_AMOUNT_BASIS'
    return None


def _compatible_metrics(group, resolved):
    return _metric_compatibility_reason(group, resolved) is None


_COMPARISON_REASON = {
    'UNSUPPORTED_METRIC': '현재 비교 계약이 해당 지표의 차액을 허용하지 않습니다.',
    'METRIC_MISMATCH': '계산 지표의 종류가 서로 다릅니다.',
    'UNIT_MISMATCH': '비교 단위가 서로 다릅니다.',
    'VALUE_KIND_MISMATCH': '실제·가정·추정 등 결과의 기준이 서로 다릅니다.',
    'AMOUNT_BASIS_MISMATCH': '세전·세후 등 금액 기준이 서로 다릅니다.',
    'DATE_MISMATCH': '계산 기준일이 서로 다릅니다.',
    'MISSING_DATE': '계산 기준일을 확인할 수 없습니다.',
    'UNVERIFIED_COMPARISON_ASSUMPTION': '개별 계산의 값은 전달하되 동일한 가정 비교를 위한 결과 유형 조건을 충족하지 않습니다.',
    'FEASIBILITY_FAILED': '일부 전략은 현재 입력 조건에서 실행 불가로 계산되었습니다.',
    'FEASIBILITY_UNCONFIRMED': '일부 전략의 실행 가능성이 확인되지 않았습니다.',
    'MISSING_HORIZON': '공통 평가 기간을 확인할 수 없습니다.',
    'HORIZON_MISMATCH': '전략별 평가 기간이 서로 다릅니다.',
    'MISSING_CALCULATION_PERIOD': '원본 계산 기간이 확인되지 않았습니다.',
    'CALCULATION_PERIOD_MISMATCH': '원본 계산 기간이 공통 평가 기간과 일치하지 않습니다.',
    'MISSING_AMOUNT_BASIS': '해당 지표의 동일 금액 기준을 확인할 수 없어 비교를 보류합니다. 개별 지표에 명시된 세전·세후 기준은 유지합니다.',
    'MISSING_UNIQUE_METRIC': '일부 전략의 해당 지표가 누락되었거나 중복되어 일대일 비교할 수 없습니다.',
    'NO_COMMON_METRIC': '모든 전략에서 공통으로 확인된 계산 지표가 없습니다.',
    'COMMON_METRIC_UNSUPPORTED': '공통 지표는 있으나 같은 조건으로 산출된 차액을 확인할 수 없어 개별 결과를 나란히 안내합니다.',
}
_INPUT_LABELS = {
    'principal_krw': '납입 원금', 'monthly_contribution_krw': '월 납입액',
    'contribution_timing': '납입 시점', 'total_assets_krw': '시작 총자산',
    'available_assets_krw': '시작 가용자산', 'total_debt_krw': '시작 부채',
    'target_amount_krw': '목표 금액', 'initial_goal_assets_krw': '초기 목표 자산',
    'available_cash_krw': '시작 가용 현금', 'monthly_free_budget_krw': '월 가용 예산',
    'a_keep_value_krw': '기존 계약 유지 금액', 'a_net_refund_krw': '기존 계약 순환급금',
    'a_monthly_due_krw': '기존 계약 월 납입액', 'b_keep_value_krw': '다른 계약 유지 금액',
    'b_net_refund_krw': '다른 계약 순환급금', 'b_monthly_due_krw': '다른 계약 월 납입액',
    'loan_balance_krw': '대출 잔액', 'loan_annual_rate_pct': '대출 금리',
    'loan_term_months': '대출 기간', 'loan_repayment_method': '대출 상환 방식',
    'extra_repayment_fee_krw': '추가 상환 수수료', 'extra_repayment_permission': '추가 상환 가능 조건',
    'interest_type': '이자 방식', 'compounding': '복리 방식',
    'compounding_period': '복리 주기', 'compounds_per_year': '복리 적용 횟수',
    'tax_rate_pct': '세율',
}


def _comparison_reason_text(reason):
    code, _, field = reason.partition(':')
    if not field:
        return _COMPARISON_REASON.get(code, '동일 기준을 확인할 수 없습니다.')
    label = _INPUT_LABELS.get(field, '공통 계산 조건')
    if code.startswith('MISSING_'):
        return label + ' 확인이 부족합니다.'
    return label + ' 기준이 서로 다릅니다.'


def _observed_common_mismatches(group, resolved):
    """Collect additional confirmed input differences for explanation only."""
    items = [resolved.items[key] for key in group]
    tool = items[0]['internal']['tool']
    _, fields, _ = _RULES[tool]
    inputs = [item['internal']['inputs'] for item in items]
    reasons = []
    for field in fields:
        values = [_eq_value(row.get(field)) for row in inputs]
        if all(v is not None for v in values) and len(set(values)) > 1:
            reasons.append('COMMON_INPUT_MISMATCH:' + field)
    if tool in ('calculate_deposit_maturity', 'calculate_savings_maturity'):
        for field in _MATURITY_CONVENTIONS:
            if all(field in row for row in inputs) and any(row[field] != inputs[0][field] for row in inputs[1:]):
                reasons.append('CONVENTION_MISMATCH:' + field)
    return reasons


_POSITION_TOOLS = ('calculate_deposit_maturity', 'calculate_savings_maturity')


def _position_key(item):
    if item['internal'].get('tool') not in _POSITION_TOOLS:
        return None
    return (item['payload'].get('source_task_id'), item['payload'].get('scenario_id'), item['internal'].get('alias'))


def _compared_positions(rows_, resolved):
    summed = set()
    for row in rows_:
        if row['tool'] != 'calculate_strategy_assets':
            continue
        for cell in row['cells']:
            metric = cell['metric']
            for item in resolved.items.values():
                p = item['payload']
                if (item['kind'] == 'M' and p.get('metric_id') == metric.get('metric_id')
                        and p.get('source_task_id') == metric.get('source_task_id')):
                    for alias in item['internal'].get('position_aliases') or ():
                        summed.add((p.get('source_task_id'), p.get('scenario_id'), alias))
    return summed


def core_gaps(source, optional=frozenset()):
    """Missing or omitted results of a scope, without its supplementary lookups."""
    optional = optional or getattr(source, 'optional', frozenset())
    blocked, omissions = ((source.get('blocked'), source.get('omissions')) if isinstance(source, dict)
                          else (source.blocked, source.omissions))
    return [*(tid for tid in blocked or () if tid not in optional),
            *(row for row in omissions or () if not (isinstance(row, dict) and row.get('task_id') in optional))]


def _scenario_comparison(resolved):
    scenario_ids = [s['id'] for s in resolved.scenarios]
    by_metric = defaultdict(lambda: defaultdict(list))
    for key, item in resolved.items.items():
        p = item['payload']
        tool = item['internal'].get('tool')
        if (item['kind'] == 'M' and tool in _RULES and p.get('scenario_id') in scenario_ids
                and p.get('name') in _RULES[tool][2]):
            by_metric[(tool, p['name'])][p['scenario_id']].append(key)
    result = {'kind': 'scenario', 'status': 'not_comparable', 'columns': resolved.scenarios,
              'rows': [], 'baseline_ref': resolved.baseline_ref, 'warnings': []}
    if core_gaps(resolved):
        result['warnings'].append('일부 실행 또는 원본 참조가 누락되어 전체 시나리오 비교를 확정할 수 없습니다.')
        return result
    reasons = []
    rejected = []
    for (tool, name), mapping in sorted(by_metric.items()):
        if any(len(mapping[sid]) != 1 for sid in scenario_ids):
            reasons.append('MISSING_UNIQUE_METRIC')
            continue
        group = [mapping[sid][0] for sid in scenario_ids]
        reason = _metric_compatibility_reason(group, resolved)
        if reason is not None:
            rejected.append((group, [reason, *_observed_common_mismatches(group, resolved)]))
            continue
        metrics = [resolved.items[k]['payload'] for k in group]
        base = number(metrics[0]['value'])
        row = {'name': name, 'tool': tool, 'unit': metrics[0]['unit'], 'as_of': metrics[0]['as_of'],
               'horizon_months': resolved.scenarios[0]['horizon_months'], 'value_kind': metrics[0]['value_kind'],
               'amount_basis': metrics[0].get('amount_basis'),
               'cells': [{'scenario_id': sid, 'metric': m} for sid, m in zip(scenario_ids, metrics)],
               'differences': []}
        for sid, metric in zip(scenario_ids[1:], metrics[1:]):
            row['differences'].append({'from_scenario_id': scenario_ids[0], 'to_scenario_id': sid,
                'value': _decimal_value(number(metric['value']) - base),
                'unit': 'percentage_point' if metric['unit'] == '%' else metric['unit'],
                'source_metrics': [metrics[0], metric]})
        result['rows'].append(row)
    # A product maturity summed into a compared strategy total is one position of
    # that strategy, valued at the common horizon by the total's own contract
    # (e.g. an existing contract maturing exactly then). Its own contract term
    # differing from the horizon is not a limit on the strategy comparison.
    summed = _compared_positions(result['rows'], resolved)
    for group, group_reasons in rejected:
        if not all(_position_key(resolved.items[key]) in summed for key in group):
            reasons.extend(group_reasons)
    if result['rows']:
        result['status'] = 'comparable_metrics'
        result['warnings'].append('표에 있는 동일 기준 지표만 비교합니다. 전체 전략 우열을 자동 확정하지 않습니다.')
        # Avoid a warning per missing metric; explain only concrete exclusions.
        reasons = [r for r in reasons if r != 'MISSING_UNIQUE_METRIC']
        if reasons:
            result['warnings'].append('그 밖의 비교 제한: ' + ' '.join(
                dict.fromkeys(_comparison_reason_text(r) for r in reasons)))
    else:
        # Inventory of actual accepted result names, independent of whether
        # the current tool/name combination permits an arithmetic difference.
        names_by_scenario = {sid: set() for sid in scenario_ids}
        for item in resolved.items.values():
            p = item['payload']
            if item['kind'] == 'M' and item['internal'].get('tool') and p.get('scenario_id') in names_by_scenario:
                names_by_scenario[p['scenario_id']].add(p['name'])
        common = set.intersection(*names_by_scenario.values()) if names_by_scenario else set()
        if not reasons or set(reasons) == {'MISSING_UNIQUE_METRIC'}:
            complete_native_group = any(all(len(mapping[sid]) == 1 for sid in scenario_ids)
                                        for mapping in by_metric.values())
            duplicate_native_group = any(all(mapping[sid] for sid in scenario_ids)
                                         for mapping in by_metric.values())
            if common and not complete_native_group and not duplicate_native_group:
                reasons = ['COMMON_METRIC_UNSUPPORTED']
            elif not common:
                reasons = ['NO_COMMON_METRIC']
        reasons = list(dict.fromkeys(reasons or ['MISSING_UNIQUE_METRIC']))
        # Give the actual observed condition, not a guessed cash-flow cause.
        concrete = [r for r in reasons if r != 'MISSING_UNIQUE_METRIC'] or reasons
        result['warnings'].append('정량 비교 보류: ' + ' '.join(
            dict.fromkeys(_comparison_reason_text(r) for r in concrete)))
        from .semantic_contract import observed_comparison_conditions
        actual_differences = observed_comparison_conditions(resolved)
        if actual_differences:
            result['warnings'].append('실제 계산 조건의 차이: ' + ', '.join(actual_differences) + '.')
    return result


def _rate_signature(item):
    p=item['payload']; opt=obj(item['internal'].get('option'))
    name=p['name']; basis=p.get('rate_basis'); term=obj(opt.get('term_months'))
    if name not in ('base_rate','max_rate','min_rate','average_rate') or not text(basis) or not text(p.get('as_of')) or number(term.get('value')) is None or term.get('unit')!='month':
        return None
    # Don't declare two loans with different rate/repayment types, or savings with different
    # saving/interest conventions, numerically interchangeable. Unknown convention stays side-by-side.
    return (p['as_of'],p['unit'],basis,number(term['value']),opt.get('rate_type_code') or opt.get('rate_type'),
            opt.get('saving_type_code') or opt.get('saving_type'),opt.get('repayment_type_code') or opt.get('repayment_type'))


def _candidate_comparison(resolved):
    groups=defaultdict(list)
    for key,item in resolved.items.items():
        if item['kind']!='C': continue
        c=item['context']; groups[(c['scenario_id'],c['agent'],c['category'])].append(key)
    output={'kind':'candidate','status':'not_comparable','groups':[], 'warnings':[]}
    for (scenario_id,agent,category),keys in groups.items():
        if len(keys)<2: continue
        # Within same strategy only; policies and commercial products are never ranked together.
        table={'scenario_id':scenario_id,'agent':agent,'category':category,'columns':[], 'rows':[]}
        for key in keys:
            item=resolved.items[key]; c=item['context']
            table['columns'].append({'candidate_ref':item['payload'],'name':c['name'],'eligibility_status':c['eligibility']['status'],
                                     'availability':c['availability'],'as_of':c['as_of']})
        names=defaultdict(dict)
        for mid,item in resolved.items.items():
            ck=item['internal'].get('candidate_key')
            if item['kind']=='M' and ck in keys:
                names[item['payload']['name']].setdefault(ck,[]).append(mid)
        # Only unambiguous per-candidate values are presented in the same row.
        for name, mapping in sorted(names.items()):
            if name not in ('base_rate','max_rate','min_rate','average_rate','term_months'): continue
            cells=[]; signatures=[]
            for key in keys:
                ids=mapping.get(key,[]); metric=resolved.items[ids[0]] if len(ids)==1 else None
                cells.append({'candidate_ref':resolved.items[key]['payload'],'metric':metric['payload'] if metric else None})
                signatures.append(_rate_signature(metric) if metric else None)
            comparable=False
            if name!='term_months' and all(s is not None for s in signatures) and len(set(signatures))==1:
                sig=signatures[0]
                expected={'base_rate':'advertised_base_rate','max_rate':'advertised_max_rate'} if category!='loan' else {'min_rate':'advertised_range','max_rate':'advertised_range','average_rate':'average_new_loans'}
                # For a missing calculation convention, display only. A rate is not an expected return.
                comparable=(sig[2]==expected.get(name) and sig[4] is not None and (category!='savings' or sig[5] is not None) and (category!='loan' or sig[6] is not None))
            table['rows'].append({'name':name,'cells':cells,'status':'same_rate_basis' if comparable else 'side_by_side_only'})
        output['groups'].append(table)
    if output['groups']:
        output['status']='side_by_side'
        from .text_display import candidate_comparison_warnings
        output['warnings'].extend(candidate_comparison_warnings(output['groups']))
    else:
        output['warnings'].append('같은 유형과 시나리오에 비교 가능한 후보가 충분하지 않습니다.')
    return output


def compare_if_needed(resolved):
    if resolved.info_template:
        return None
    if len(resolved.scenarios)>1:
        return _scenario_comparison(resolved)
    intent=resolved.intent
    if intent.get('analysis_mode')=='candidate_compare' or intent.get('operation')=='compare':
        return _candidate_comparison(resolved)
    if not resolved.scenarios and intent.get('operation') in ('new','continue','revise'):
        groups=defaultdict(int)
        for item in resolved.items.values():
            if item['kind']=='C':
                c=item['context']; groups[(c['scenario_id'],c['agent'],c['category'])]+=1
        if any(n>=2 for n in groups.values()):
            return _candidate_comparison(resolved)
    return None
