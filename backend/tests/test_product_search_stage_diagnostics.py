"""Search diagnostics must never change the returned product set or evidence."""
from agent.node_agents.search.validation import filter_and_order
from tests.test_savings_search_ranking import _rate, _savings, _spec
from tests.test_session_snapshot_diagnostics import noted, turn


def test_product_rejection_counts_do_not_change_results():
    accepted = _savings('accepted', [_rate('accepted-12', 12, 4.5)])
    term_mismatch = _savings('wrong-term', [_rate('wrong-term-24', 24, 4.5)])
    rate_unknown = _savings('unknown-rate', [_rate('unknown-rate-12', 12, None)])
    expired = _savings('expired', [_rate('expired-12', 12, 5.0)], end_date='2026-10-30')
    limit = _savings('limit', [_rate('limit-12', 12, 5.0)])
    limit['key_attributes']['monthly_limit_krw'] = {'value': 100_000, 'unit': 'KRW'}
    hits = [accepted, term_mismatch, rate_unknown, expired, limit]
    expected = filter_and_order(hits, _spec(), 'product', monthly_contribution=300_000)
    diagnostics = {}
    actual = filter_and_order(hits, _spec(), 'product', monthly_contribution=300_000, diagnostics=diagnostics)
    assert actual == expected
    assert [hit['source_id'] for hit in actual[0]] == ['accepted']
    assert diagnostics == {'accepted': 1, 'option_mismatch': 1, 'option_or_sort_unknown': 1,
                           'expired': 1, 'monthly_limit': 1}
    assert sum(diagnostics.values()) == len(hits)


def test_skipped_task_keeps_compact_summary_but_not_verified_replay():
    snapshot, call = noted(turn(status='skipped'))
    assert snapshot['summary'] == '요약'
    assert 'verified_state' not in snapshot
    assert call.kwargs['compact_snapshot_retained'] is True
    assert call.kwargs['verified_state_retained'] is False
