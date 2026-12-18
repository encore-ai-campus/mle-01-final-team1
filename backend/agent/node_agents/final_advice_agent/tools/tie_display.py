"""Compact approved comparison narration; do not modify comparison payloads."""
from __future__ import annotations

from .result_resolver import number


def tied_rows(comparison):
    if not comparison or comparison.get('status') != 'comparable_metrics':
        return []
    return [row for row in comparison.get('rows', [])
            if row.get('differences') and all(number(d.get('value')) == 0 for d in row['differences'])]


def zero_difference_keys(comparison):
    return {d['difference_ref'] for row in tied_rows(comparison) for d in row['differences']
            if 'difference_ref' in d}


def compact_zero_lines(body, token_pattern, comparison, declared):
    """Compress only pure, authorized zero-difference reference clauses."""
    from .semantic_delivery import compact_reference_clauses
    return compact_reference_clauses(body, declared, zero_difference_keys(comparison),
                                     fallback='같은 기준의 동률 지표는 비교 결과에서 확인할 수 있습니다.')
