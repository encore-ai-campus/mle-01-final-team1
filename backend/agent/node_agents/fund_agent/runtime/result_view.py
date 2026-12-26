"""Fund의 계산 결과를 화면 독립적인 데이터 계약으로 정리한다.
금융 연산/차트 선택/시나리오 비교를 하지 않는다. 시계열은 원본 schedule을 참조한다.
"""
from __future__ import annotations

from typing import Any

RESULT_SCHEMA_VERSION = 'fund.v3'
# 출력 메타데이터만 정의한다. 계산 도구의 필수 입력 정의와는 무관하다.
_MONTHLY_KEYS = frozenset({
    'monthly_surplus_krw', 'monthly_deficit_krw', 'monthly_shortfall_krw',
    'new_savings_capacity_krw', 'required_monthly_contribution_krw',
    'max_monthly_contribution_krw', 'unallocated_monthly_budget_krw',
    'monthly_allocation_krw', 'monthly_available_krw','base_monthly_surplus_krw',
    'first_month_payment_krw','last_month_payment_krw','max_payment_krw',
})
_SERIES_KEYS = {
    'project_future_assets': ('asset_projection', 'schedule'),
    'calculate_loan_schedule': ('loan_repayment', 'schedule'),
    'calculate_policy_benefit': ('policy_payments', 'schedule'),
}


def metric_unit(key: str) -> str | None:
    if key.endswith('_krw'):
        return 'KRW/month' if key in _MONTHLY_KEYS or key.startswith('monthly_') else 'KRW'
    if key.endswith('_pct'):
        return '%'
    if key.endswith('_months') or key == 'months':
        return 'month'
    return None


def _identity(request: dict, alias: str) -> str:
    return f'{request["task_id"]}:{request["run_id"]}:{alias}'


