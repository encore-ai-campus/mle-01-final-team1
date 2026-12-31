"""사는 곳을 모르는 정책 추천은 전국형 채널을 읽는다."""
from agent.node_agents.search import neo4j_searcher as n
from tests.test_search_agent_stability import FakeNeo4j, payload


def test_unknown_residence_reads_the_nationwide_channel_not_the_global_ann():
    db = FakeNeo4j(policies=[])
    db({'domain': 'policy', 'as_of': '2026-11-30', 'limit': 3,
        'profile_view': {'basic_profile': {'age': 28}, 'financial_profile': {}},
        'search_spec': payload('policy', {'mode': 'recommendations', 'semantic_query': '구직 지원'})['search_spec']})
    queries = [q for q, _ in db.calls]
    assert n.POLICY_NATIONWIDE_VECTOR in queries and n.POLICY_VECTOR not in queries
