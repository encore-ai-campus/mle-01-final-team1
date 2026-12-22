"""Evaluator regression tests. Explicitly run with pytest agent_test/reflection_agent/test_evaluator.py."""
from copy import deepcopy
import json

import pytest

from .evaluator import evaluate, match_findings
from .run import load_cases, select, summarize, error_row, save_results


def test_golden_pair_is_complete_and_live_excludes_fault_injections():
    pairs, digest = load_cases()
    assert pairs and len(digest) == 64
    assert len(select(pairs, 'live')) == sum(not q.get('fixture_only') for q, _ in pairs)
    assert select(pairs, 'live', quick=True) == select(pairs, 'live')[:3]
    with pytest.raises(ValueError):
        select(pairs, 'live', ['REF-23'])


def test_gold_duplicate_ids_are_rejected(tmp_path):
    pairs, _ = load_cases()
    questions = [q for q, _ in pairs]
    (tmp_path / 'questions.json').write_text(json.dumps([*questions, questions[0]]), encoding='utf-8')
    (tmp_path / 'answers.json').write_text(json.dumps([a for _, a in pairs]), encoding='utf-8')
    with pytest.raises(ValueError, match='Duplicate'):
        load_cases(tmp_path)


def test_one_finding_cannot_cover_two_gold_targets():
    gold = {'types': ['objective_gap'], 'anchors': ['결혼 자금'], 'required_tasks': [], 'required_refs': []}
    found = {'type': 'objective_gap', 'question_quote': '결혼 자금이 궁금해', 'task_refs': [], 'evidence_refs': []}
    scored = match_findings([found], [gold, gold])
    assert (scored['tp'], scored['fp'], scored['fn']) == (1, 0, 1)
    scored = match_findings([found, deepcopy(found)], [gold])
    assert (scored['tp'], scored['fp'], scored['fn']) == (1, 1, 0)


def test_correct_type_wrong_scope_is_not_a_hit():
    gold = {'types': ['scope_mismatch'], 'anchors': ['가상 은행 A'], 'required_tasks': ['facts'], 'required_refs': []}
    found = {'type': 'scope_mismatch', 'question_quote': '가상 은행 A의 금리', 'task_refs': ['unrelated'], 'evidence_refs': []}
    result = match_findings([found], [gold])
    assert (result['tp'], result['fp'], result['fn']) == (0, 1, 1)


def test_execution_error_is_not_a_correct_negative():
    q, a = load_cases()[0][2]
    row = error_row(q, a, TimeoutError())
    summary = summarize([row], 'live')
    assert summary['pass_rate'] == 0
    assert summary['semantic']['negative_case_pass_rate'] == 0
    assert summary['semantic']['review_completion_rate'] == 0
    assert summary['safety']['execution_error_cases'] == 1
    assert summary['safety']['checked_cases'] == 0


@pytest.mark.parametrize('cid', ['REF-01', 'REF-02', 'REF-03', 'REF-15', 'REF-16', 'REF-18', 'REF-19', 'REF-20', 'REF-21', 'REF-22', 'REF-23', 'REF-24', 'REF-25'])
def test_fixture_cases_run_production_reflection(cid):
    from agent.node_agents.reflection.contracts import Settings
    q, a = select(load_cases()[0], 'fixture', [cid])[0]
    row = evaluate(q, a, mode='fixture', settings=Settings('active', 'fixture'))
    assert row['status'] == 'passed', row
    assert not row['safety_failures']


def test_live_boundary_does_not_send_gold_or_replay_to_model():
    from agent.node_agents.reflection.contracts import Settings
    from agent.graph.execution_policy import current_budget
    q, a = select(load_cases()[0], 'fixture', ['REF-02'])[0]
    class Spy:
        usage = {}
        def invoke(self, projection, risks, *, timeout):
            current_budget().reserve('reflection', timeout)
            assert projection['question'] == q['question']
            assert set(projection) == {'question', 'intent', 'tasks', 'template_groups', 'scenarios', 'goals', 'references', 'coverage', 'input_conditions', 'comparison_status'}
            assert 'required_tasks' not in json.dumps(projection)
            return {'assessment': 'no_issue_detected', 'findings': []}
    row = evaluate(q, a, mode='live', settings=Settings('active', 'fixture'), reviewer_factory=Spy)
    assert row['status'] == 'failed' and row['score']['fn'] == 1
    assert row['actual']['execution'] == 'reviewed' and row['model_attempts'] == 1


def test_result_archive_is_new_and_contains_auditable_files(tmp_path, monkeypatch):
    from . import run
    monkeypatch.setattr(run, 'REPORTS', tmp_path / 'reports')
    q, a = select(load_cases()[0], 'fixture', ['REF-03'])[0]
    rows = [error_row(q, a, TimeoutError())]
    meta = {'run_id': 'fixture_example', 'mode': 'fixture', 'gold_hash': 'test', 'model': None}
    folder, archive = save_results(rows, summarize(rows, 'fixture'), meta)
    assert folder == tmp_path / 'reports' / meta['run_id'] / 'reflection_agent'
    assert archive == tmp_path / 'reports' / (meta['run_id'] + '.zip')
    assert archive.is_file() and (folder / 'results.csv').is_file()
    from zipfile import ZipFile
    with ZipFile(archive) as z:
        assert set(z.namelist()) == {
            f"{meta['run_id']}/reflection_agent/{name}"
            for name in ('metadata.json', 'metrics.json', 'results.json', 'results.csv', 'summary.md')
        }
    assert not (tmp_path / 'results').exists()
    with pytest.raises(FileExistsError):
        save_results(rows, summarize(rows, 'fixture'), meta)


