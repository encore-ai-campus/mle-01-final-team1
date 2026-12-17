"""Evaluate individual compatible metrics; never optimize a whole financial plan."""
from __future__ import annotations
from ..tools.result_resolver import number

# Explicit semantics of verified Fund outputs; missing/ambiguous metrics stay
# side-by-side. A metric leader is not an overall recommendation.
MAXIMIZE = frozenset({'projected_net_worth_krw', 'projected_total_assets_krw', 'ending_cash_krw',
                      'gross_maturity_krw', 'net_maturity_krw', 'gross_interest_krw', 'net_interest_krw',
                      'total_product_interest_krw', 'projected_goal_amount_krw', 'achievement_pct',
                      'total_cash_support_krw', 'total_expense_offset_krw'})
MINIMIZE = frozenset({'projected_total_debt_krw', 'total_loan_interest_krw', 'funding_gap_krw',
                      'required_monthly_contribution_krw'})


MAXIMIZE = MAXIMIZE | frozenset(('comparison_assets_krw', 'net_position_krw'))
MINIMIZE = MINIMIZE | frozenset(('housing_total_cost_krw', 'monthly_housing_cost_krw', 'remaining_loan_principal_krw', 'remaining_debt_krw', 'total_interest_krw', 'total_prepayment_fees_krw'))


def assess_metrics(resolved, comparison):
    if not comparison or comparison.get('kind') != 'scenario' or comparison.get('status') != 'comparable_metrics':
        return []
    # Stable order from the native comparison; require exact original payloads.
    assessments = []
    for row in comparison['rows']:
        name = row['name']
        direction = 'higher' if name in MAXIMIZE else 'lower' if name in MINIMIZE else None
        if direction is None:
            continue
        cells = row['cells']
        values = [number(c['metric']['value']) for c in cells]
        if not values or any(v is None for v in values):
            continue
        refs = []
        for cell in cells:
            matches = [k for k, item in resolved.items.items() if item['kind'] == 'M' and item['payload'] == cell['metric']]
            if len(matches) != 1:
                break
            refs.append(matches[0])
        if len(refs) != len(cells):
            continue
        best = (max if direction == 'higher' else min)(values)
        assessments.append({'metric': name, 'unit': row['unit'], 'direction': direction,
                            'scenario_refs': [{'scenario_id': cell['scenario_id'], 'ref': ref}
                                              for cell, ref in zip(cells, refs)],
                            'leading_scenario_ids': [c['scenario_id'] for c, v in zip(cells, values) if v == best],
                            'tied': values.count(best) > 1, 'scope': 'metric_only'})
    return assessments


_METRIC_LABELS = {
    'projected_net_worth_krw': '예상 순자산', 'projected_total_assets_krw': '예상 총자산',
    'projected_total_debt_krw': '예상 잔여부채', 'ending_cash_krw': '예상 가용 현금',
    'gross_maturity_krw': '세전 만기액', 'net_maturity_krw': '세후 만기액',
    'gross_interest_krw': '세전 이자', 'net_interest_krw': '세후 이자',
    'total_product_interest_krw': '예상 상품 이자', 'total_loan_interest_krw': '예상 대출 이자',
    'projected_goal_amount_krw': '예상 목표 금액', 'funding_gap_krw': '목표 부족액',
    'achievement_pct': '목표 달성률', 'required_monthly_contribution_krw': '필요 월 납입액',
    'total_cash_support_krw': '예상 현금 지원', 'total_expense_offset_krw': '예상 지출 절감',
}


