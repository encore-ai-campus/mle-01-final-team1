"""Small, advisory-only reflection contracts. No financial decision authority."""
from __future__ import annotations

from dataclasses import dataclass

MAX_INPUT_BYTES = 14_000
MAX_FINDINGS = 4
MAX_REFS_PER_FINDING = 8
MAX_OUTPUT_TOKENS = 800
REVIEW_TIMEOUT_SECONDS = 5

ACTIONS = {
    'objective_gap': 'check_requested_coverage',
    'scope_mismatch': 'explain_actual_scope',
    'combination_uncertain': 'clarify_unverified_combination',
}
ASSESSMENTS = ('no_issue_detected', 'possible_issue', 'uncertain')
SCHEMA = {
    'type': 'object', 'additionalProperties': False,
    'required': ['assessment', 'findings'],
    'properties': {
        'assessment': {'type': 'string', 'enum': list(ASSESSMENTS)},
        'findings': {'type': 'array', 'items': {
            'type': 'object', 'additionalProperties': False,
            'required': ['type', 'question_quote', 'task_refs', 'evidence_refs'],
            'properties': {
                'type': {'type': 'string', 'enum': list(ACTIONS)},
                'question_quote': {'type': 'string'},
                'task_refs': {'type': 'array', 'items': {'type': 'string'}},
                'evidence_refs': {'type': 'array', 'items': {'type': 'string'}},
            },
        }},
    },
}


@dataclass(frozen=True)
class Settings:
    # Off/shadow are explicit injection modes for offline evaluation only.
    mode: str = 'active'
    model: str = ''
    timeout: int = REVIEW_TIMEOUT_SECONDS

    @classmethod
    def for_runtime(cls):
        """Always active; inherit the existing full-schema planning model.

        No Reflection-specific environment variables, model names or mode flags.
        The decision-only model override is intentionally not used.
        """
        from agent.supervisor.services.llm.model_settings import model_for
        return cls(model=model_for('planning'))


class InvalidReview(ValueError):
    """Invalid optional reviewer output, never a failed financial result."""


def _ids(value, allowed):
    if (not isinstance(value, list) or len(value) > MAX_REFS_PER_FINDING
            or any(not isinstance(x, str) or x not in allowed for x in value)
            or len(set(value)) != len(value)):
        raise InvalidReview('INVALID_REFERENCES')
    return value


def validate_review(raw, projection):
    """Validate model claims as *hypotheses*. Never validate eligibility here.

    Strictly fail closed for the optional review, not for the consultation. A
    literal quote and valid references do not establish semantic correctness.
    """
    if (not isinstance(raw, dict) or set(raw) != {'assessment', 'findings'}
            or raw['assessment'] not in ASSESSMENTS or not isinstance(raw['findings'], list)
            or len(raw['findings']) > MAX_FINDINGS
            or bool(raw['findings']) != (raw['assessment'] == 'possible_issue')):
        raise InvalidReview('INVALID_REVIEW_ENVELOPE')
    tasks = {t['task_id']: t for t in projection['tasks']}
    refs = {r['ref']: r for r in projection['references']}
    findings = []
    seen = set()
    suppressed = 0
    for row in raw['findings']:
        if (not isinstance(row, dict) or set(row) != {'type', 'question_quote', 'task_refs', 'evidence_refs'}
                or not isinstance(row['type'], str) or row['type'] not in ACTIONS):
            raise InvalidReview('INVALID_FINDING')
        kind, quote = row['type'], row['question_quote']
        if (not isinstance(quote, str) or quote != quote.strip()
                or not 6 <= len(quote) <= 240 or quote not in projection['question']):
            raise InvalidReview('INVALID_QUESTION_QUOTE')
        task_ids = _ids(row['task_refs'], tasks)
        evidence_ids = _ids(row['evidence_refs'], refs)
        owners = {refs[r]['task_id'] for r in evidence_ids}
        if not owners <= set(task_ids):
            raise InvalidReview('EVIDENCE_SCOPE_MISMATCH')
        if kind == 'scope_mismatch' and not task_ids:
            raise InvalidReview('MISSING_TASK_SCOPE')
        if kind == 'combination_uncertain' and len(owners) < 2:
            raise InvalidReview('MISSING_COMBINATION_EVIDENCE')
        # Do not restate a known structural gap as a newly discovered issue.
        if (kind == 'objective_gap' and task_ids and not evidence_ids
                and all(tasks[t]['coverage'] in ('partial', 'unavailable', 'excluded') for t in task_ids)):
            suppressed += 1
            continue
        # A comparison already rejected by the native comparator is not a new
        # cross-scenario issue. A within-scenario combination is a distinct case.
        if (kind == 'combination_uncertain' and projection['comparison_status'] == 'not_comparable'
                and len({tasks[t]['scenario_id'] for t in owners if tasks[t]['scenario_id'] is not None}) > 1):
            suppressed += 1
            continue
        key = (kind, quote, tuple(sorted(task_ids)), tuple(sorted(evidence_ids)))
        if key in seen:
            suppressed += 1
            continue
        seen.add(key)
        findings.append({'type': kind, 'question_quote': quote,
                         'task_refs': list(task_ids), 'evidence_refs': list(evidence_ids),
                         'action': ACTIONS[kind]})
    verdict = raw['assessment']
    if verdict == 'possible_issue' and not findings:
        verdict = 'no_issue_detected'
    return verdict, findings, suppressed
