"""Offline regressions: no external agent, database or model calls."""
from agent_test.common.metrics import aggregate, check
from agent_test.supervisor.evaluation_diagnostics import evaluate_boundary
from agent_test.final_advice_agent.evaluation_contract import answer_coverage
from agent_test.final_advice_agent.quality_audit import answer_evidence_only


def observation(**changes):
    return dict(trace=[], template_gate=None, effective_template=None,
                next_node='ask_user', runtime_error_details=None, **changes)


def test_explicit_no_template_route_and_unobserved_route_are_distinct():
    oracle = {'template_load_oracle': {'mode': 'absent'}}
    checks = [check('template.loaded', 'template', False)]
    metrics = {'applied_template_exact_match': 0.0}
    actual = observation()
    assert evaluate_boundary(oracle, actual, checks, metrics, runtime_error=False) is None
    assert checks[-1]['status'] == 'pass'
    assert 'applied_template_exact_match' not in metrics
    assert metrics['template_absence_exact_match'] == 1
    checks, metrics = [], {}
    evaluate_boundary(oracle, {}, checks, metrics, runtime_error=False)
    assert checks[-1]['status'] == 'review'
    assert metrics['template_absence_exact_match'] is None


def test_expected_rejection_requires_exact_code_no_template_and_real_error():
    oracle = {'template_load_oracle': {'mode': 'rejected', 'contract_codes': ['STRICT_REQUEST_UNSUPPORTED']}}
    actual = observation()
    actual.update(runtime_error_details={'contract_code': 'STRICT_REQUEST_UNSUPPORTED'}, next_node=None)
    checks, metrics = [], {}
    assert evaluate_boundary(oracle, actual, checks, metrics, runtime_error=True) == 'expected_rejection'
    assert metrics['expected_rejection_exact_match'] == 1
    for change in ({'runtime_error_details': {'contract_code': 'OTHER_ERROR'}},
                   {'template_gate': {'template_id': 'general'}},
                   {'trace': [{'node': 'template_recipe_bound'}]},
                   {'semantic_failures': [{'contract_code': 'WRONG_SELECTION'}]}):
        checks, metrics = [], {}
        assert evaluate_boundary(oracle, {**actual, **change}, checks, metrics, runtime_error=True) is None
        assert metrics['expected_rejection_exact_match'] == 0
    checks, metrics = [], {}
    evaluate_boundary(oracle, actual, checks, metrics, runtime_error=False)
    assert checks[-1]['status'] == 'fail'


def test_required_fixture_does_not_excuse_unrelated_or_optional_errors():
    actual = observation()
    actual.update(runtime_error_details={'contract_code':'SCOPED_CONTEXT_NOT_AVAILABLE'},
                  mock_context_limitations=['unobserved_required:template:x:term_months'])
    checks = [check('template.loaded', 'template', False)]
    metrics = {'applied_template_exact_match': 0.0}
    assert evaluate_boundary({}, actual, checks, metrics, runtime_error=True) == 'fixture_blocked'
    assert metrics['applied_template_exact_match'] is None
    actual['mock_context_limitations'] = ['profile_prepare_default_snapshot_only']
    checks = [check('template.loaded', 'template', False)]
    metrics = {'applied_template_exact_match': 0.0}
    assert evaluate_boundary({}, actual, checks, metrics, runtime_error=True) == 'fixture_incomplete_with_runtime_error'
    assert metrics['applied_template_exact_match'] == 0


def test_expected_no_template_does_not_inflate_template_identity():
    actual = observation(decision_stages=[{'name':'supervisor_primary','api_attempted':True,'status':'returned','response':{'route':'clarify','selections':[]}}])
    metrics = {}
    evaluate_boundary({'decision_oracle':{'selection_sets':[[]]},'template_load_oracle':{'mode':'absent'}}, actual, [], metrics, runtime_error=False)
    assert 'primary_template_id_exact_match' not in metrics


def test_case_semantics_are_not_double_weighted_but_preserve_failure():
    structural = check('structural', 'quality', True)
    duplicate = {**check('case_semantic', 'quality', False, critical=True), 'include_in_score': False}
    score, groups = aggregate([structural,duplicate], {'quality':100})
    assert score == 100 and groups == {'quality':100}
    assert duplicate['status'] == 'fail' and duplicate['critical']


def test_prose_evidence_rejects_empty_or_diagnostic_only_values():
    def row(evidence):
        return {'actual': {'evidence':[evidence]}}
    path = '/final_advice/sections/0/body'
    assert answer_evidence_only(row({'kind':'quote','path':path,'text':'조건부 전망','value_json':None}))
    assert answer_evidence_only(row({'kind':'quote','path':path,'value_json':'"전망"'}))
    for bad in ({'kind':'quote','path':path,'text':' ','value_json':None},
                {'kind':'value','path':path,'value_json':'false'},
                {'kind':'value','path':path,'value_json':'""'},
                {'kind':'quote','path':'/diagnostics/code','text':'foo','value_json':None}):
        assert not answer_evidence_only(row(bad))


def test_generation_and_quality_denominators_include_expected_missing_answers():
    rows = [{'expected':{'statuses':['draft_ready']},'actual':{'final_advice':{'summary':'ok'}},'case_metrics':{'answer_quality_score':75}},
            {'expected':{'statuses':['partial']},'actual':{'final_advice':{}},'status':'execution_error'},
            {'expected':{'statuses':['failed']},'actual':{'final_advice':{}},'status':'review_required'}]
    counts = answer_coverage(rows, mode='live')
    assert counts['expected_answer_cases'] == 2
    assert counts['expected_no_answer_cases'] == 1
    assert counts['expected_answer_generation_rate'] == 0.5
    assert counts['expected_answer_quality_coverage'] == 0.5
    assert answer_coverage(rows, mode='fixture')['expected_answer_quality_coverage'] is None


def test_missing_planner_observation_is_not_a_failure_or_a_pass():
    from agent_test.supervisor.strict_observation import grade_template_calls

    checks, metrics = grade_template_calls({}, {}, {})
    assert metrics['strict_no_planner'] is None
    assert next(c for c in checks if c['name'] == 'calls.no_planner')['status'] == 'review'