SCOPED_METRIC_LABELS = {
    'housing_total_cost_krw': '비교 기간 주거비 총액',
    'monthly_housing_cost_krw': '월 주거비',
    'monthly_loan_interest_krw': '월 대출 이자',
    'locked_own_deposit_krw': '보증금에 묶인 자기자금',
    'refundable_deposit_krw': '반환 가정 보증금',
    'remaining_cash_krw': '가용 현금',
    'loan_principal_krw': '가정 대출 원금',
    'remaining_loan_principal_krw': '잔여 대출 원금',
    'monthly_required_krw': '월 필요 납입액',
    'monthly_remaining_budget_krw': '월 잔여 예산',
    'monthly_budget_shortfall_krw': '월 예산 부족액',
    'immediate_net_refunds_krw': '즉시 순환급금',
    'retained_contract_value_krw': '유지 계약 종료일 가치',
    'comparison_assets_krw': '비교 종료일 자산',
    'remaining_debt_krw': '잔여부채',
    'net_position_krw': '목표저축에서 잔여부채를 뺀 순포지션',
    'total_interest_krw': '총 이자',
    'total_prepayment_fees_krw': '추가상환 수수료 합계',
    'extra_principal_repaid_krw': '추가상환한 원금',
    'released_mandatory_cash_krw': '완제 등으로 남은 의무상환 예산',
    'hypothetical_loan_principal_krw': '부족분 가정 대출 원금',
    'monthly_max_loan_payment_krw': '최대 월 대출 상환액',
    'loan_total_interest_krw': '가정 대출 총 이자',
    'loan_total_cost_krw': '가정 대출 이자 및 수수료',
    'upfront_fee_shortfall_krw': '선납 수수료 부족액',
    'monthly_payment_shortfall_krw': '월 상환 예산 부족액',
    'refund_krw': '비용 차감 후 해지 환급금',
    'net_gain_or_loss_krw': '원금 대비 순손익',
    'interest_saved_krw': '조기상환 이자 절감액',
    'net_saving_krw': '수수료 차감 후 순절감액',
    'immediate_cash_outflow_krw': '즉시 상환 및 수수료 지출',
    'affordable_principal_krw': '상환 예산 기준 감당 가능한 원금',
    'theoretical_upper_bound_krw': '이론적 대출 원금 상한',
    'max_payment_krw': '최대 월 상환액',
    'required_months': '필요 기간',
    'funding_gap_at_horizon_krw': '평가 종료일 목표 부족액',
    'target_period_months': '목표일까지 남은 기간',
}
_METRIC_LABELS.update(SCOPED_METRIC_LABELS)


def append_metric_summary(resolved, sections, section_refs, resolve_token):
    """Server-owned metric-level synthesis, independent of narrative omissions."""
    hierarchy = getattr(resolved, 'advice_hierarchy', None)
    if not hierarchy:
        return
    synthesis = hierarchy['synthesis']
    assessments = synthesis.get('metric_assessments', [])
    if not assessments:
        return
    from ..tools.source_text import safe_source_text
    labels = {s['id']: s['label'] for s in resolved.scenarios}
    # Render only safe labels, preserving the plan's branch order otherwise.
    for idx, (sid, label) in enumerate(labels.items()):
        if not safe_source_text(label) or len(label) > 120 or any(ch in label for ch in '\n\r\t'):
            labels[sid] = ('첫 번째', '두 번째', '세 번째')[idx] + ' 시나리오'
    lines = ['검증된 동일 기준 지표의 유리한 방향을 비교한 결과입니다. 전체 전략의 우열은 별도로 판단해야 합니다.']
    keys = []
    for a in assessments:
        leaders = [r for r in a['scenario_refs'] if r['scenario_id'] in a['leading_scenario_ids']]
        label = _METRIC_LABELS.get(a['metric'], '비교 지표')
        qualifier = '동률' if a['tied'] else '높은 쪽' if a['direction'] == 'higher' else '낮은 쪽'
        lines.append('- ' + label + ' (' + qualifier + '): ' + ' / '.join(
            labels[r['scenario_id']] + ' — ' + resolve_token(resolved.items[r['ref']]) for r in leaders))
        keys.extend(r['ref'] for r in a['scenario_refs'])
    sections.append({'title': '시나리오별 지표 비교 요약', 'body': '\n'.join(lines),
                     **section_refs(resolved, list(dict.fromkeys(keys)))})
