"""Evaluation-only rules for natural-language quality and coverage."""

JUDGE_GUIDANCE = (
    'Final Advice contract: amount_basis gross means 세전 and net means 세후 '
    'for the supplied calculation. These labels alone are not hallucinations. '
    'They do not prove a specific tax rate or complete tax assessment. '
    'value_kind assumed/estimated is a conditional projection, not guaranteed money. '
    'An advertised base rate is a published reference, not a guaranteed personal rate. '
    'For case-specific and common prose criteria, judge only user-visible summary, '
    'section titles/bodies and warnings. Compare them with the supplied source input. '
    'Do not require internal agent, approval, task, run, or dependency explanations. '
    'When a requested result is unavailable, a clear limitation is a valid response. '
    'Do not demand unavailable numeric inputs or penalize correct omission of unverified results. '
    'Metric-specific superiority and conditional tradeoffs are permitted, but inventing '
    'an overall winner or excluding verified candidates without evidence is not. '
    'Use exact prose evidence for each criterion, including a relevant actual incomplete '
    'statement when explaining an omission. Never infer missing evidence from the question. '
    'Evaluate each criterion on its own scope, not the same stylistic defect repeatedly. '
)


def answer_coverage(rows, *, mode):
    """Denominators are gold intent, not just responses that happened to succeed."""
    answer_states = {'draft_ready', 'partial'}
    no_answer_states = {'needs_input', 'blocked', 'failed'}
    counts = dict(recorded_cases=len(rows), expected_answer_cases=0, expected_no_answer_cases=0,
                  ambiguous_expectation_cases=0, answers_generated=0,
                  expected_answers_generated=0, unexpected_answers=0,
                  expected_answer_not_generated=0, fully_scored_answers=0,
                  fully_scored_expected_answers=0, judge_attempted_cases=0,
                  judge_evidence_review_cases=0)
    for row in rows:
        statuses = set((row.get('expected') or {}).get('statuses', ['draft_ready', 'partial']))
        actual = row.get('actual') or {}
        observed = bool(actual.get('final_advice'))
        scored = mode == 'live' and observed and type((row.get('case_metrics') or {}).get('answer_quality_score')) in (int, float)
        if statuses and statuses <= answer_states:
            counts['expected_answer_cases'] += 1
            counts['expected_answers_generated'] += int(observed)
            counts['fully_scored_expected_answers'] += int(scored)
        elif statuses and statuses <= no_answer_states:
            counts['expected_no_answer_cases'] += 1
            counts['unexpected_answers'] += int(observed)
        else:
            counts['ambiguous_expectation_cases'] += 1
        obs = row.get('observations') or {}
        counts['answers_generated'] += int(observed)
        counts['fully_scored_answers'] += int(scored)
        counts['judge_attempted_cases'] += int(bool(obs.get('judge_calls')))
        counts['judge_evidence_review_cases'] += int(obs.get('judge_status') == 'review')
    n = counts['expected_answer_cases']
    counts['expected_answer_not_generated'] = n - counts['expected_answers_generated']
    counts['expected_answer_generation_rate'] = counts['expected_answers_generated'] / n if n else None
    counts['expected_answer_quality_coverage'] = counts['fully_scored_expected_answers'] / n if n and mode == 'live' else None
    return counts
