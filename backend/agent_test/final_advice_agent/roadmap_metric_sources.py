"""Evaluation-only source projection for Fund roadmap values (no recalculation)."""
from collections import Counter
from decimal import Decimal, InvalidOperation


def fund_metric_source_rows(out):
    data = out.get('data') or {}
    yield from data.get('metrics') or []
    if data.get('result_schema_version') != 'fund.v3':
        return
    records = data.get('calculations') or []
    aliases = Counter(r.get('alias') for r in records if isinstance(r, dict) and isinstance(r.get('alias'), str))
    for r in records:
        if not isinstance(r, dict) or r.get('status') != 'completed':
            continue
        alias, ev = r.get('alias'), r.get('evidence_ref')
        if not isinstance(alias, str) or not alias or aliases[alias] != 1 or not isinstance(ev, str) or ev not in (out.get('evidence_refs') or []):
            continue
        proof = (data.get('calculation_evidence') or {}).get(ev) or {}
        if (proof.get('result_alias') != alias or proof.get('tool') != r.get('tool')
                or not isinstance(proof.get('inputs'), dict)):
            continue
        rows = (r.get('data') or {}).get('roadmap')
        if not isinstance(rows, list) or not isinstance(data.get('as_of'), str) or not data['as_of']:
            continue
        kind = 'assumed' if out.get('scenario_id') is not None or any(
            isinstance(p, dict) and p.get('value_kind') == 'assumed' for p in r.get('provenance', [])) else 'planned'
        for idx, row in enumerate(rows):
            if not isinstance(row, dict) or not isinstance(row.get('goal_ref'), str) or not row['goal_ref'].strip():
                continue
            for name, value in row.items():
                if not name.endswith(('_krw', '_months', '_pct')) or type(value) not in (int, float, str, Decimal):
                    continue
                try:
                    numeric = Decimal(str(value))
                    if not numeric.is_finite() or abs(numeric) > Decimal('1e18'):
                        continue
                except (InvalidOperation, ValueError):
                    continue
                unit = ('KRW/month' if name.startswith('monthly_') or name == 'required_monthly_contribution_krw'
                        else 'KRW' if name.endswith('_krw') else 'month' if name.endswith('_months') else '%')
                yield {'name': name, 'value': value, 'unit': unit, 'scenario_id': out.get('scenario_id'),
                       'goal_ref': row['goal_ref'], 'source_path': f'data.roadmap.{idx}.{name}',
                       'as_of': data['as_of'], 'value_kind': kind, 'evidence_ref': ev,
                       'calculation_alias': alias}
