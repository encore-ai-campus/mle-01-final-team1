"""Final Advice-only grading completion policy; shared agents remain unchanged."""
from collections import Counter
from statistics import mean

VERSION = 'agent_eval.v9_3_composition'
SUPPORTED_CONTRACTS = ('agent_eval.v9_1_composition', 'agent_eval.v9_2_composition', VERSION)
UNEXECUTED = {'execution_error', 'not_run', 'not_supported'}


def apply_completion(row, config):
    """Keep the common observed score but never call incomplete grading final.

    Weight coverage counts measured checks within each applicable group, not
    just whether the group has at least one value. Deliberate N/A is excluded.
    Critical/must-pass failures are still failures even if another gate is pending.
    """
    if row.get('status') in UNEXECUTED:
        row['grading_status'] = 'unexecuted'
        return
    checks = row.get('checks', [])
    applicable = [c for c in checks if c.get('status') != 'not_applicable']
    pending = [c.get('name') for c in applicable if c.get('status') not in ('pass', 'fail')
               or c.get('score') is None]
    weights = config['weights']
    fractions = {}
    for name in weights:
        group = [c for c in applicable if c.get('group') == name and c.get('include_in_score', True)]
        if group:
            fractions[name] = sum(c.get('score') is not None and c.get('status') in ('pass', 'fail')
                                  for c in group) / len(group)
    total = sum(weights[g] for g in fractions)
    covered = sum(weights[g] * f for g, f in fractions.items())
    complete = bool(applicable and total and not pending and row.get('score') is not None and not row.get('review_note'))
    row['observed_score'] = row.get('score')
    row['grading_status'] = 'complete' if complete else 'incomplete'
    row['grading_pending_checks'] = pending
    row['grading_weight_coverage'] = covered / total if total else None
    row['grading_applicable_weight'] = total
    if not complete:
        row['score'] = None
    metrics = row.setdefault('case_metrics', {})
    metrics.update(grading_complete=float(complete), grading_weight_coverage=row['grading_weight_coverage'],
                   complete_case_score=row['score'], observed_case_score=row['observed_score'])


def grading_summary(rows):
    counts = Counter()
    pending = Counter()
    complete_scores, observed_scores = [], []
    coverage = {}
    for row in rows:
        for c in row.get('checks', []):
            name = c.get('name')
            if not isinstance(name, str):
                continue
            stats = coverage.setdefault(name, dict(applicable=0, measured=0, pending=0, not_applicable=0))
            if c.get('status') == 'not_applicable':
                stats['not_applicable'] += 1
            else:
                stats['applicable'] += 1
                measured = c.get('status') in ('pass', 'fail') and c.get('score') is not None
                stats['measured' if measured else 'pending'] += 1
        status = row.get('grading_status') or ('unexecuted' if row.get('status') in UNEXECUTED else 'incomplete')
        counts[status] += 1
        pending.update(row.get('grading_pending_checks', []))
        for target, key in ((complete_scores, 'score'), (observed_scores, 'observed_score')):
            if (key != 'score' or status == 'complete') and type(row.get(key)) in (int, float):
                target.append(row[key])
    return {'grading_status_counts': dict(counts), 'pending_checks': dict(pending),
            'check_coverage': dict(sorted(coverage.items())),
            'complete_case_score': {'mean': mean(complete_scores) if complete_scores else None, 'n': len(complete_scores)},
            'observed_case_score': {'mean': mean(observed_scores) if observed_scores else None, 'n': len(observed_scores)},
            'gold_approval_pending': sum(row.get('gold_status') not in ('approved', 'frozen') for row in rows),
            'note': 'Partial scores are observations only. Deliberate N/A is excluded from applicable weight. Complete grading does not imply gold approval.'}
