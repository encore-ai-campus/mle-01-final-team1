"""A stated residence district brings its local policies into a plain semantic search.

Offline: the Neo4j reads and embeddings are patched; a small codebook stands in.
"""
from unittest.mock import patch

import agent.node_agents.search.retrieval as r
from agent.contracts.search_spec import normalize_spec

BOOK = {'regions': {'47190': {'sido': '경상북도', 'sigungu': '구미시'},
                    '11440': {'sido': '서울특별시', 'sigungu': '마포구'}},
        'source': 'test', 'nationwide_codes': []}


def request(profile, query='청년 저축 지원', spec_extra=None):
    spec = normalize_spec('policy', {'mode': 'recommendations', 'semantic_query': query, **(spec_extra or {})})
    return {'domain': 'policy', 'objective': query, 'user_query': '', 'as_of': '2026-12-06', 'limit': 3,
            'profile_view': {'basic_profile': profile, 'financial_profile': {}},
            'search_spec': spec, 'search_criteria': {}}


def rows(*items):
    out, details = [], []
    for pid, regions in items:
        row = dict.fromkeys(r.base.POLICY_PREVIEW_FIELDS)
        row.update(id=pid, name=pid, score=0.9)
        out.append(row)
        details.append({**row, 'evidence': [], 'benefits': [], 'regions': regions, 'institutions': []})
    return out, details


GUMI = {'age': 28, 'region_sido': '경상북도', 'region_sigungu': '구미시'}


def test_residence_codes_need_a_resolved_district():
    searcher = r.Phase2Neo4jSearcher(None, region_codebook=BOOK)
    assert searcher._residence_codes(request(GUMI)) == ['47190']
    # The district alone resolves when the codebook lists it in one province.
    assert searcher._residence_codes(request({'region_sigungu': '구미시'})) == ['47190']
    assert searcher._residence_codes(request({'region_sido': '경상북도'})) == []
    assert searcher._residence_codes(request({})) == []
    assert r.Phase2Neo4jSearcher(None)._residence_codes(request(GUMI)) == []


def test_semantic_search_adds_the_residence_local_policy():
    searcher = r.Phase2Neo4jSearcher(None, region_codebook=BOOK)
    national, _ = rows(('nationwide-1', ['47190', '11440']))
    local, _ = rows(('gumi-worker-card', ['47190']))
    _, details = rows(('nationwide-1', ['47190', '11440']), ('gumi-worker-card', ['47190']))
    with patch.object(searcher, '_vector_rows', return_value=(national, False)), \
         patch.object(searcher, '_local_vector_rows', return_value=(local, False)) as channel, \
         patch.object(searcher, '_run', return_value=details):
        hits, _, _, warnings = searcher._policies(request(GUMI))
    channel.assert_called_once_with(['47190'])
    assert 'gumi-worker-card' in [h['source_id'] for h in hits]
    assert 'POLICY_RESIDENCE_LOCAL_CHANNEL' in warnings


def test_residence_is_not_a_target_region():
    # Without a target region, a candidate of another area is not removed by the channel;
    # its region_match records the difference for the selector.
    searcher = r.Phase2Neo4jSearcher(None, region_codebook=BOOK)
    national, _ = rows(('mapo-only', ['11440']))
    local, _ = rows(('gumi-worker-card', ['47190']))
    _, details = rows(('mapo-only', ['11440']), ('gumi-worker-card', ['47190']))
    with patch.object(searcher, '_vector_rows', return_value=(national, False)), \
         patch.object(searcher, '_local_vector_rows', return_value=(local, False)), \
         patch.object(searcher, '_run', return_value=details):
        hits, _, _, _ = searcher._policy_lexical(request(GUMI), 'hybrid', residence_codes=['47190'])
    assert all('retrieval_target_area' not in h['key_attributes'] for h in hits)


def test_unknown_residence_keeps_the_plain_semantic_path():
    searcher = r.Phase2Neo4jSearcher(None, region_codebook=BOOK)
    with patch.object(r.base.Neo4jSearcher, '_policies', return_value=(['plain'], False, False, [])) as plain, \
         patch.object(searcher, '_policy_lexical') as lexical:
        assert searcher._policies(request({'age': 28}))[0] == ['plain']
    plain.assert_called_once()
    lexical.assert_not_called()


def test_named_lookup_does_not_use_residence():
    searcher = r.Phase2Neo4jSearcher(None, region_codebook=BOOK)
    spec = normalize_spec('policy', {'mode': 'facts', 'targets': [{'kind': 'policy_name', 'name': '구미 청년 카드'}],
                                     'fact_fields': ['policy_name']})
    assert searcher._residence_codes({**request(GUMI), 'search_spec': spec}) == []
