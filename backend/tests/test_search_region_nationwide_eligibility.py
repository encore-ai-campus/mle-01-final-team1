"""전국형 채널(사는 곳 미상)과 공식 정책 키워드 채널."""
import json

import pytest

from agent.node_agents.search import neo4j_searcher as n
from agent.node_agents.search import policy_keywords as pk
from agent.node_agents.search import retrieval as r
from tests.test_search_agent_stability import FakeNeo4j, payload


def test_unknown_residence_reads_the_nationwide_channel_not_the_global_ann():
    db = FakeNeo4j(policies=[])
    db({'domain': 'policy', 'as_of': '2026-11-30', 'limit': 3,
        'profile_view': {'basic_profile': {'age': 28}, 'financial_profile': {}},
        'search_spec': payload('policy', {'mode': 'recommendations', 'semantic_query': '구직 지원'})['search_spec']})
    queries = [q for q, _ in db.calls]
    assert n.POLICY_NATIONWIDE_VECTOR in queries and n.POLICY_VECTOR not in queries


@pytest.fixture
def keyword_index(tmp_path, monkeypatch):
    # 넓은 키워드(광범위)는 20건 중 6건에 붙어 채널에서 빠지고, 좁은 키워드만 쓰인다.
    policies = {f'P{i}': ['광범위'] for i in range(5)}
    policies.update({'P5': ['양육'], 'P6': ['양육', '광범위'], 'P7': ['창업자금'], **{f'Q{i}': [] for i in range(12)}})
    path = tmp_path / 'kw.json'
    path.write_text(json.dumps({'schema_version': 1, 'vocabulary': {'광범위': 6, '양육': 2, '창업자금': 1},
                                'policies': policies}, ensure_ascii=False), encoding='utf-8')
    monkeypatch.setattr(pk, 'INDEX_FILE', path)
    pk._index.cache_clear()
    yield
    pk._index.cache_clear()


def test_keyword_index_skips_broad_and_unknown_words(keyword_index):
    assert pk.selective_keywords() == ['양육', '창업자금']
    assert pk.policies_with(['양육', '광범위', '없는말']) == ['P5', 'P6']
    assert pk.policies_with(['광범위']) == []


def test_missing_keyword_index_disables_the_channel(tmp_path, monkeypatch):
    monkeypatch.setattr(pk, 'INDEX_FILE', tmp_path / 'none.json')
    pk._index.cache_clear()
    try:
        assert pk.selective_keywords() == [] and pk.policies_with(['양육']) == []
    finally:
        pk._index.cache_clear()


class _Stats:
    query_vector = [0.1, 0.2]


def _tag_searcher(rows):
    s = object.__new__(r.Phase2Neo4jSearcher)
    s._stats = _Stats()
    s.region_codebook = {'nationwide_codes': ['00000']}
    s.calls = []
    def run(query, **kw):
        s.calls.append((query, kw))
        return rows
    s._run = run
    return s


def _row(pid, codes, score=0.5):
    return {'id': pid, 'name': pid, 'codes': codes, 'score': score}


def test_tag_channel_keeps_own_region_and_nationwide_but_not_other_regions():
    rows = [_row('own', ['31010']), _row('all', []), _row('nation', ['00000']),
            _row('wide', [str(i) for i in range(r.POLICY_NATIONWIDE_REGION_MIN)]), _row('other', ['26010'])]
    s = _tag_searcher(rows)
    out, area, _ = s._tag_vector_rows(['own', 'all', 'nation', 'wide', 'other'], ['31010'], False)
    assert [x['id'] for x in out] == ['own', 'all', 'nation', 'wide']
    assert area == {'own': 0, 'all': 2, 'nation': 2, 'wide': 2}
    assert all('codes' not in x for x in out)
    assert s.calls[0][0] is r.POLICY_TAG_VECTOR


def test_tag_channel_drops_local_only_policies_when_residence_unknown():
    s = _tag_searcher([_row('local', ['26010']), _row('all', [])])
    out, area, _ = s._tag_vector_rows(['local', 'all'], [], True)
    assert [x['id'] for x in out] == ['all'] and area == {'all': 2}
