"""A product maturity summed into a compared strategy total is not a separate comparison limit."""
from types import SimpleNamespace

from agent.node_agents.final_advice_agent.tools.comparison import compare_if_needed


def _metric(task, sid, alias, tool, name, value, inputs, **internal):
    payload = {'metric_id': f'{task}:{alias}:{name}', 'source_task_id': task, 'scenario_id': sid, 'name': name,
               'value': value, 'unit': 'KRW', 'value_kind': 'assumed', 'as_of': '2026-12-01', 'amount_basis': 'gross'}
    return {'kind': 'M', 'payload': payload, 'internal': {'tool': tool, 'inputs': inputs, 'alias': alias, **internal}}


def _resolved(summed=True):
    # keep: a 36-month contract with 24 months elapsed -> matures at the 12-month horizon.
    # switch: a new 12-month savings plus a re-deposit; both summed into the strategy total.
    savings = {'monthly_contribution_krw': 400_000, 'contribution_timing': 'beginning',
               'interest_type': 'simple', 'compounds_per_year': None, 'tax_rate_pct': None}
    keep_pos = {'position_aliases': ['keep_maturity']} if summed else {}
    switch_pos = {'position_aliases': ['switch_deposit', 'switch_savings']} if summed else {}
    rows = [
        _metric('keep', 'keep', 'keep_maturity', 'calculate_savings_maturity', 'gross_maturity_krw', 14_800_000,
                {**savings, 'term_months': 36}),
        _metric('switch', 'switch', 'switch_savings', 'calculate_savings_maturity', 'gross_maturity_krw', 4_850_000,
                {**savings, 'term_months': 12}),
        _metric('keep', 'keep', 'keep_total', 'calculate_strategy_assets', 'projected_total_assets_krw', 14_800_000,
                {'horizon_months': 12, 'principal_krw': 14_400_000}, **keep_pos),
        _metric('switch', 'switch', 'switch_total', 'calculate_strategy_assets', 'projected_total_assets_krw', 14_700_000,
                {'horizon_months': 12, 'principal_krw': 14_400_000}, **switch_pos),
    ]
    return SimpleNamespace(info_template=None, intent={}, blocked={}, omissions=[], baseline_ref=None,
                           scenarios=[{'id': 'keep', 'label': '유지', 'horizon_months': 12},
                                      {'id': 'switch', 'label': '전환', 'horizon_months': 12}],
                           items={f'M{i}': row for i, row in enumerate(rows)})


def test_summed_position_term_is_not_reported_as_comparison_limit():
    out = compare_if_needed(_resolved())
    assert out['status'] == 'comparable_metrics'
    assert [r['name'] for r in out['rows']] == ['projected_total_assets_krw']
    assert out['rows'][0]['differences'][0]['value'] == -100_000
    assert not any('원본 계산 기간' in w for w in out['warnings'])


def test_unsummed_maturity_period_difference_is_still_reported():
    out = compare_if_needed(_resolved(summed=False))
    assert out['status'] == 'comparable_metrics'
    assert any('원본 계산 기간이 공통 평가 기간과 일치하지 않습니다' in w for w in out['warnings'])
