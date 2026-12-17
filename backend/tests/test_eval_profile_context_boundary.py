"""Small evaluator regressions. No DB, model or environment setup."""
from copy import deepcopy

from agent_test.common.metrics import check
from agent_test.supervisor.context_mock import MockContext, call_counts, grade_wire, defer_mock_dependent

S = 'template:saving_recommendation'
G = 'authenticated_profile'


def wire(**changes):
    req = {'contract_version': 'profile.prepare_context.v1', 'operation': 'prepare_context',
           'request_id': 'r1', 'consultation_id': 'c1', 'turn_id': 't1', 'latest_user_message': '24개월 적금',
           'template_ids': ['saving_recommendation'], 'objectives': [],
           'required_fields': [{'scope': S, 'field': 'term_months'}], 'optional_fields': [], 'conditional_fields': [],
           'known_information': [], 'validated_answers': [], 'memory_policy': 'none', 'memory_scopes': [],
           'allow_long_term_memory': False, 'allow_user_question': True}
    req.update(changes)
    return req


def test_unknown_fixture_never_fabricates_value_or_question():
    m = MockContext({}, {})
    req = wire()
    out = m(req)
    assert out['status'] == 'failed'
    assert out['resolved_information'] == []
    assert out['pending_questions'] == []
    assert out['missing_information'][0]['status'] == 'unavailable'
    assert m.unsupported


def test_explicit_missing_required_questions_only():
    m = MockContext({'context_fixture': {'missing': [{'scope': S, 'field': 'term_months', 'status': 'missing'}, {'scope': G, 'field': 'financial_profile.monthly_net_income_krw', 'status': 'missing'}]}}, {})
    req = wire(optional_fields=[{'scope': G, 'field': 'financial_profile.monthly_net_income_krw'}])
    out = m(req)
    assert out['status'] == 'waiting_for_user'
    assert [q['fields'] for q in out['pending_questions']] == [['term_months']]
    assert not m.unsupported


def test_preserves_input_scope_provenance_and_identity():
    m = MockContext({}, {})
    req = wire(known_information=[{'scope': S, 'field': 'term_months', 'value': 24, 'source': 'validated_session', 'source_ref': 't0'}])
    before = deepcopy(req)
    out = m(req)
    assert out['status'] == 'ready'
    assert out['resolved_information'] == req['known_information']
    assert req == before and out['profile_updates'] == []


def test_memory_optout_not_counted_as_storage_call():
    req = wire(memory_policy='required', memory_scopes=[{'scope': S, 'policy': 'required', 'allow_long_term': False}], allow_long_term_memory=False)
    m = MockContext({}, {})
    out = m(req)
    assert out['memory_context'][0]['retrieval_status'] == 'not_requested'
    counts = call_counts([{'port': 'prepare_context', 'request': req, 'response': out}])
    assert counts['context_prepare_calls'] == 1
    assert counts['memory_calls'] == 0


def test_defer_only_fixture_dependent_checks():
    rows = [check('oracle.initial_decision', 'decision', False), check('route', 'plan', False), check('context.wire_identity', 'context', False)]
    metrics = {'decision_observed_exact_match': 0.0, 'plan_accuracy': 0.0}
    defer_mock_dependent(rows, metrics, ['missing'], {'next_node': 'ask_user'})
    assert [r['status'] for r in rows] == ['fail', 'review', 'fail']
    assert metrics == {'decision_observed_exact_match': 0.0}


def test_wire_projection_detects_modified_required_field():
    req = wire()
    composed = {'request_id': 'r1', 'template_ids': req['template_ids'], 'objectives': [],
                'required_information': [], 'optional_information': [], 'conditional_information': [],
                'memory': {'policy': 'none', 'scopes': [], 'allow_long_term': True}}
    out = MockContext({}, {})(req)
    checks = grade_wire({'port_calls': [{'port': 'prepare_context', 'request': req, 'response': out}],
                         'composed_requests': [{'request': composed}], 'state_patch': {}},
                        {'turn_id': 't1', 'consultation_id': 'c1'}, check)
    assert next(r for r in checks if r['name'] == 'context.wire_projection')['status'] == 'fail'
