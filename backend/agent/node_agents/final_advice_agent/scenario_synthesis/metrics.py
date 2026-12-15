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