def enrich_result(data: dict, records: list[dict], request: dict, *, as_of: str | None) -> None:
    """기존 metrics/계산 기록을 보완한다. 실패한 계산은 시각화 자료로 만들지 않는다.

    series의 source.calculation_alias/field는 같은 AgentOutput 안에서만 유효하다.
    goal_results/asset_snapshots 역시 계산 결과의 참조이며 계산값을 재생성하지 않는다.
    """
    data['result_schema_version'] = RESULT_SCHEMA_VERSION
    data['series'] = []
    data['goal_results'] = []
    data['asset_snapshots'] = []
    data['as_of'] = as_of
    successful = {r['alias']: r for r in records if r['status'] == 'completed'}
    for metric in data.get('metrics', []):
        r = successful[metric['calculation_alias']]
        metric.update(metric_id=f'{_identity(request,r["alias"])}:{metric["name"]}',
                      task_id=request['task_id'],run_id=request['run_id'],
                      plan_revision=request['plan_revision'],scenario_id=request['scenario_id'],
                      as_of=as_of,unit=metric_unit(metric['name']) or metric['unit'])
        if r['data'].get('amount_basis') in ('gross','net'):
            metric['amount_basis'] = r['data']['amount_basis']
        elif metric['name'].startswith('gross_'):
            metric['amount_basis'] = 'gross'
        elif metric['name'].startswith('net_') and r['tool'] in ('calculate_deposit_maturity','calculate_savings_maturity'):
            metric['amount_basis'] = 'net'
        if r['tool'] in ('calculate_goal_amount','solve_savings_goal') and r['data'].get('goal_ref'):
            metric['goal_ref'] = r['data']['goal_ref']
        # 실행 불가능한 미래 잔액을 실현 가능한 예측과 구별한다.
        if 'feasible' in r['data']:
            metric['feasible'] = r['data']['feasible']
    for r in successful.values():
        d=r['data']; alias=r['alias']; tool=r['tool']
        base={'calculation_id':_identity(request,alias),'task_id':request['task_id'],
              'run_id':request['run_id'],'plan_revision':request['plan_revision'],
              'scenario_id':request['scenario_id'],'as_of':as_of,'evidence_ref':r['evidence_ref'],
              'source':{'calculation_alias':alias,'field':'schedule'},
              'candidate_refs':list(dict.fromkeys([*(p['candidate_ref'] for p in r.get('provenance',[]) if 'candidate_ref' in p),*(e for p in r.get('provenance',[]) for e in p.get('candidate_refs',[]))])),
              'value_kind':'assumed' if request['scenario_id'] is not None or tool in ('project_future_assets','calculate_policy_benefit') or any(p.get('value_kind')=='assumed' for p in r.get('provenance',[])) else 'planned' if any(p.get('value_kind')=='planned' for p in r.get('provenance',[])) else 'estimated'}
        if tool in _SERIES_KEYS:
            kind,field=_SERIES_KEYS[tool]
            rows=d.get(field)
            if isinstance(rows,list) and rows:
                fields=list(dict.fromkeys(k for row in rows for k,v in row.items() if metric_unit(k) and v is not None))
                data['series'].append({**base,'series_id':base['calculation_id']+':'+kind,
                     'kind':kind,'source':{'calculation_alias':alias,'field':field},
                     'time_key':'month','time_unit':'month','point_count':len(rows),
                     'columns':[{'key':k,'unit':metric_unit(k)} for k in fields],
                     **({'amount_basis':d['amount_basis']} if 'amount_basis' in d else {}),
                     **({'feasible':d['feasible']} if 'feasible' in d else {})})
        if tool in ('calculate_goal_amount','solve_savings_goal'):
            # 목표값/달성액/부족액은 각각 입력 근거/연산 결과에 그대로 존재한다.
            data['goal_results'].append({**base,'source':{'calculation_alias':alias,'field':None},
                'target_input_field':'target_amount_krw',
                'amount_field':'projected_goal_amount_krw','gap_field':'funding_gap_krw',
                'achieved_field':'goal_achieved','required_monthly_field':'required_monthly_contribution_krw',
                'achievement_field':'achievement_pct' if 'achievement_pct' in d else None,
                **({'goal_ref':d['goal_ref']} if d.get('goal_ref') else {}),
                **({'amount_basis':d['amount_basis']} if 'amount_basis' in d else {})})
        if tool=='project_future_assets' and d.get('schedule'):
            data['asset_snapshots'].append({**base,'source':{'calculation_alias':alias,'field':'schedule'},
                'month':d['horizon_months'],'kind':'ending_asset_stock','feasible':d['feasible'],
                'amount_basis':d['amount_basis'],
                'asset_fields':['cash_krw','other_assets_krw','unmatured_principal_krw'],
                'total_assets_field':'projected_total_assets_krw','debt_field':'total_debt_krw','net_worth_field':'net_worth_krw'})


def resolve_series(output: dict, series_id: str) -> list[dict[str,Any]]:
    """향후 Dashboard Builder의 읽기 전용 참조 해석 예시. 데이터 재계산 없음."""
    from copy import deepcopy
    data=output['data']
    matches=[s for s in data.get('series',[]) if s['series_id']==series_id]
    if len(matches)!=1:
        raise ValueError('시계열 참조가 유일하지 않습니다.')
    s=matches[0]
    if any(s[k]!=output[k] for k in ('task_id','run_id','plan_revision','scenario_id')):
        raise ValueError('다른 실행/시나리오의 시계열 참조입니다.')
    records=[r for r in data.get('calculations',[]) if r['alias']==s['source']['calculation_alias'] and r['status']=='completed']
    if len(records)!=1 or records[0]['evidence_ref']!=s['evidence_ref']:
        raise ValueError('계산 근거 참조가 일치하지 않습니다.')
    rows=records[0]['data'][s['source']['field']]
    if len(rows)!=s['point_count']:
        raise ValueError('시계열 포인트 수 불일치')
    return deepcopy(rows)
