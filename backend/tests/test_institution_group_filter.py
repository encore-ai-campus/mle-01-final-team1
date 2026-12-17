"""'은행만' 같은 기관 권역 조건을 institution_group 필터로 처리한다.

그래프에 금감원 권역(financial_group)이 없어 기관명으로 판별하므로, 판별 규칙이
원천 데이터의 권역과 일치하는지도 함께 고정한다.
"""
import json
from pathlib import Path

import pytest

from agent.contracts.search_spec import SearchSpecError, institution_group, normalize_spec
from agent.node_agents.search.engine import _eligibility
from agent.node_agents.search.neo4j_searcher import product_hit
from agent.node_agents.search.validation import filter_and_order

PROCESSED = Path(__file__).resolve().parents[2] / 'data/processed'


@pytest.mark.parametrize('name', ['savings_products.json', 'deposit_products.json', 'loan_products.json'])
def test_name_rule_matches_source_financial_group(name):
    path = PROCESSED / name
    if not path.exists(): pytest.skip('processed catalog not available')
    records = json.loads(path.read_text(encoding='utf-8-sig'))['records']
    mismatched = {(r['institution_name'], r['financial_group']) for r in records
                  if institution_group(r['institution_name']) != r['financial_group']}
    assert not mismatched  # 새 권역(신협 등)이 생기면 판별 규칙을 갱신해야 한다


def test_institution_group_is_a_validated_product_filter():
    spec = normalize_spec('product', {'mode': 'recommendations', 'product_types': ['savings'],
                                      'filters': [{'field': 'institution_group', 'op': 'eq', 'value': 'bank'}]})
    assert spec['filters'] == [{'field': 'institution_group', 'op': 'eq', 'value': 'bank'}]
    with pytest.raises(SearchSpecError, match='SEARCH_SPEC_INVALID_INSTITUTION_GROUP'):
        normalize_spec('product', {'mode': 'recommendations', 'product_types': ['savings'],
                                   'filters': [{'field': 'institution_group', 'op': 'in', 'value': ['은행']}]})


def _hit(pid, institution, rate):
    row = {'id': pid, 'name': pid, 'kind': 'savings', 'institution_id': pid, 'institution_name': institution,
           'disclosure': {'disclosure_id': 'd' + pid, 'disclosure_month': '202611', 'disclosure_start_date': '2026-11-01'},
           'options': [{'rate_option_id': 'r' + pid, 'base_rate': rate, 'max_rate': rate, 'term_months': 12, 'rate_type': '복리',
                        'base_rate_basis': 'advertised_base_rate', 'max_rate_basis': 'advertised_max_rate'}]}
    h = product_hit(row, '2026-11-30')
    h['eligibility'] = _eligibility(h, {})
    return h


def test_bank_only_filter_keeps_banks_ahead_of_higher_rate_savings_banks():
    hits = [_hit('sb', '드림저축은행', 4.5), _hit('bk', '국민은행', 3.1), _hit('ins', '삼성생명보험주식회사', 3.0)]
    assert [h['key_attributes']['institution_group'] for h in hits] == ['savings_bank', 'bank', 'insurance']
    spec = {'mode': 'recommendations', 'product_types': ['savings'],
            'filters': [{'field': 'institution_group', 'op': 'eq', 'value': 'bank'}]}
    ordered, unknown, excluded = filter_and_order(hits, spec, 'product')
    assert [h['source_id'] for h in ordered] == ['bk'] and excluded == 2 and unknown == 0
