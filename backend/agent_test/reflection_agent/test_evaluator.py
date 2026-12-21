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
    monkeypatch.setattr(run, 'HERE', tmp_path)
    q, a = select(load_cases()[0], 'fixture', ['REF-03'])[0]
    rows = [error_row(q, a, TimeoutError())]
    meta = {'run_id': 'fixture_example', 'mode': 'fixture', 'gold_hash': 'test', 'model': None}
    folder, archive = save_results(rows, summarize(rows, 'fixture'), meta)
    assert archive.is_file() and (folder / 'results.csv').is_file()
    with pytest.raises(FileExistsError):
        save_results(rows, summarize(rows, 'fixture'), meta)
