"""Transport optimization must not change identities or calculation authority."""
from copy import deepcopy
import json

import pytest

from agent.consultation.scope import deterministic_calls, DEPOSIT_RESERVE_PRINCIPAL_OBJECTIVE
from agent.model_context import advice_view, product_review_view
from agent.node_agents.fund_agent import run_fund_agent
from tests.test_savings_principal_check_direct import INPUTS, _request, _row


def test_evidence_mapping_is_local_and_leaves_text_untouched():
    refs = ['neo4j:ProductDisclosure:111#term', 'neo4j:ProductDisclosure:222#term']
    hits = [{'source_id': str(i), 'evidence_refs': [ref],
             'review_text': [{'text': ref, 'evidence_ref': ref}]} for i, ref in enumerate(refs)]
    doc = {'hits': hits}
    original = deepcopy(doc)
    compact, codes = product_review_view(doc)
    assert doc == original
    assert codes.rewrite(compact, {'evidence_refs', 'evidence_ref'}, restore=True) == doc
    assert compact['hits'][0]['review_text'][0]['text'] == refs[0]
    assert len(json.dumps(compact)) < len(json.dumps(doc))
    assert codes.forward[refs[0]] != codes.forward[refs[1]]
    checks = [{'evidence_ref': codes.forward[refs[1]], 'quote': 'ev2'}, {'evidence_ref': 'unknown'}]
    assert codes.rewrite(checks, {'evidence_ref'}, restore=True) == [
        {'evidence_ref': refs[1], 'quote': 'ev2'}, {'evidence_ref': 'unknown'}]
    assert product_review_view({'hits': [{'evidence_refs': ['ev1', refs[0]]}]})[1].forward == {}


def test_advice_scope_links_are_consistent_and_citation_ids_survive():
    task = 'candidate__' + '1' * 32
    run = 'run_' + 'a' * 32
    ref = f'search/{run}/product:1'
    context = {'objective_coverage': {'tasks': [{'task_id': task, 'run_id': run}]},
               'condition_assessments': {ref: {'eligible': False}},
               'references': [{'ref': 'M0001', 'candidate_ref': ref, 'source_task_id': task,
                               'source_run_id': run, 'value': 1245, 'unit': 'KRW'}],
               'question': task}
    view = advice_view(context)
    item = view['references'][0]
    assert item['candidate_ref'] in view['condition_assessments']
    assert not view['condition_assessments'][item['candidate_ref']]['eligible']
    assert item['source_task_id'] == view['objective_coverage']['tasks'][0]['task_id'] != task
    assert item['source_run_id'] == view['objective_coverage']['tasks'][0]['run_id'] != run
    assert (item['ref'], item['value'], item['unit']) == ('M0001', 1245, 'KRW')
    assert context['references'][0]['candidate_ref'] == ref and view['question'] == task


@pytest.mark.parametrize('task', ['principal_check', 'saving_recommendation__principal_check',
                                   'product_policy_combination__principal_check'])
def test_scoped_months_from_form_use_verified_calculation_without_model(task):
    req = _request({**INPUTS, 'term_months': _row(18, '18')}, task_id=task)
    out = run_fund_agent(req, model=None)
    calc, = out['data']['calculations']
    assert calc['data']['principal_krw'] == 5_400_000
    assert all(p['ref'].startswith('consultation.') for p in calc['provenance'])
    req['consultation_inputs']['term_months']['quote'] = '19'
    assert deterministic_calls(req) is None


def test_reserve_requires_consistent_derived_amount_and_scope():
    inputs = {'deposit_total_krw': _row(8000000, '800만원'),
              'emergency_reserve_krw': _row(2500000, '250만원'),
              'deposit_principal_krw': {'value': 5500000, 'source': 'derived', 'source_turn_id': 't2',
                                        'derivation': 'deposit_total_minus_reserve',
                                        'derived_from': ['deposit_total_krw', 'emergency_reserve_krw']}}
    req = _request(inputs, task_id='deposit_allocation__principal_check')
    assert deterministic_calls(req) is None
    req['objective'] = DEPOSIT_RESERVE_PRINCIPAL_OBJECTIVE
    req['user_query'] = '800만원에서 비상금 250만원을 빼고 예금에 넣으려고 해요.'
    out = run_fund_agent(req, model=None)
    assert out['data']['calculations'][0]['data']['principal_krw'] == 5500000
    for change in ({'scenario_id': 'other'}, {'task_id': 'unknown__principal_check'},
                   {'candidate_scope': {'candidate_ref': 'unverified'}}):
        assert deterministic_calls({**req, **change}) is None
    inputs['deposit_principal_krw']['value'] = 5600000
    assert deterministic_calls(req) is None


