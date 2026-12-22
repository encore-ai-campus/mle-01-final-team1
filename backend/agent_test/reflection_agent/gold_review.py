"""Post-score, human-review annotations; never a second oracle or a model input.

Bind each note to the exact question/answer pair. A plausible extra finding
remains a strict false positive until the gold is explicitly revised and
versioned by a human. No automatic approval, pass override or score adjustment.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

NOTES = Path(__file__).with_name('gold_review_notes.json')
SCHEMA = 'reflection_gold_review.v1'


def pair_digest(case, answer):
    return hashlib.sha256(json.dumps((case, answer), ensure_ascii=False,
        sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def annotate_gold_review(case, answer, findings, score, owners, *, matcher, path=None):
    """Annotate only unmatched findings using the same strict scope matcher.

    The annotation is informational. Missing or stale annotations never alter
    the base score; malformed annotations get an explicit diagnostic.
    """
    if path is None:
        path = NOTES
    try:
        raw = path.read_bytes()
        data = json.loads(raw.decode('utf-8-sig'))
        if not isinstance(data, dict) or data.get('schema_version') != SCHEMA:
            raise ValueError('INVALID_REVIEW_SCHEMA')
        rows = data['cases']
        if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
            raise ValueError('INVALID_REVIEW_ROWS')
        candidates = [r for r in rows if r.get('case_id') == case['case_id']]
        if not candidates:
            return None
        if len(candidates) != 1:
            raise ValueError('DUPLICATE_REVIEW_NOTE')
        note = candidates[0]
        result = {'schema_version': SCHEMA, 'notes_sha256': hashlib.sha256(raw).hexdigest(),
                  'strict_score_unchanged': True}
        if note.get('pair_sha256') != pair_digest(case, answer):
            return {**result, 'status': 'stale_annotation'}
        if note.get('status') != 'review_required' or not isinstance(note.get('rationale'), str):
            raise ValueError('INVALID_REVIEW_STATUS')
        targets = note['candidate_findings']
        if not isinstance(targets, list) or not targets or len(targets) > 4:
            raise ValueError('INVALID_REVIEW_TARGETS')
        indices = score['unmatched_findings']
        possible = matcher([findings[i] for i in indices], targets, owners)
        return {**result, 'status': 'review_required', 'rationale': note['rationale'],
                'candidate_match_count': possible['tp'],
                'matched_unmatched_finding_indices': [indices[m['finding_index']] for m in possible['matches']]}
    except (OSError, UnicodeError, ValueError, TypeError, KeyError, IndexError, AttributeError) as exc:
        return {'schema_version': SCHEMA, 'status': 'annotation_unavailable',
                'error_type': type(exc).__name__, 'strict_score_unchanged': True}
