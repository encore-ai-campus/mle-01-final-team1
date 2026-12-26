"""A policy named without its generic ending ("사업", "지원") is the same policy.

Offline: the name query is patched; no database.
"""
from unittest.mock import patch

import agent.node_agents.search.retrieval as r
from agent.contracts.retrieval import name_matches


def policy(name):
    return {'kind': 'policy_name', 'name': name}


def fact(name):
    return {'target_name': name, 'institution_name': None}


def test_generic_policy_ending_may_be_left_out():
    for catalog in ('청년월세 지원사업', '청년월세 사업', '청년월세 지원'):
        assert name_matches(policy('청년월세'), fact(catalog))
        assert not name_matches(policy('청년월세'), fact(catalog), strict=True)


def test_rest_of_the_name_must_be_whole():
    assert not name_matches(policy('청년'), fact('청년월세 지원사업'))
    assert not name_matches(policy('월세'), fact('청년월세 지원'))
    assert not name_matches(policy('청년월세 특별'), fact('청년월세 지원'))


def test_products_keep_their_own_rule():
    assert not name_matches({'kind': 'product_name', 'name': '청년월세'}, fact('청년월세 지원'))


def test_a_named_ending_is_not_reinterpreted():
    # The user's own "지원" names a different ending; do not strip one side only.
    assert not name_matches(policy('청년월세 지원'), fact('청년월세 지원사업'))


def scanned(*names):
    return [{'scanned': 10, 'rows': [{'id': f'p{i}', 'name': n} for i, n in enumerate(names)]}]


def test_single_suffixed_candidate_is_identified():
    searcher = r.Phase2Neo4jSearcher(None)
    with patch.object(searcher, '_run', return_value=scanned('청년월세 지원사업')):
        candidates, status = searcher._identify('policy', policy('청년월세'))
    assert status == 'matched' and candidates[0]['id'] == 'p0'


def test_exact_name_wins_over_suffixed_one():
    searcher = r.Phase2Neo4jSearcher(None)
    with patch.object(searcher, '_run', return_value=scanned('청년월세 지원사업', '청년월세')):
        candidates, status = searcher._identify('policy', policy('청년월세'))
    assert status == 'matched' and candidates[0]['name'] == '청년월세'


def test_two_suffixed_candidates_stay_ambiguous():
    searcher = r.Phase2Neo4jSearcher(None)
    with patch.object(searcher, '_run', return_value=scanned('청년월세 지원사업', '청년월세 사업')):
        _, status = searcher._identify('policy', policy('청년월세'))
    assert status == 'ambiguous'
