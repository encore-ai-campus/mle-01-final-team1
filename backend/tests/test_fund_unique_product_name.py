"""A looked-up product named without its institution still grounds the interest method.

Pure Fund input adaptation; no LLM, database or network. The catalogue index
shipped in config/ decides whether a bare product name is unambiguous.
"""
from decimal import Decimal
from urllib.parse import quote

from agent.node_agents.fund_agent.inputs.search_adapter import (
    _maturity_catalog, verified_maturity_interest,
)


def catalogue_product(predicate):
    products, _ = _maturity_catalog('savings')
    return next(p for p in products if predicate(p))


def rate_fact(product):
    pid = product['product_id']
    option = pid + ':202610:S:12:S'
    ref = lambda field: f'neo4j:RateOption:{quote(option, safe="")}#{field}'
    refs = ['fact:rate_options', ref('term_months'), ref('base_rate')]
    fact = {'field': 'rate_options', 'entity_ref': {'kind': 'product_id', 'id': pid},
            'target_name': product['product_name'], 'institution_name': product['institution_name'],
            'source_kind': 'catalog', 'status': 'verified', 'evidence_ref': 'fact:rate_options',
            'value': [{'rate_option_id': option, 'rate_type': '단리',
                       'term_months': {'value': 12, 'unit': 'month', 'evidence_ref': ref('term_months')},
                       'base_rate': {'value': 3.1, 'unit': '%/year', 'evidence_ref': ref('base_rate')}}]}
    return {'task/run/fact': {'fact': fact, 'evidence_refs': refs}}


def names():
    products, _ = _maturity_catalog('savings')
    owners = {}
    for p in products:
        owners.setdefault(p['product_name'].replace(' ', '').casefold(), set()).add(p['product_id'])
    return owners


def test_unique_name_without_institution_grounds_the_method():
    owners = names()
    product = catalogue_product(lambda p: len(owners[p['product_name'].replace(' ', '').casefold()]) == 1
                                and ' ' in p['product_name'])
    text = f"{product['product_name']}에 매달 20만 원씩 12개월 넣으면 기본금리 3.1%로 이자가 얼마야?"
    method, provenance = verified_maturity_interest(rate_fact(product), [text], 'savings', 12, Decimal('3.1'))
    assert method == 'simple' and provenance['source_kind'] == 'catalog'


def test_shared_name_still_needs_the_institution():
    owners = names()
    product = catalogue_product(lambda p: len(owners[p['product_name'].replace(' ', '').casefold()]) > 1)
    bare = f"{product['product_name']}에 매달 20만 원씩 12개월 넣으면 기본금리 3.1%로 이자가 얼마야?"
    assert verified_maturity_interest(rate_fact(product), [bare], 'savings', 12, Decimal('3.1')) is None
    named = f"{product['institution_name']} " + bare
    assert verified_maturity_interest(rate_fact(product), [named], 'savings', 12, Decimal('3.1'))[0] == 'simple'
