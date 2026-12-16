"""Offline regression checks for the server-only memory metadata handoff."""
from dataclasses import replace
from types import SimpleNamespace

from agent.supervisor.context.memory_metadata import candidates, consultation_kind, attach_memory_candidates
from agent.supervisor.engine.contracts import SupervisorOutcome
from agent.supervisor.engine.semantic_contracts import Route, Selection
from agent.supervisor.engine.decision.selector import schema, validate
from agent.supervisor.planning.semantic.catalog import from_native

QUERY = '내 월 50만원 적금을 추천해줘'


def fixture(reality='actual', **kwargs):
    s = {'phase': 'planning', 'turn_id': 't1', 'consultation_id': 'c1',
         'messages': [{'role': 'user', 'content': QUERY}]}
    route = Route('template', (Selection('saving_recommendation', QUERY, '적금 추천'),),
                  consultation_reality=reality, reality_quote=QUERY if reality != 'unknown' else '', **kwargs)
    selected = SimpleNamespace(route=route, request={'user_query': QUERY})
    out = SupervisorOutcome(update={'intent': {'purpose': '적금 추천'}}, next_node='plan_validator')
    return s, selected, out


def test_existing_kind_map():
    assert consultation_kind(['saving_recommendation', 'policy_eligibility']) == 'recommendation'
    assert consultation_kind(['contract_switch', 'product_lookup']) == 'financial_planning'
    assert consultation_kind(['product_lookup', 'policy_search']) == 'information_lookup'
    assert consultation_kind(['fixed_rate_comparison']) == 'general'
    assert consultation_kind(['custom']) == 'unknown'


def test_publish_exact_fields_without_mutating_input():
    s, selected, out = fixture()
    new = attach_memory_candidates(out, s, selected)
    assert new.update['memory_candidates'] == [{'consultation_kind': 'recommendation',
        'consultation_purpose': '적금 추천', 'is_hypothetical': False}]
    assert 'memory_candidates' not in out.update and 'memory_candidates' not in s


def test_hypothetical_and_unknown():
    s, selected, out = fixture('hypothetical')
    assert candidates(s, out.update, selected, out.next_node)[0]['is_hypothetical'] is True
    s, selected, out = fixture('unknown')
    assert not candidates(s, out.update, selected, out.next_node)
    selected.route = replace(selected.route, consultation_reality='actual', reality_quote='not in input')
    assert not candidates(s, out.update, selected, out.next_node)


def test_storage_optout_and_waiting():
    s, selected, out = fixture(memory_storage_opt_out=QUERY)
    assert not candidates(s, out.update, selected, out.next_node)
    s, selected, out = fixture(memory_opt_out=QUERY)
    assert not candidates(s, out.update, selected, out.next_node)
    s, selected, out = fixture()
    assert not candidates(s, out.update, selected, 'ask_user')


def test_same_turn_replan_retains_but_new_turn_does_not():
    s, selected, out = fixture()
    s['memory_candidates'] = candidates(s, out.update, selected, out.next_node)
    assert not candidates(s, out.update, None, out.next_node)
    s['phase'] = 'executing'
    assert candidates(s, out.update, None, out.next_node) == s['memory_candidates']
    assert candidates(s, out.update, None, 'ask_user') == []


def test_structured_resume_and_free_form_change():
    s, selected, out = fixture()
    s.update(phase='waiting_for_user', pending_input=[{'status': 'resolved', 'answers': {'term_months': 24}}])
    s['messages'] = [{'role': 'user', 'content': '추가 질문에 답변했습니다.'}]
    assert candidates(s, out.update, selected, out.next_node)
    s['messages'] = [{'role': 'user', 'content': '가상으로만 계산하고 저장하지 마'}]
    assert not candidates(s, out.update, selected, out.next_node)


def test_live_schema_and_legacy_fixture_compatibility():
    cat = from_native()
    props = schema(cat)['properties']
    assert {'consultation_reality', 'reality_quote', 'memory_storage_opt_out'} <= set(props)
    old = {'route': 'template', 'selections': [{'template_id': 'saving_recommendation',
           'quote': QUERY, 'purpose': '적금 추천', 'constraints': [], 'reference': '',
           'info': {'targets': [], 'product_types': [], 'institution_name': '', 'aspects': [], 'requested_limit': 0}}],
           'excluded_agents': [], 'reference': '', 'memory_opt_out': '', 'ambiguity': ''}
    assert validate(old, QUERY, cat).consultation_reality == 'unknown'
    current = {**old, 'consultation_reality': 'actual', 'reality_quote': QUERY, 'memory_storage_opt_out': ''}
    assert validate(current, QUERY, cat).consultation_reality == 'actual'
    assert validate({**current, 'reality_quote': 'unfounded'}, QUERY, cat).consultation_reality == 'unknown'
