"""검수된 Fund 원본 참조를 화면 데이터로 변환한다. 금융 수치 재계산 및 저장 없음."""
from __future__ import annotations
from copy import deepcopy
from .review_common import obj, rows
from agent.node_agents.final_advice_agent.tools.result_resolver import resolve_state


def _record(out,ref):
    alias=obj(ref.get('source')).get('calculation_alias') or ref.get('calculation_alias')
    records=[r for r in rows(out['data'].get('calculations')) if r.get('alias')==alias and r.get('status')=='completed' and r.get('evidence_ref')==ref.get('evidence_ref')]
    if len(records)!=1: raise ValueError('INVALID_CALCULATION_REFERENCE')
    r=records[0]; e=obj(obj(out['data'].get('calculation_evidence')).get(ref.get('evidence_ref')))
    return r['data'],obj(e.get('inputs'))


def _get(data,key):
    return data.get(key) if isinstance(key,str) else None


def build_dashboard(resolved, selected_metrics=()):
    """검수된 분석의 원본 참조를 해석. 실제 자산 DB를 변경하지 않는다.
    차트 배열은 원본 schedule에서 복사; goal/snapshot/roadmap 값도 원본 그대로.
    """
    view={'schema_version':'dashboard.v1','scope':'consultation','metrics':[], 'series':[], 'goals':[], 'asset_snapshots':[], 'roadmap':[]}
    warnings=[]
    selected=list(selected_metrics)
    for item in resolved.items.values():
        kind=item['kind']; p=item['payload']; tid=p.get('source_task_id')
        if kind not in ('M','S','G','A','R') or tid not in resolved.accepted or 'alias' not in item['internal']: continue
        out=resolved.accepted[tid]
        try:
            if kind=='M':
                # Use selected metric refs in the dashboard; if no selection, expose only a small
                # meaningful subset, never invent a metric or recompute an amount.
                preferred={'monthly_surplus_krw','new_savings_capacity_krw','net_worth_krw','projected_net_worth_krw','projected_total_assets_krw','funding_gap_krw','achievement_pct','required_monthly_contribution_krw','gross_maturity_krw','net_maturity_krw','gross_interest_krw','net_interest_krw','deposit_total_krw','emergency_reserve_krw','principal_krw','tax_krw','fixed_principal_krw'}
                if p in selected or p.get('name') in preferred:
                    if p not in view['metrics']:
                        metric=deepcopy(p)
                        record=out['data'].get('calculation_evidence',{}).get(p.get('evidence_ref'),{})
                        assumptions=list(dict.fromkeys(a for x in record.get('provenance',[]) if isinstance(x,dict) for a in x.get('calculation_assumptions',[]) if isinstance(a,str)))
                        if assumptions: metric['calculation_assumptions']=assumptions
                        view['metrics'].append(metric)
                continue
            data,inputs=_record(out,p)
            if kind=='S':
                # resolve_state already checks the same identities/source as Fund.resolve_series.
                # The selected calculation's raw schedule is the authoritative points array.
                schedule=deepcopy(data.get('schedule'))
                if (obj(p.get('source')).get('field')!='schedule' or not isinstance(schedule,list)
                        or len(schedule)!=p['point_count'] or any(not isinstance(row,dict) for row in schedule)):
                    raise ValueError('INVALID_SERIES_LENGTH')
                view['series'].append({'ref':deepcopy(p),'points':schedule})
            elif kind=='G':
                values={k:v for k,v in {
                    'target_amount_krw':_get(inputs,p.get('target_input_field')),
                    'projected_goal_amount_krw':_get(data,p.get('amount_field')),
                    'funding_gap_krw':_get(data,p.get('gap_field')),
                    'goal_achieved':_get(data,p.get('achieved_field')),
                    'required_monthly_contribution_krw':_get(data,p.get('required_monthly_field')),
                    'achievement_pct':_get(data,p.get('achievement_field'))}.items() if v is not None}
                if not values: raise ValueError('EMPTY_GOAL_REFERENCE')
                view['goals'].append({'ref':deepcopy(p),'values':deepcopy(values)})
            elif kind=='A':
                matches=[r for r in rows(data.get('schedule')) if r.get('month')==p.get('month')]
                if len(matches)!=1: raise ValueError('INVALID_SNAPSHOT_MONTH')
                row=matches[0]; keys=[*rows(p.get('asset_fields')),p.get('total_assets_field'),p.get('debt_field'),p.get('net_worth_field')]
                view['asset_snapshots'].append({'ref':deepcopy(p),'values':{k:deepcopy(row[k]) for k in keys if isinstance(k,str) and k in row}})
            elif kind=='R':
                path=p['source_path'].split('.')
                if len(path)!=3 or path[:2]!=['data','roadmap']: raise ValueError('INVALID_ROADMAP_PATH')
                row=rows(data.get('roadmap'))[int(path[2])]
                if row.get('goal_ref')!=p.get('goal_ref'): raise ValueError('INVALID_ROADMAP_GOAL')
                view['roadmap'].append({'ref':deepcopy(p),'values':deepcopy(row)})
        except Exception as exc:
            # A malformed optional display reference does not invent chart data or suppress text.
            warnings.append({'source_task_id':tid,'kind':kind,'reason':type(exc).__name__})
    view['warnings']=warnings
    return view