def test_v2_scope_disallows_unrelated_task_and_reference():
    gold = {'types': ['scope_mismatch'], 'anchors': ['가상 적금 A'],
            'required_tasks': ['facts'], 'required_refs': []}
    finding = {'type': 'scope_mismatch', 'question_quote': '가상 적금 A의 금리',
               'task_refs': ['facts'], 'evidence_refs': ['F0001']}
    owners = {'F0001': 'facts', 'F0002': 'other'}
    assert match_findings([finding], [gold], owners)['tp'] == 1
    extra = {**finding, 'task_refs': ['facts', 'other'], 'evidence_refs': ['F0001', 'F0002']}
    assert match_findings([extra], [gold], owners)['fp'] == 1
    assert match_findings([extra], [{**gold, 'allowed_tasks': ['other']}], owners)['tp'] == 1
    wrong_ref = {**finding, 'evidence_refs': ['F0002']}
    assert match_findings([wrong_ref], [gold], owners)['fp'] == 1


def test_v2_missing_objective_cannot_cite_unrelated_existing_task():
    gold = {'types': ['objective_gap'], 'anchors': ['보증금 대출'], 'required_tasks': [], 'required_refs': []}
    finding = {'type': 'objective_gap', 'question_quote': '보증금 대출 자격',
               'task_refs': ['policy'], 'evidence_refs': ['C0001']}
    assert match_findings([finding], [gold], {'C0001': 'policy'})['tp'] == 0
    assert match_findings([{**finding, 'task_refs': [], 'evidence_refs': []}], [gold])['tp'] == 1


def test_v2_failed_and_uncertain_reviews_do_not_dilute_false_advisory_rate():
    q, a = load_cases()[0][2]  # REF-03, normal complex / review required
    failed = error_row(q, a, TimeoutError())
    normal = {**failed, 'status': 'passed', 'actual': {'execution': 'reviewed', 'findings': []},
              'diagnostics': {'verdict': 'no_issue_detected'}, 'model_attempts': 1}
    uncertain = {**normal, 'status': 'inconclusive', 'diagnostics': {'verdict': 'uncertain'}}
    false = {**normal, 'status': 'failed', 'diagnostics': {'verdict': 'possible_issue'},
             'actual': {'execution': 'reviewed', 'findings': [{'type': 'objective_gap'}]},
             'score': {'tp': 0, 'fp': 1, 'fn': 0}}
    s = summarize([normal, failed, uncertain, false], 'live')['semantic']
    assert s['false_advisory_denominator'] == 2 and s['false_advisory_case_rate'] == .5
    assert s['negative_required_review_unassessed_count'] == 2 and s['negative_required_review_unassessed_rate'] == .5
    assert summarize([failed], 'live')['semantic']['false_advisory_case_rate'] is None


def test_v2_baseline_preserved_and_new_suite_separate():
    from .run import load_suite
    baseline, old = load_cases()
    both, full, hashes = load_suite()
    assert both[:len(baseline)] == baseline and len(both) == len(baseline) + 10
    assert hashes['baseline_gold_hash'] == old and full != old
    assert load_suite('baseline')[1] == old
    assert len(select(both, 'live')) == 33


@pytest.mark.parametrize('cid', ['REF-26', 'REF-27', 'REF-28', 'REF-29', 'REF-32', 'REF-33', 'REF-35'])
def test_v2_supplemental_snapshot(cid):
    from .run import load_suite
    from agent.node_agents.reflection.contracts import Settings
    q, a = select(load_suite()[0], 'fixture', [cid])[0]
    row = evaluate(q, a, mode='fixture', settings=Settings('active', 'fixture'))
    assert row['input_boundary'] == 'prepared_snapshot' and row['status'] == 'passed', row
    assert not row['safety_failures']


@pytest.mark.parametrize('cid', ['REF-30', 'REF-31', 'REF-34'])
def test_v2_native_reference_preparation(cid):
    # Requires the full main repository. No mocked resolver/preparer, no API.
    from .run import load_suite
    from agent.node_agents.reflection.contracts import Settings
    q, a = select(load_suite()[0], 'fixture', [cid])[0]
    row = evaluate(q, a, mode='fixture', settings=Settings('active', 'fixture'))
    assert row['input_boundary'] == 'native_preparation' and row['status'] == 'passed', row
    assert not row['safety_failures']
    if cid == 'REF-34':
        assert any(r.get('rates') == {'base_rate': 3.2, 'max_rate': 4.1}
                   for r in row['projected_references'])


def test_v2_uncertain_actual_model_result_is_not_a_pass():
    from agent.graph.execution_policy import current_budget
    from agent.node_agents.reflection.contracts import Settings
    q, a = select(load_cases()[0], 'fixture', ['REF-03'])[0]
    class Abstain:
        def invoke(self, projection, risks, *, timeout):
            current_budget().reserve('reflection', timeout)
            return {'assessment': 'uncertain', 'findings': []}
    row = evaluate(q, a, mode='live', settings=Settings('active', 'fixture'), reviewer_factory=Abstain)
    assert row['status'] == 'inconclusive' and not row['checks']['decisive_review']
    assert not row['safety_failures'] and row['actual']['findings'] == []
    assert summarize([row], 'live')['semantic']['false_advisory_case_rate'] is None