@pytest.mark.parametrize('wrong_owner', [False, True])
def test_real_selector_contract_checks_original_evidence(monkeypatch, wrong_owner):
    from agent.node_agents.search.selector import OpenAISelector, LiveReviewError
    refs = ['neo4j:ProductDisclosure:111#term', 'neo4j:ProductDisclosure:222#term']
    ctx = {'domain': 'product', 'profile_view': {},
           'hits': [{'source_id': str(i), 'eligibility': {'status': 'eligible'}, 'evidence_refs': [ref]}
                    for i, ref in enumerate(refs)]}
    selector = OpenAISelector('test', 'test')

    def reply(request, domain, **kwargs):
        view = json.loads(json.loads(request.data)['input'])
        alias = view['hits'][int(wrong_owner)]['evidence_refs'][0]
        assert alias not in refs
        selected = {'source_id': '0', 'reason': '조건 확인', 'constraint_checks': [],
                    'review_checks': [{'condition': '가입 자격', 'evidence_ref': alias}]}
        decision = {'mode': 'recommendations', 'selected': [selected], 'needed_fields': []}
        return {'status': 'completed', 'output': [{'type': 'function_call', 'name': 'select_search_results',
                                                   'arguments': json.dumps(decision)}]}

    monkeypatch.setattr(selector, '_send', reply)
    if wrong_owner:
        with pytest.raises(LiveReviewError):
            selector(ctx)
    else:
        assert selector(ctx)['selected'][0]['review_checks'][0]['evidence_ref'] == refs[0]


def test_internal_keys_preserve_option_grouping_and_native_values():
    disclosure = 'fss:saving:bank:product:202610'
    options = [{'rate_option_id': disclosure + suffix, 'disclosure_id': disclosure,
                'base_rate': {'value': 4.2, 'unit': '%/year', 'evidence_ref': 'ev1'}}
               for suffix in (':12', ':24')]
    hit = {'source_id': disclosure, 'evidence_refs': ['ev1'],
           'key_attributes': {'rate_options': options}}
    context = {'hits': [hit, deepcopy(hit)]}
    original = deepcopy(context)
    view, _ = product_review_view(context)
    assert context == original
    assert view['hits'][0] == view['hits'][1]
    assert view['hits'][0]['source_id'] == disclosure
    a, b = view['hits'][0]['key_attributes']['rate_options']
    assert a['rate_option_id'] != b['rate_option_id']
    assert a['disclosure_id'] == b['disclosure_id'] != disclosure
    assert a['base_rate'] == b['base_rate'] == options[0]['base_rate']


def test_advice_metadata_aliases_do_not_change_citations_or_evidence_text():
    evidence = 'neo4j:RateOption:original#base_rate'
    task = 'candidate__' + 'b' * 32
    context = {'references': [{'ref': 'M0001', 'evidence_refs': [evidence], 'value': 0}],
               'objective_coverage': {'tasks': [{'task_id': task}, {'dependency_task_ids': [task]}]},
               'condition_assessments': {'A': {'evidence_ref': evidence, 'text': evidence}}}
    view = advice_view(context)
    item = view['condition_assessments']['A']
    assert item['text'] == evidence != item['evidence_ref']
    assert view['references'] == [{'ref': 'M0001', 'evidence_refs': [item['evidence_ref']], 'value': 0}]
    a, b = view['objective_coverage']['tasks']
    assert a['task_id'] == b['dependency_task_ids'][0] != task
    assert advice_view({'evidence_refs': ['meta1', evidence]}) == {'evidence_refs': ['meta1', evidence]}
