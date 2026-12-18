"""Evaluate individual compatible metrics; never optimize a whole financial plan."""
from __future__ import annotations
from ..tools.result_resolver import number
from ..tools.metric_display import SCOPED_METRIC_LABELS as SCOPED_METRIC_LABELS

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






def append_metric_summary(resolved, sections, section_refs, resolve_token, *, visible_keys=()):
    """Summarize verified metric directions, preserving every structured ref."""
    hierarchy = getattr(resolved, 'advice_hierarchy', None)
    if not hierarchy:
        return
    assessments = hierarchy['synthesis'].get('metric_assessments', [])
    if not assessments:
        return
    from ..tools.source_text import safe_source_text
    from ..tools.metric_display import label_for, metric_relevance

    labels = {}
    ordinals = ('첫 번째 전략', '두 번째 전략', '세 번째 전략')
    for idx, scenario in enumerate(resolved.scenarios):
        label = scenario['label']
        if not safe_source_text(label) or len(label) > 120 or any(ch in label for ch in '\n\r\t'):
            label = ordinals[idx] if idx < len(ordinals) else '비교 전략'
        labels[scenario['id']] = label
    # Keep all metric evidence (the comparison table is unchanged), but speak
    # only the most relevant directions rather than repeat every numeric row.
    ordered = sorted(enumerate(assessments),
                     key=lambda row: (-metric_relevance(row[1]['metric'], resolved.question), row[0]))
    keys = list(dict.fromkeys(r['ref'] for a in assessments for r in a['scenario_refs']))
    lines = []
    all_tied = [a for a in assessments if a['tied'] and len(a['leading_scenario_ids']) == len(a['scenario_refs'])]
    covered_common = set(getattr(getattr(resolved, 'semantic_contract', None), 'common_refs', ()))
    uncovered_tied = [a for a in all_tied if not {r['ref'] for r in a['scenario_refs']} <= covered_common]
    if uncovered_tied:
        tied_names = [label_for(a['metric']) for _, a in ordered if a in uncovered_tied]
        lines.append('- 모든 전략의 공통 지표: ' + ', '.join(tied_names[:3]) + (' 등' if len(tied_names) > 3 else '') + ' (동률)')
        # One verified common value for the most relevant omitted result,
        # never repeat a row already narrated in another section.
        for _, a in ordered:
            refs = [r['ref'] for r in a['scenario_refs']]
            if a in uncovered_tied and not set(refs).intersection(visible_keys):
                lines.append('  ' + resolve_token(resolved.items[refs[0]]))
                break
    differing = [(i, a) for i, a in ordered if a not in all_tied]
    for _, assessment in differing[:3]:
        leaders = [r for r in assessment['scenario_refs']
                   if r['scenario_id'] in assessment['leading_scenario_ids']]
        if not leaders:
            continue
        label = label_for(assessment['metric'])
        names = ' / '.join(labels[r['scenario_id']] for r in leaders)
        if assessment['tied']:
            direction = '공동으로 가장 높은 값' if assessment['direction'] == 'higher' else '공동으로 가장 낮은 값'
            if len(leaders) == len(assessment['scenario_refs']):
                direction = '동률'
        else:
            direction = '높은 쪽' if assessment['direction'] == 'higher' else '낮은 쪽'
        lines.append('- ' + label + ': ' + names + ' (' + direction + ')')
    if not lines and covered_common:
        return
    if len(differing) > 3 or len(uncovered_tied) > 3:
        lines.append('나머지 동일 기준 지표는 비교표에서 확인할 수 있습니다.')
    sections.append({'title': '시나리오별 지표 비교 요약',
                     'body': '\n'.join(lines) or '동일 기준으로 확인된 지표를 비교표에 표시합니다.',
                     **section_refs(resolved, keys)})
