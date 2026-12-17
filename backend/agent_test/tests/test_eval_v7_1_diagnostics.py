"""No model, database or upstream agent is required for these regressions."""
from agent_test.common.judge_evidence import normalize_judge_evidence, validate_evidence
from agent_test.common.metrics import check
from agent_test.supervisor.evaluation_diagnostics import evaluate_boundary, observation_coverage


def evidence(path, kind, text=None, value_json=None):
    return dict(path=path, kind=kind, text=text, value_json=value_json)


def test_plain_quote_and_absent_key_preserve_exact_pointer_validation():
    actual = {'answer': '금리 "확인"', 'flags': {'approved': False}, 'rows': []}
    refs = [evidence('/answer', 'quote', '금리 "확인"'),
            evidence('/flags', 'absent', 'missing'),
            evidence('/flags/approved', 'value', value_json='false'),
            evidence('/rows', 'value', value_json='[]')]
    assert validate_evidence(actual, normalize_judge_evidence(refs))
    for bad in ([evidence('/answer', 'quote', '금리 확인')],
                [evidence('/flags/approved', 'value', value_json='0')],
                [evidence('/flags', 'absent', 'approved')],
                [evidence('/unknown', 'quote', '금리')]):
        assert not validate_evidence(actual, normalize_judge_evidence(bad))
    assert not validate_evidence(actual, normalize_judge_evidence(refs), blocked_roots=('/answer',))
    assert normalize_judge_evidence([evidence('/answer', 'quote', '금리', '"금리"')]) is None
    assert normalize_judge_evidence([evidence('/answer', 'quote')]) is None
    assert normalize_judge_evidence([]) is None


def sample(code, *, limitations=True):
    expected = {'decision_oracle': {'selection_sets': [['financial_goal']]}}
    actual = {'mock_context_limitations': ['unobserved_required:template:financial_goal:horizon_months'] if limitations else [],
              'mock_preparation_limitations': [], 'application_failures': [{'contract_code': code}],
              'runtime_error_details': {'contract_code': code},
              'semantic_failures': [], 'decision_stages': [{'name': 'supervisor_primary',
                  'api_attempted': True, 'status': 'returned',
                  'response': {'route': 'template', 'selections': [{'template_id': 'financial_goal'}]}}]}
    checks = [check('decision.primary', 'decision', True), check('template.loaded', 'template', False, critical=True),
              check('calls.no_planner', 'efficiency', True)]
    metrics = {'primary_decision_exact_match': 1.0, 'applied_template_exact_match': 0.0,
               'strict_no_planner': 1.0}
    return expected, actual, checks, metrics


def test_fixture_blocked_defers_only_template_checks():
    expected, actual, checks, metrics = sample('LOCKED_REQUIRED_CONTEXT_UNAVAILABLE')
    assert evaluate_boundary(expected, actual, checks, metrics, runtime_error=True) == 'fixture_blocked'
    assert [c['status'] for c in checks] == ['pass', 'review', 'pass']
    assert metrics['applied_template_exact_match'] is None
    assert metrics['primary_template_id_exact_match'] == metrics['primary_decision_exact_match'] == 1
    assert metrics['template_load_observed'] == 0


def test_other_runtime_errors_are_not_excused_by_fixture():
    for code in ('LOCKED_DISTINCT_SCOPE_BINDING_UNSUPPORTED', 'LOCKED_LOAN_CATALOG_SCOPE_UNSUPPORTED', None):
        expected, actual, checks, metrics = sample(code)
        assert evaluate_boundary(expected, actual, checks, metrics, runtime_error=True) == 'fixture_incomplete_with_runtime_error'
        assert checks[1]['status'] == 'fail'
        assert metrics['applied_template_exact_match'] == 0
    expected, actual, checks, metrics = sample('SCOPED_CONTEXT_NOT_AVAILABLE', limitations=False)
    assert evaluate_boundary(expected, actual, checks, metrics, runtime_error=True) is None
    assert checks[1]['status'] == 'fail'


def test_semantic_error_kept_even_with_context_rejection():
    expected, actual, checks, metrics = sample('SCOPED_CONTEXT_NOT_AVAILABLE')
    actual['semantic_failures'] = [{'contract_code': 'STAGE_ONE_SCENARIO_LOCK'}]
    assert evaluate_boundary(expected, actual, checks, metrics, runtime_error=True) == 'fixture_incomplete_with_runtime_error'
    assert checks[1]['status'] == 'fail'


def test_coverage_counts_do_not_treat_unknown_as_false_metric():
    rows = [{'status': 'review_required', 'evaluation_issue': 'fixture_blocked',
             'runtime_execution_error': True, 'case_metrics': {'applied_template_exact_match': None,
                 'primary_template_id_exact_match': 1.0, 'template_load_observed': 0.0}},
            {'status': 'execution_error', 'case_metrics': {'applied_template_exact_match': 0.0,
                 'primary_template_id_exact_match': 1.0, 'template_load_observed': 0.0}},
            {'status': 'review_required', 'case_metrics': {'applied_template_exact_match': 1.0,
                 'template_load_observed': 1.0}}, {'status': 'not_run'}]
    cov = observation_coverage(rows)
    assert cov['recorded_cases'] == 4
    assert cov['template_load_observed_cases'] == 1
    assert cov['template_load_scored_cases'] == 2
    assert cov['primary_id_measured_cases'] == 2
    assert cov['fixture_blocked_cases'] == cov['runtime_error_cases'] == cov['fixture_blocked_runtime_errors'] == 1


def test_report_keeps_independent_error_observations(tmp_path):
    from agent_test.common.report import classify, record, report

    config = {'weights': {'decision': 40, 'template': 40, 'efficiency': 20}, 'pass_threshold': 80}
    rows = []
    for i, code in enumerate(('LOCKED_REQUIRED_CONTEXT_UNAVAILABLE', 'LOCKED_DISTINCT_SCOPE_BINDING_UNSUPPORTED')):
        expected, actual, checks, metrics = sample(code)
        issue = evaluate_boundary(expected, actual, checks, metrics, runtime_error=True)
        case = {'case_id': str(i), 'question': 'test', 'kind': 'test', 'input': {},
                'expected': expected, 'gold_status': 'review_required'}
        row = record(case, actual, checks, metrics=metrics,
                     observations={'grading_scope': 'template_identity_and_model_calls_only',
                                   'primary_decision_calls': 1},
                     review='Fixture incomplete' if issue == 'fixture_blocked' else None)
        row.update(evaluation_issue=issue, runtime_execution_error=True)
        if issue == 'fixture_blocked':
            row['eligible_for_aggregation'] = False
        else:
            row['status'] = 'execution_error'
        rows.append(classify(row, config))
    assert rows[0]['score'] is None and rows[0]['status'] == 'review_required'
    assert rows[1]['status'] == 'execution_error'
    assert rows[1]['critical_error'] is True
    summary = report(tmp_path, rows, {'agent': 'supervisor', 'mode': 'live',
                                     'planned_cases': 2, 'planned_official': 0}, config)
    assert summary['execution_coverage'] == 0
    assert summary['graded_cases'] == 0
    assert summary['observed_metrics']['primary_template_id_exact_match'] == {'mean': 1, 'n': 2}
    assert summary['observed_metrics']['applied_template_exact_match'] == {'mean': 0, 'n': 1}
    assert summary['observed_metrics']['strict_no_planner']['n'] == 2
    assert summary['evaluation_issue_counts']['fixture_blocked'] == 1
