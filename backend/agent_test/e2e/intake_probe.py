"""Offline first-turn diagnostic. A deferred field can still be recovered by the graph."""
from collections import Counter

from agent.consultation.context import extract_inputs
from agent_test.common.schema import load_cases
from .graph_checks import validate_case


def probe(case):
    validate_case(case)
    rule = case['expected']['turns'][0]
    values = {k: v['value'] for k, v in extract_inputs(case['question'], 'probe').items()}
    required = rule.get('exclusive_inputs', {})
    unexpected = set(rule.get('unresolved_fields', [])) & values.keys()
    wrong = {k for k, v in required.items() if k in values and values[k] != v}
    missing = required.keys() - values.keys()
    status = 'conflict' if wrong or unexpected else 'deferred' if missing else 'matched'
    return status, sorted(wrong | unexpected | missing)


def main():
    totals = {}
    for case in load_cases('e2e', 'generalization'):
        split = case['capability'].split(' / ')[0]
        status, fields = probe(case)
        totals.setdefault(split, Counter())[status] += 1
        print(case['case_id'], split, status, *fields)
    for split, counts in totals.items():
        print(split, dict(counts))


if __name__ == '__main__':
    main()
