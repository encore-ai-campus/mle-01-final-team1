"""정책명 앞에 지역을 붙여 불러도("구미 청년월세") 그 지역에 적용되는 정책 하나로 찾는다.

Offline: the name query and base fact lookup are patched; no database.
"""
from unittest.mock import patch

from agent.contracts.retrieval import fact_matches_target, name_matches
import agent.node_agents.search.retrieval as r

BOOK = {'source': 'test-fixture-only', 'nationwide_codes': [],
        'regions': {'47190': {'sido': '경상북도', 'sigungu': '구미시'},
                    '47130': {'sido': '경상북도', 'sigungu': '경주시'},
                    '26110': {'sido': '부산광역시', 'sigungu': '중구'}}}


def target(name):
    return {'kind': 'policy_name', 'name': name}


def searcher(answer):
    """answer(params) -> catalogue rows for one name query."""
    s = r.Phase2Neo4jSearcher(None, region_codebook=BOOK)
    calls = []

    def run(query, **params):
        calls.append(params)
        rows = answer(params)
        return [{'scanned': 10, 'rows': rows}]
    return s, run, calls


def catalogue(params):
    # 전체 이름 조회는 지역이 붙은 이름이라 찾지 못한다. 지역 코드로 거른 나머지 이름 조회만 맞는다.
    if params['name'] == '청년희망적금' and params['codes'] == ['47190']:
        return [{'id': 'gumi-1', 'name': '청년희망적금 사업'}]
    return []


def test_region_prefix_is_split_and_checked_against_the_region():
    s, run, calls = searcher(catalogue)
    with patch.object(s, '_run', side_effect=run):
        found, status = s._identify('policy', target('구미 청년희망적금'))
    assert status == 'matched' and found[0]['id'] == 'gumi-1'
    assert found[0]['region_label'] == '경상북도 구미시'
    assert calls[0]['codes'] == [] and calls[1]['codes'] == ['47190']


def test_unknown_leading_word_is_not_a_region():
    s, run, calls = searcher(catalogue)
    with patch.object(s, '_run', side_effect=run):
        _, status = s._identify('policy', target('든든 청년희망적금'))
    assert status == 'not_found' and len(calls) == 1


def test_policy_in_another_region_is_not_taken():
    s, run, _ = searcher(catalogue)
    with patch.object(s, '_run', side_effect=run):
        _, status = s._identify('policy', target('경주 청년희망적금'))
    assert status == 'not_found'


def test_two_policies_in_the_region_stay_ambiguous():
    rows = [{'id': 'b', 'name': '청년희망적금 사업'}, {'id': 'c', 'name': '청년희망적금 사업'}]
    s, run, _ = searcher(lambda p: rows if p['codes'] else [])
    with patch.object(s, '_run', side_effect=run):
        _, status = s._identify('policy', target('구미 청년희망적금'))
    assert status == 'not_found'


def test_products_are_not_region_split():
    s, run, calls = searcher(lambda p: [])
    with patch.object(s, '_run', side_effect=run):
        s._identify('product', {'kind': 'product_name', 'name': '구미 청년희망적금'})
    assert len(calls) == 1 and 'codes' not in calls[0]


def test_region_labelled_fact_matches_the_original_name():
    fact = {'target_name': '청년희망적금 사업', 'institution_name': '경상북도 구미시',
            'entity_ref': {'kind': 'policy_id', 'id': 'gumi-1'}}
    assert name_matches(target('구미 청년희망적금'), fact)
    assert fact_matches_target(target('구미 청년희망적금'), fact)
    # 지역 확인이 없는 사실에는 앞 단어를 떼어 맞추지 않는다.
    assert not name_matches(target('구미 청년희망적금'), {**fact, 'institution_name': None})
    assert not name_matches(target('경주 청년희망적금'), fact)


def test_name_fallback_labels_facts_and_revalidates():
    s = r.Phase2Neo4jSearcher(None, region_codebook=BOOK)
    spec = {'mode': 'facts', 'targets': [target('구미 청년희망적금')], 'fact_fields': ['policy_name']}
    request = {'domain': 'policy', 'search_spec': spec, 'fact_limit': {'max_targets': 10, 'max_records': 30}}
    fact = {'fact_id': 'policy_id:gumi-1:policy_name', 'entity_ref': {'kind': 'policy_id', 'id': 'gumi-1'},
            'field': 'policy_name', 'status': 'verified', 'value': '청년희망적금 사업',
            'source_kind': 'policy_record', 'evidence_ref': 'ref', 'target_name': '청년희망적금 사업'}
    identified = ([{'id': 'gumi-1', 'name': '청년희망적금 사업', 'region_label': '경상북도 구미시'}], 'matched')
    with patch.object(r.base.Neo4jSearcher, '_facts',
                      side_effect=[([], True, ['FACT_TARGET_MISSING_OR_AMBIGUOUS']), ([fact], False, [])]), \
            patch.object(s, '_identify', return_value=identified):
        facts, partial, warnings = s._facts(request)
    assert partial is False and 'FACT_TARGET_NORMALIZED_MATCH' in warnings
    assert facts[0]['institution_name'] == '경상북도 구미시'


def test_region_label_keeps_the_users_short_form():
    assert r.region_label('구미', ['47190'], BOOK) == '경상북도 구미시'
    assert r.region_label('경북 구미', ['47190'], BOOK) == '경상북도 구미시 (경북 구미)'
    assert r.with_region_label('일자리경제과', '경상북도 구미시') == '일자리경제과 · 경상북도 구미시'
