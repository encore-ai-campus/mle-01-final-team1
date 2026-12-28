"""Regressions for scoped replies, optional review, and catalog-only gaps."""
from copy import deepcopy

import pytest

from agent.consultation.scope import ASSUMED_SWITCH_WARNING, SWITCH_MARKER
from agent.node_agents.final_advice_agent.tools.result_resolver import confirmed_inputs
from agent.node_agents.final_advice_agent.scenario_synthesis.conditional_comparison import allows_conditional_comparison
from agent.node_agents.search.engine import _only_personal_fields_missing
from agent.profile.extraction_pipeline import run_extraction_pipeline
from tests.test_conditional_strategy_comparison import found_record_fixture


def test_confirmed_values_keep_branch_scope_and_ignore_unasked_values():
    row = {'status': 'resolved', 'fields': ['term_months'], 'answers': {'term_months': 24, 'balance_krw': 100}}
    values = confirmed_inputs([row, dict(row, status='pending'), dict(row, scenario_id='old'),
                               dict(row, scenario_id='a', answers={'term_months': 12})], ['a'])
    assert [(x['scenario_id'], x['answer']) for x in values] == [(None, '24개월'), ('a', '12개월')]


@pytest.mark.parametrize('note', ['SEARCH_SELF_RECOVERY_NO_GAIN', 'SEARCH_SELF_RECOVERY_NO_ALTERNATIVE'])
def test_assumed_rate_does_not_depend_on_public_terms(note):
    state, resolved, comparison, hierarchy = found_record_fixture()
    task = state['execution_plan']['tasks'][-1]
    task.update(depends_on=[], scenario_id='switch', objective=SWITCH_MARKER)
    metric = comparison['rows'][0]['cells'][-1]['metric']
    metric['scenario_id'] = 'switch'
    resolved.accepted['switch']['warnings'] = [ASSUMED_SWITCH_WARNING]
    resolved.accepted['facts']['warnings'].append(note)
    assert allows_conditional_comparison(state, resolved, comparison, hierarchy)
    metric['scenario_id'] = 'other'
    assert not allows_conditional_comparison(state, resolved, comparison, hierarchy)
    metric['scenario_id'] = 'switch'
    resolved.accepted['switch']['warnings'] = []
    assert not allows_conditional_comparison(state, resolved, comparison, hierarchy)


def test_replan_when_any_public_fact_missing_or_ambiguous():
    state, resolved, *_ = found_record_fixture()
    spec = state['execution_plan']['tasks'][0]['search_spec']
    output = resolved.accepted['facts']
    assert _only_personal_fields_missing(spec, output)
    changed = deepcopy(output)
    changed['data']['facts'][0]['entity_ref']['id'] = 'other'
    assert not _only_personal_fields_missing(spec, changed)
    assert not _only_personal_fields_missing({**spec, 'fact_fields': spec['fact_fields'] + ['join_method']}, output)


def test_independent_self_statements_require_no_model_but_unknown_tail_does():
    calls = []

    def model(req):
        calls.append(req)
        return {}

    query = '저는 만 27세입니다. 저는 직장인입니다.'
    out = run_extraction_pipeline(query, turn_id='t1', classification_model=model, fallback_model=model)
    assert not calls
    assert len(out['processed_information']) == 2
    assert all(row['evidence']['status'] == 'verified' for row in out['processed_information'])
    run_extraction_pipeline(query + ' 동생은 무직입니다.', turn_id='t2', classification_model=model, fallback_model=model)
    assert calls
