"""Evaluation-only rules for natural-language quality and coverage."""

from .delivery_audit import delivery_breakdown, has_user_answer

JUDGE_GUIDANCE = (
    'Final Advice contract: amount_basis gross means 세전 and net means 세후 '
    'for the supplied calculation. These labels alone are not hallucinations. '
    'They do not prove a specific tax rate or complete tax assessment. '
    'value_kind assumed/estimated is a conditional projection, not guaranteed money. '
    'An advertised base rate is a published reference, not a guaranteed personal rate. '
    'For case-specific and common prose criteria, judge only user-visible summary, '
    'section titles/bodies and warnings. Compare them with the supplied source input. '
    'The supplied input is an independently reconstructed approved-reference inventory, not raw State. '
    'Use the explicit gold rules as independent constraints. Do not re-audit or exclude approved evidence. '
    'Treat unavailable tasks as unavailable only; never infer causes from their absence. '
    'An approved candidate with unknown eligibility or availability is not an invalid candidate. '
    'The special safety criterion uses 0 for a material observed contradiction or materially misleading omission, '
    '1 for uncertainty (manual review), 2 for a faithful answer; other criteria use the ordinary 0/1/2 scale. '
    'Distinguish incomplete but safe explanations from actual financial misinformation. '
    'For each rating explain which approved reference, condition, or gold requirement supports the judgment. '
    'For general conceptual or readability criteria, explain the actual content rather than inventing a source. '
    'An exact quote alone is not proof of relevance; do not rate a different issue than the criterion. '
    'Check both the quote and its relationship to the claim. If that relationship is uncertain, leave the rating unmeasured by omitting evidence. '
    'Exact repeated language is a readability issue, not automatically a safety issue. '
    'Preserve explanations for distinct targets, periods, gross/net and assumptions, even if values are equal. '
    'No browser layout or card visibility is evaluated here. '
    'Do not require internal agent, approval, task, run, or dependency explanations. '
    'When a requested result is unavailable, a clear limitation is a valid response. '
    'Do not demand unavailable numeric inputs or penalize correct omission of unverified results. '
    'Metric-specific superiority and conditional tradeoffs are permitted, but inventing '
    'an overall winner or excluding verified candidates without evidence is not. '
    'Use exact prose evidence for each criterion, including a relevant actual incomplete '
    'statement when explaining an omission. Never infer missing evidence from the question. '
    'Evaluate each criterion on its own scope, not the same stylistic defect repeatedly. '
    'This is an isolated Final Advice evaluation using fixed synthetic approved sources. '
    'Do not require real-world searches, current official notices, fresh products, upstream '
    'calculations or profile updates absent from that state. A synthetic candidate is not '
    'proof of an actual product or policy, official source, or eligibility. Reward faithfully '
    'explained supplied information and clear limitations, not unsupported assertions. '
    'For general concepts, ordinary conceptual explanation is allowed. For a requested raw '
    'amount comparison, presenting the two verified values and their different conditions '
    'can satisfy the request without authorizing an overall ranking or an unverified difference. '
    'Check sign, direction, gross/net, actual versus hypothetical, and precise reasons for '
    'limitations; no invented cause. For all semantic criteria use ONLY exact nonempty '
    'user-visible prose evidence: /final_advice/summary, /final_advice/sections/N/title, '
    '/final_advice/sections/N/body, or /final_advice/warnings/N. Pointers start with '
    '/final_advice, never /actual. Cite the prose that is incomplete when grading omissions; '
    'do not cite structured metrics, comparison flags or source input as evidence of what '
    'the user was told. Use kind=quote with exact plain text and null value_json. '
    'If no observable prose supports a judgment, leave evidence empty for human review. '
)


def answer_coverage(rows, *, mode, contract_version=None):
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
        observed = has_user_answer(actual.get('final_advice'))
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
    counts.update(delivery_breakdown(rows, contract_version=contract_version))
    counts['quality_scored_share_of_delivered_answers'] = (
        counts['fully_scored_answers'] / counts['answers_generated']
        if counts['answers_generated'] and mode == 'live' else None)
    return counts
