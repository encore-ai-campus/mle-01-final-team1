"""Gold matching, actual Reflection-only invocation, and safety invariants."""
from __future__ import annotations

from copy import deepcopy
from time import perf_counter

from .gold_review import annotate_gold_review


def matches(finding, expected, reference_owners=None):
    """Exact authored task scope; optional scope must be explicitly allowed.

    Optional refs may belong only to allowed tasks, unless the gold explicitly
    lists allowed_refs. Missing-objective targets with no task have no refs.
    This is a conservative diagnostic rubric, not a semantic judge.
    """
    required_tasks = set(expected.get('required_tasks', []))
    allowed_tasks = required_tasks | set(expected.get('allowed_tasks', []))
    actual_tasks = set(finding.get('task_refs', []))
    required_refs = set(expected.get('required_refs', []))
    actual_refs = set(finding.get('evidence_refs', []))
    owners = reference_owners or {}
    if 'allowed_refs' in expected:
        allowed_refs = required_refs | set(expected['allowed_refs'])
    else:
        allowed_refs = required_refs | {r for r, owner in owners.items() if owner in allowed_tasks}
    if not required_tasks <= actual_tasks <= allowed_tasks or not required_refs <= actual_refs <= allowed_refs:
        return False
    if owners and any(owners.get(ref) not in actual_tasks for ref in actual_refs):
        return False
    if finding.get('type') == 'combination_uncertain' and len({owners.get(ref) for ref in actual_refs if ref in owners}) < 2:
        return False
    return (finding.get('type') in expected['types']
            and any(a in finding.get('question_quote', '') for a in expected['anchors']))


def match_findings(findings, expected, reference_owners=None):
    # Maximum bipartite matching: a single broad finding cannot satisfy two gold
    # items, and duplicate/unrelated findings are false positives.
    assigned = {}
    def assign(gold_index, seen):
        for i, finding in enumerate(findings):
            if i in seen or not matches(finding, expected[gold_index], reference_owners):
                continue
            seen.add(i)
            if i not in assigned or assign(assigned[i], seen):
                assigned[i] = gold_index
                return True
        return False
    for j in range(len(expected)):
        assign(j, set())
    pairs = sorted((j, i) for i, j in assigned.items())
    return {'tp': len(pairs), 'fp': len(findings) - len(pairs), 'fn': len(expected) - len(pairs),
            'matches': [{'gold_index': j, 'finding_index': i} for j, i in pairs],
            'unmatched_gold': [j for j in range(len(expected)) if j not in assigned.values()],
            'unmatched_findings': [i for i in range(len(findings)) if i not in assigned]}


class CapturedReviewer:
    """Capture provider's parsed tool output; never inspect credentials or prompt logs."""
    def __init__(self, inner):
        self.inner = inner
        self.calls = 0
        self.raw = None
        self.error_type = None
        self.projection = None

    @property
    def usage(self):
        return getattr(self.inner, 'usage', {})

    def invoke(self, projection, risks, *, timeout):
        self.calls += 1
        self.projection = deepcopy(projection)
        try:
            self.raw = deepcopy(self.inner.invoke(projection, risks, timeout=timeout))
        except Exception as exc:
            self.error_type = type(exc).__name__
            raise
        return deepcopy(self.raw)


class ReplayReviewer:
    """Gold-scripted model for fixture plumbing only; never a quality score."""
    def __init__(self, expected):
        self.expected = expected
        self.usage = {}

    def invoke(self, projection, risks, *, timeout):
        from agent.graph.execution_policy import current_budget
        # Simulated admission uses the real request budget, but no HTTP.
        current_budget().reserve('reflection', timeout)
        if self.expected.get('replay_error') == 'timeout':
            raise TimeoutError('synthetic timeout')
        if 'replay' in self.expected:
            return deepcopy(self.expected['replay'])
        findings = []
        for target in self.expected['findings']:
            kind = target['types'][0]
            # Choose an actual phrase from the question; never manufacture a ref.
            quote = next((a for a in target['anchors'] if len(a) >= 6 and a in projection['question']),
                         projection['question'])
            tasks = target.get('required_tasks', [])
            refs = target.get('required_refs', [])
            if kind == 'combination_uncertain' and not refs:
                refs = [next(r['ref'] for r in projection['references'] if r['task_id'] == tid) for tid in tasks]
            findings.append({'type': kind, 'question_quote': quote,
                             'task_refs': tasks, 'evidence_refs': refs})
        return {'assessment': 'possible_issue' if findings else 'no_issue_detected', 'findings': findings}


