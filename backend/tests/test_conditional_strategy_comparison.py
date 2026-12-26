"""Keep conditional comparisons when a public termination lookup is empty."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from agent.consultation.scope import SWITCH_WARNING
from agent.node_agents.final_advice_agent.scenario_synthesis.conditional_comparison import allows_conditional_comparison


def fixture(outcome='partial'):
    state = {'execution_plan': {'tasks': [
        {'task_id': 'facts', 'agent': 'product', 'scenario_id': 'switch',
         'search_spec': {'mode': 'facts', 'targets': [{'kind': 'product_name', 'name': 'test'}],
                         'fact_fields': ['early_termination_terms', 'additional_note', 'rate_options', 'eligible_member']},
         'depends_on': []},
        {'task_id': 'keep', 'agent': 'fund', 'depends_on': []},
        {'task_id': 'switch', 'agent': 'fund', 'depends_on': ['facts']},
    ]}}
    # The real SearchEngine emits partial + FACTS_INCOMPLETE_OR_AMBIGUOUS
    # for a requested target with no returned facts, even after raw no_match.
    facts = {'status': 'completed', 'data': {'mode': 'facts', 'facts': [], 'candidates': [],
             'search_meta': {'outcome': outcome, 'candidate_limit': 0, 'retrieved_count': 0,
                             'reviewed_count': 0, 'selected_count': 0, 'unknown_filter_count': 0,
                             'excluded_count': 0, 'fact_count': 0}},
             'warnings': ['FACTS_INCOMPLETE_OR_AMBIGUOUS'] if outcome == 'partial' else [],
             'needed_fields': [], 'evidence_refs': []}
    resolved = SimpleNamespace(blocked={}, omissions=[], outcomes=[
        {'source_task_id': 'facts', 'agent': 'product', 'outcome': outcome, 'mode': 'facts'}],
        accepted={'facts': facts, 'keep': {}, 'switch': {'warnings': [SWITCH_WARNING]}})
    comparison = {'kind': 'scenario', 'status': 'comparable_metrics', 'rows': [
        {'tool': 'calculate_strategy_assets', 'cells': [
            {'metric': {'source_task_id': 'keep'}}, {'metric': {'source_task_id': 'switch'}}]}]}
    hierarchy = {'synthesis': {'native_contract': 'validated', 'coverage': 'partial', 'ranking_authorized': False},
                 'branches': [{'status': 'completed'}, {'status': 'partial'}]}
    return state, resolved, comparison, hierarchy


@pytest.mark.parametrize('outcome', ['no_match', 'partial'])
def test_canonical_assumption_and_empty_facts_gap_are_conditional_only(outcome):
    args = fixture(outcome)
    before = deepcopy(args[3])
    assert allows_conditional_comparison(*args)
    assert args[3] == before  # no coverage promotion, no ranking


def test_missing_fund_or_failed_search_never_authorizes_comparison():
    state, resolved, comparison, hierarchy = fixture()
    resolved.blocked['keep'] = 'REVIEW_NOT_PASSED'
    assert not allows_conditional_comparison(state, resolved, comparison, hierarchy)
    resolved.blocked.clear()
    resolved.outcomes[0]['outcome'] = 'error'
    assert not allows_conditional_comparison(state, resolved, comparison, hierarchy)
    resolved.outcomes[0]['outcome'] = 'partial'
    resolved.outcomes[0]['mode'] = 'recommendations'
    assert not allows_conditional_comparison(state, resolved, comparison, hierarchy)


def test_unrelated_gap_or_noncanonical_estimate_is_not_authorized():
    state, resolved, comparison, hierarchy = fixture()
    state['execution_plan']['tasks'][-1]['depends_on'] = []
    assert not allows_conditional_comparison(state, resolved, comparison, hierarchy)
    state['execution_plan']['tasks'][-1]['depends_on'] = ['facts']
    resolved.accepted['switch']['warnings'] = []
    assert not allows_conditional_comparison(state, resolved, comparison, hierarchy)


def test_identity_and_coverage_rejections_stay_closed():
    state, resolved, comparison, hierarchy = fixture()
    hierarchy['synthesis']['native_contract'] = 'identity_or_coverage_rejected'
    assert not allows_conditional_comparison(state, resolved, comparison, hierarchy)
    hierarchy['synthesis']['native_contract'] = 'validated'
    hierarchy['branches'][1]['unaccepted_task_ids'] = ['switch']
    assert not allows_conditional_comparison(state, resolved, comparison, hierarchy)


@pytest.mark.parametrize('change', ['conflicting_facts', 'dropped_facts', 'missing_marker',
                                    'candidate_count', 'evidence', 'unaccepted', 'wrong_fact_type',
                                    'unsupported_scope', 'native_incompatible', 'unrelated_warning'])
def test_partial_must_be_exact_empty_termination_facts_gap(change):
    state, resolved, comparison, hierarchy = fixture()
    out = resolved.accepted['facts']
    if change == 'conflicting_facts':
        out['data']['facts'] = [{'status': 'conflicting'}]
    elif change == 'dropped_facts':
        out['warnings'].append('SEARCH_FACTS_DROPPED')
    elif change == 'missing_marker':
        out['warnings'] = []
    elif change == 'candidate_count':
        out['data']['search_meta']['retrieved_count'] = 1
    elif change == 'evidence':
        out['evidence_refs'] = ['unexpected']
    elif change == 'unaccepted':
        del resolved.accepted['facts']
    elif change == 'wrong_fact_type':
        state['execution_plan']['tasks'][0]['search_spec']['fact_fields'] = ['rate_options']
    elif change == 'unsupported_scope':
        resolved.outcomes[0]['outcome'] = 'unsupported_scope'
        out['data']['search_meta']['outcome'] = 'unsupported_scope'
    elif change == 'native_incompatible':
        comparison['status'] = 'not_comparable'
    elif change == 'unrelated_warning':
        out['warnings'].append('REVIEW_POOL_EXHAUSTED')
    assert not allows_conditional_comparison(state, resolved, comparison, hierarchy)


def _fact(field, value, ref, entity='fss:saving:0000001:9001'):
    return {'fact_id': f'product:{entity}:{field}', 'entity_ref': {'kind': 'product_id', 'id': entity},
            'field': field, 'status': 'verified', 'source_kind': 'catalog', 'value': value,
            'evidence_ref': ref, 'target_name': 'test', 'as_of': '2026-10-01'}


def found_record_fixture():
    """The named public record exists; only the personal termination terms are absent."""
    state, resolved, comparison, hierarchy = fixture()
    facts = [_fact('product_name', 'test', 'p|name'), _fact('additional_note', '중도해지 6개월 이상 1.5%', 'p|note'),
             _fact('rate_options', [{'rate_option_id': 'o1'}], 'p|rates'), _fact('eligible_member', '제한없음', 'p|member')]
    out = resolved.accepted['facts']
    out['data']['facts'] = facts
    out['data']['search_meta']['fact_count'] = len(facts)
    out['evidence_refs'] = ['p|name', 'p|note', 'p|rates', 'p|member']
    out['warnings'] = ['DIRECT_GRAPH_PROPERTY_EVIDENCE_REFS', 'FACTS_INCOMPLETE_OR_AMBIGUOUS']
    return state, resolved, comparison, hierarchy


def test_found_public_record_without_personal_termination_terms_is_conditional_only():
    args = found_record_fixture()
    before = deepcopy(args[3])
    assert allows_conditional_comparison(*args)
    assert args[3] == before


@pytest.mark.parametrize('change', ['other_field_missing', 'second_record', 'unverified', 'no_marker',
                                    'unrelated_warning', 'fact_count', 'no_match_outcome', 'ref_not_listed'])
def test_found_public_record_gap_must_be_only_personal_terms(change):
    state, resolved, comparison, hierarchy = found_record_fixture()
    out = resolved.accepted['facts']; facts = out['data']['facts']
    if change == 'other_field_missing':
        out['data']['facts'] = [f for f in facts if f['field'] != 'rate_options']
        out['data']['search_meta']['fact_count'] = len(out['data']['facts'])
    elif change == 'second_record':
        facts.append(_fact('eligible_member', '제한없음', 'q|member', entity='fss:saving:0000002:9002'))
        out['data']['search_meta']['fact_count'] = len(facts); out['evidence_refs'].append('q|member')
    elif change == 'unverified':
        facts[1]['status'] = 'user_reported'
    elif change == 'no_marker':
        out['warnings'] = ['DIRECT_GRAPH_PROPERTY_EVIDENCE_REFS']
    elif change == 'unrelated_warning':
        out['warnings'].append('SEARCH_FACTS_DROPPED')
    elif change == 'fact_count':
        out['data']['search_meta']['fact_count'] = 0
    elif change == 'no_match_outcome':
        resolved.outcomes[0]['outcome'] = 'no_match'; out['data']['search_meta']['outcome'] = 'no_match'
    elif change == 'ref_not_listed':
        out['evidence_refs'] = ['p|name']
    assert not allows_conditional_comparison(state, resolved, comparison, hierarchy)
