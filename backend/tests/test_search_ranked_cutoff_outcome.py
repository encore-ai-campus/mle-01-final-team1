"""순위 상위 검토 예산을 다 본 뒤 후보가 슬롯보다 적은 것은 partial이 아니다.

Offline: Neo4j I/O and the review model are fakes.
"""
from unittest.mock import patch

from agent.node_agents.financial_product_agent.financial_product_agent_main import build_financial_product_agent
from agent.node_agents.policy_agent.policy_agent_main import build_policy_agent
from agent.node_agents.search import retrieval as r
from tests.test_search_agent_stability import FakeNeo4j, fixed_agent, payload, policy, product


def pick(count):
    def selector(context):
        chosen = context['hits'][:count]
        return {'mode': 'recommendations' if chosen else 'no_match', 'needed_fields': [],
                'selected': [{'source_id': h['source_id'], 'reason': 'fixture reason',
                              'review_checks': [], 'constraint_checks': []} for h in chosen]}
    return selector


def run_products(count):
    db = FakeNeo4j([product(f'p{i:02}', rate=5 - i / 100) for i in range(15)])
    agent = fixed_agent(build_financial_product_agent, db, pick(count))
    return agent.invoke(payload('product', {'mode': 'recommendations', 'product_types': ['savings']}))


def test_fewer_matches_after_full_ranked_review_is_found():
    result = run_products(1)
    assert result['status'] == 'completed', result
    assert len(result['data']['candidates']) == 1
    assert result['data']['search_meta']['outcome'] == 'found'
    assert 'REVIEW_POOL_EXHAUSTED' not in result['warnings']
    # 잘린 검토 범위는 경고로 남는다.
    assert 'REVIEW_POOL_LIMITED_TO_TOP_10' in result['warnings']


def test_nothing_selected_from_a_cut_pool_stays_partial():
    result = run_products(0)
    assert result['data']['search_meta']['outcome'] == 'partial'
    assert 'REVIEW_POOL_EXHAUSTED' in result['warnings']


def test_pool_trimmed_for_size_with_shortfall_stays_partial():
    rows = [policy(f'policy-{i}', 0.9 - i / 100) for i in range(3)]
    db = FakeNeo4j(policies=rows)

    def search(request):
        found = db(request)
        for hit in found['hits']:
            hit['key_attributes']['fixture_blob'] = 'x' * 30000
        return found
    agent = fixed_agent(build_policy_agent, search, pick(1))
    result = agent.invoke(payload('policy', {'mode': 'recommendations', 'semantic_query': '취업 준비 지원'}))
    assert 'REVIEW_POOL_TRIMMED_FOR_SIZE' in result['warnings']
    assert result['data']['search_meta']['outcome'] == 'partial'


def test_found_shortfall_with_an_unrelated_partial_retrieval_stays_partial():
    db = FakeNeo4j([product(f'p{i:02}', rate=5 - i / 100) for i in range(15)])

    def search(request):
        found = db(request)
        return {**found, 'outcome': 'partial', 'warnings': [*found['warnings'], 'CATALOG_DETAIL_MISSING']}
    agent = fixed_agent(build_financial_product_agent, search, pick(1))
    result = agent.invoke(payload('product', {'mode': 'recommendations', 'product_types': ['savings']}))
    assert result['data']['search_meta']['outcome'] == 'partial'


def lexical(count, limit=10):
    rows = [policy(f'q{i:02}', 0.9 - i / 1000) for i in range(count)]
    searcher = r.Phase2Neo4jSearcher(None)
    kw = [{**row, 'area': 1} for row, _ in rows]
    details = {row['id']: detail for row, detail in rows}
    request = {'domain': 'policy', 'objective': '', 'user_query': '', 'as_of': '2026-12-02', 'limit': limit,
               'profile_view': {'basic_profile': {}, 'financial_profile': {}},
               'search_spec': {'mode': 'recommendations', 'semantic_query': '취업 지원',
                               'retrieval': {'keywords': {'required': [], 'preferred': ['취업']}}},
               'search_criteria': {}}
    with patch.object(searcher, '_lexical_rows', return_value=(kw, False, [])), \
            patch.object(r.base, '_detail_map', return_value=details), \
            patch.object(searcher, '_run', return_value=[]):
        return searcher._policy_lexical(request, 'keyword')


def test_lexical_ranked_cutoff_is_not_a_partial_retrieval():
    hits, partial, _, warnings = lexical(14)
    assert len(hits) == 10
    assert 'POLICY_REVIEW_POOL_LIMITED' in warnings
    assert partial is False