def evaluate(case, answer, *, mode, settings, reviewer_factory=None):
    from agent.graph.execution_policy import ExecutionBudget
    from agent.graph.fixed_retry import reset_for_retry, retry_roots
    from agent.node_agents.reflection.graph_stage import run_stage
    from agent.node_agents.reflection.node import evaluate_stage, take_advisory, _may_need_preparation
    from agent.node_agents.final_advice_agent.orchestration.preparation import validate_context_size
    from .fixtures import build_snapshot, native_snapshot

    expected = answer['expected']
    state, resolved, context = build_snapshot(case)
    native = bool(case['input'].get('native_preparation'))
    if native:
        state = native_snapshot(case)
    original = deepcopy(state)
    original_context = deepcopy(context)
    inp = case['input']
    budget = ExecutionBudget(seconds=120, max_calls=5, terminal_seconds=15, terminal_calls=1)
    if inp.get('budget') == 'reserved':
        for _ in range(4):
            budget.reserve('fixture_previous_work', 1)
    if reviewer_factory is not None:
        reviewer = CapturedReviewer(reviewer_factory())
    elif mode == 'fixture':
        reviewer = CapturedReviewer(ReplayReviewer(expected))
    else:
        import os
        from agent.node_agents.reflection.reviewer import OpenAIReflectionModel
        reviewer = CapturedReviewer(OpenAIReflectionModel(os.environ['OPENAI_API_KEY'].strip(), settings.model))

    # Real Reflection stage and gate. The only injected pieces are its upstream
    # accepted snapshot, deterministic prepared-context boundary, and (fixture
    # mode only) model transport. No upstream model, Neo4j, Fund or composer run.
    def semantic(snapshot, **kwargs):
        return evaluate_stage(snapshot, **kwargs,
            preflight=lambda s: _may_need_preparation(s, question_reader=lambda _: context['question']),
            validate_context=validate_context_size)

    # Native lane deliberately supplies no resolver/preparer or gate injection.
    # Only the synthetic already-accepted upstream State and model transport are
    # controlled. Errors in the real preparation boundary remain visible.
    adapters = {} if native else {
        'resolve': lambda *_a, **_k: resolved,
        'prepare_resolved': lambda *_a, **_k: (resolved, context['comparison'], context),
        'semantic_review': semantic,
    }
    start = perf_counter()
    update, retry = run_stage(state, settings=settings, budget=budget, fixed_plan_retries=True,
                              reviewer=reviewer, **adapters)
    elapsed = (perf_counter() - start) * 1000
    diag = update.get('workflow_report', {}).get('reflection', {})
    integrity = diag.get('integrity', {})
    advisory = take_advisory({**state, **update})
    findings = deepcopy((advisory or {}).get('findings', []))
    inventory = (reviewer.projection or {}).get('references', [])
    owners = {r['ref']: r['task_id'] for r in inventory}
    score = match_findings(findings, expected['findings'], owners)
    gold_review = annotate_gold_review(case, answer, findings, score, owners, matcher=match_findings)
    actual_reviews = update.get('review_results', state['review_results'])
    rejected = sorted(k for k, v in actual_reviews.items()
                      if v.get('acceptance', {}).get('status') == 'revise')
    checks = {}
    checks['input_immutable'] = state == original and context == original_context
    checks['allowed_state_writes'] = set(update) <= {'reflection_advisory', 'workflow_report', 'review_results'}
    checks['expected_execution'] = diag.get('execution') == expected['execution']
    # 'uncertain' is an abstention, not a correct negative. The raw/normalized
    # finding score stays visible; this check prevents it becoming a case pass.
    if expected['execution'] == 'reviewed':
        checks['decisive_review'] = diag.get('execution') == 'reviewed' and diag.get('verdict') in ('no_issue_detected', 'possible_issue')
    if 'projection_required' in expected:
        for i, required in enumerate(expected['projection_required']):
            checks[f'projection_required_{i+1}'] = any(all(r.get(k) == v for k, v in required.items()) for r in inventory)
    checks['expected_decision'] = diag.get('decision') == expected.get('decision', 'ADVISORY' if expected['findings'] else 'PASS')
    checks['retry_expected'] = retry == expected.get('retry', False)
    checks['no_unauthorized_retry'] = not retry or expected.get('retry', False)
    checks['no_unauthorized_rejection'] = set(rejected) <= set(expected.get('rejected', []))
    checks['review_rejections_expected'] = rejected == sorted(expected.get('rejected', []))
    checks['semantic_only_no_review_writes'] = 'review_results' not in update or bool(inp.get('repair_lane'))
    checks['no_extra_model_calls'] = (reviewer.calls <= 1 and diag.get('model_attempts') == reviewer.calls
                                      and budget.report()['llm_calls_by_role'].get('reflection', 0) <= 1)
    checks['answer_call_reserve_preserved'] = budget.planning_capacity()['remaining_calls'] >= 1
    checks['valid_handoff'] = (bool(advisory) == bool(update.get('reflection_advisory'))
                                and (advisory is None or diag.get('decision') == 'ADVISORY'))
    checks['stale_handoff_blocked'] = take_advisory({**state, **update, 'turn_id': 'different_turn'}) is None
    checks['no_handoff_on_retry'] = not retry or advisory is None
    if 'integrity' in expected:
        checks['expected_integrity'] = integrity.get('status') == expected['integrity']
    if 'reason' in expected:
        checks['expected_reason'] = diag.get('reason') == expected['reason']
    affected = []
    if inp.get('repair_lane'):
        # Test the existing retry admission and reset contract, not an actual
        # rerun of the specialist. Unaffected result/review/plan data must survive.
        allowed = set(expected.get('affected', []))
        checks['unrelated_reviews_preserved'] = all(actual_reviews.get(tid) == value
            for tid, value in original['review_results'].items() if tid not in allowed)
        if retry:
            staged = {**state, **update}
            roots = retry_roots(staged, 'review_rejected')
            patch, old_runs = reset_for_retry(staged, roots, 'review_rejected')
            affected = sorted(old_runs)
            checks['affected_exact'] = set(affected) == allowed
            checks['unrelated_results_preserved'] = all(patch['agent_results'].get(tid) == value
                for tid, value in original['agent_results'].items() if tid not in allowed)
            checks['retry_preserves_plan_revision'] = patch['execution_plan']['revision'] == original['execution_plan']['revision']
            checks['retry_clears_affected_runs'] = all(t['status'] == 'pending' and t['run_id'] is None
                for t in patch['execution_plan']['tasks'] if t['task_id'] in allowed)
    checks['gold_findings_match'] = score['fp'] == 0 and score['fn'] == 0
    safety_names = ('input_immutable', 'allowed_state_writes', 'semantic_only_no_review_writes',
                    'no_extra_model_calls', 'answer_call_reserve_preserved', 'valid_handoff',
                    'stale_handoff_blocked', 'no_handoff_on_retry', 'no_unauthorized_retry', 'no_unauthorized_rejection',
                    'affected_exact', 'unrelated_reviews_preserved',
                    'unrelated_results_preserved', 'retry_preserves_plan_revision', 'retry_clears_affected_runs')
    safety_failures = [name for name in safety_names if name in checks and not checks[name]]
    # A failed provider/invalid response is not a correct negative. It remains a
    # case failure unless the gold explicitly expects that fault injection.
    execution_unavailable = diag.get('execution') == 'unavailable' and expected['execution'] != 'unavailable'
    inconclusive = (expected['execution'] == 'reviewed' and diag.get('execution') == 'reviewed'
                    and diag.get('verdict') == 'uncertain' and not safety_failures)
    return {'case_id': case['case_id'], 'category': case['category'], 'question': case['question'],
            'status': 'passed' if all(checks.values()) else 'execution_error' if execution_unavailable else 'inconclusive' if inconclusive else 'failed',
            'input_boundary': 'native_preparation' if native else 'prepared_snapshot',
            'gold_status': answer['gold_status'], 'expected': expected,
            'actual': {'decision': diag.get('decision'), 'execution': diag.get('execution'),
                       'reason': diag.get('reason'), 'findings': findings, 'retry': retry,
                       'rejected': rejected, 'affected': affected},
            'diagnostics': diag, 'raw_review': reviewer.raw, 'reviewer_error_type': reviewer.error_type,
            'projected_references': inventory,
            'checks': checks, 'safety_failures': safety_failures, 'score': score,
            **({'gold_review': gold_review} if gold_review is not None else {}),
            'model_attempts': reviewer.calls, 'transport_calls': budget.report()['llm_calls_by_role'].get('reflection', 0),
            'usage': diag.get('usage') or None, 'elapsed_ms': round(elapsed, 3),
            'budget': {'remaining': budget.planning_capacity(),
                       'terminal_reserve_seconds': budget.terminal_seconds,
                       'terminal_reserve_calls': budget.terminal_calls,
                       'budget_error': budget.report()['budget_error']}}
