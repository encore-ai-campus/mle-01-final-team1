"""Build a human review sheet and score completed Q1-Q9 E2E results.

The API runner records observations only. This script never calls the API or
an LLM; it requires explicit human scores and an explicit pass threshold.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import defaultdict
from pathlib import Path


DEFAULT_GOLDEN = Path(__file__).resolve().parents[2] / 'data/evaluation/e2e_golden_cases_v2.csv'
FIELDS = ('test_id', 'kind', 'criterion_index', 'criterion', 'score_or_present', 'reviewer', 'evidence_note')


def read_golden(path: Path) -> list[dict]:
    with path.open(encoding='utf-8-sig', newline='') as handle:
        cases = list(csv.DictReader(handle))
    if not cases or len({row['test_id'] for row in cases}) != len(cases):
        raise ValueError('Golden cases must have unique test_id values')
    for case in cases:
        outcomes = json.loads(case['required_outcomes_json'])
        fatals = json.loads(case['fatal_errors_json'])
        if not isinstance(outcomes, list) or not isinstance(fatals, list):
            raise ValueError(f"{case['test_id']}: outcome/fatal arrays required")
        if len(outcomes) != 7 or int(case['max_score']) != 14:
            raise ValueError(f"{case['test_id']}: expected seven 0/1/2 outcomes and max_score=14")
    return cases


def rubric_rows(cases: list[dict]) -> list[dict]:
    result = []
    for case in cases:
        for kind, key in (('outcome', 'required_outcomes_json'), ('fatal', 'fatal_errors_json')):
            for index, criterion in enumerate(json.loads(case[key]), 1):
                result.append(dict(test_id=case['test_id'], kind=kind,
                                   criterion_index=str(index), criterion=criterion,
                                   score_or_present='', reviewer='', evidence_note=''))
    return result


def write_csv(path: Path, rows: list[dict], fields: tuple[str, ...]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8-sig', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def read_review(path: Path, expected: list[dict]) -> dict[tuple[str, str, str], dict]:
    with path.open(encoding='utf-8-sig', newline='') as handle:
        rows = list(csv.DictReader(handle))
    wanted = {(r['test_id'], r['kind'], r['criterion_index']): r for r in expected}
    actual = {}
    for row in rows:
        key = (row.get('test_id'), row.get('kind'), row.get('criterion_index'))
        if key not in wanted or key in actual or row.get('criterion') != wanted[key]['criterion']:
            raise ValueError(f'Unknown, duplicate, or changed review criterion: {key}')
        actual[key] = row
    if actual.keys() != wanted.keys():
        raise ValueError('Review sheet is missing rubric rows')
    return actual


def score_cases(cases: list[dict], results: list[dict], review: dict, threshold: int) -> list[dict]:
    observed = {row['test_id']: row for row in results}
    if len(observed) != len(results):
        raise ValueError('Duplicate test_id in raw results')
    if not set(observed) <= {row['test_id'] for row in cases}:
        raise ValueError('Raw results contain a test_id outside this golden set')
    grouped = defaultdict(list)
    for key, value in review.items():
        grouped[key[0]].append(value)
    graded = []
    for case in cases:
        cid = case['test_id']
        result = observed.get(cid)
        status = result.get('status') if result else 'not_run'
        criteria = grouped[cid]
        pending = []
        outcome_scores = []
        fatal_hits = []
        reviewers = set()
        for row in criteria:
            value = (row.get('score_or_present') or '').strip().lower()
            reviewer = (row.get('reviewer') or '').strip()
            if not reviewer or not value:
                pending.append(f"{row['kind']}:{row['criterion_index']}")
                continue
            reviewers.add(reviewer)
            if row['kind'] == 'outcome':
                if value not in {'0', '1', '2'}:
                    raise ValueError(f'{cid}: outcome score must be 0, 1, or 2')
                outcome_scores.append(int(value))
            else:
                if value not in {'yes', 'no'}:
                    raise ValueError(f'{cid}: fatal presence must be yes or no')
                if value == 'yes':
                    fatal_hits.append(int(row['criterion_index']))
        if len(reviewers) > 1:
            raise ValueError(f'{cid}: use one reviewer identity per case')
        if status not in ('completed', 'partial') or result.get('blocker'):
            verdict = 'execution_failed' if result else 'not_run'
        elif pending:
            verdict = 'review_pending'
        else:
            verdict = 'passed' if sum(outcome_scores) >= threshold and not fatal_hits else 'failed'
        graded.append(dict(test_id=cid, execution_status=status, verdict=verdict,
                           score=sum(outcome_scores) if not pending else None, max_score=14,
                           fatal_indices=fatal_hits, pending_criteria=pending,
                           reviewer=next(iter(reviewers), None)))
    return graded


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--golden', type=Path, default=DEFAULT_GOLDEN)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--template', type=Path, help='Write a blank human review CSV')
    mode.add_argument('--score', action='store_true', help='Score an existing review CSV')
    parser.add_argument('--results', type=Path, help='raw_results.json from run_e2e_golden.py')
    parser.add_argument('--review', type=Path, help='Filled copy of the review template')
    parser.add_argument('--threshold', type=int, help='Explicit pass threshold, e.g. 11 of 14')
    parser.add_argument('--out', type=Path, help='Output JSON report for --score')
    args = parser.parse_args()
    cases = read_golden(args.golden)
    expected = rubric_rows(cases)
    if args.template:
        write_csv(args.template, expected, FIELDS)
        print(f'Review template: {args.template} ({len(expected)} criteria)')
        return 0
    if not args.results or not args.review or not args.out or args.threshold is None:
        parser.error('--score requires --results, --review, --threshold, and --out')
    if not 0 <= args.threshold <= 14:
        parser.error('--threshold must be between 0 and 14')
    results = json.loads(args.results.read_text(encoding='utf-8'))
    if not isinstance(results, list):
        raise ValueError('raw_results.json must contain a list')
    review = read_review(args.review, expected)
    graded = score_cases(cases, results, review, args.threshold)
    counts = {name: sum(row['verdict'] == name for row in graded)
              for name in ('passed', 'failed', 'review_pending', 'execution_failed', 'not_run')}
    report = dict(schema_version='e2e_v2_human_review_v1', threshold=args.threshold,
                  golden_sha256=sha256(args.golden), results_sha256=sha256(args.results),
                  review_sha256=sha256(args.review), counts=counts, cases=graded,
                  all_cases_reviewed=counts['review_pending'] == counts['not_run'] == counts['execution_failed'] == 0,
                  note='A completed review is a human rubric result; API success alone is not a pass.')
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f"Scored {len(graded)} cases: {counts}")
    return 0 if report['all_cases_reviewed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
