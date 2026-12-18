"""Narrow natural-language authority checks on existing scenario results.

This is a presentation repair gate, not a new financial validator. It never
changes comparison rows, eligibility, ranking authority or execution status.
Only explicit positive claims of forbidden quantitative comparison are caught.
"""
from __future__ import annotations

import re

from ..contracts import AdviceContractError
from .reference_forms import TOKEN
from .source_text import safe_source_text

# A specific affirmative comparison claim, not 'compare the conditions',
# a question, a caveat or a side-by-side presentation of individual results.
_POSITIVE = re.compile(
    r'(?:동일\s*(?:한\s*)?기준(?:의|으로)?\s*(?:정량\s*)?비교|'
    r'정량\s*비교|차액\s*비교|(?:금액|수치|결과)(?:을|를)?\s*(?:직접\s*)?비교)'
    r'\s*(?:(?:가|는|은|도|할)\s*)?(?:가능(?:합니다|합니다만|하다|하고|하며|한\s*상태)|수\s*있(?:습니다|다|고|으며))'
    r'|비교(?:에|용으로|\s*자료로)\s*(?:그대로\s*)?(?:사용|활용|반영|포함)(?:해도\s*되|할\s*수\s*있|가능|합니다)'
    r'|(?:전략|방안|대안)(?:이|가|은|는)?\s*(?:실행|선택)\s*(?:가능(?:합니다|하다|하며)|할\s*수\s*있(?:습니다|다))'
)
_NEGATED = re.compile(r'(?:비교|사용|활용|반영|실행|선택)\s*(?:가|는|은|도|할)?\s*(?:불가|불가능|보류|제한|금지|하지\s*않|하지\s*못|할\s*수\s*없|수\s*없|하면\s*안)|가능(?:하지\s*않|하지\s*못|여부|성)|확인\s*(?:필요|전에는)|[?？]')
_SIDE_BY_SIDE = re.compile(r'나란히|참고용|병렬|조건(?:을|를|의)?\s*비교')


def _mentions(text, label):
    return bool(safe_source_text(label) and len(label) <= 120 and re.search(r'(?<![\w])' + re.escape(label) + r'(?=$|[^\w]|[은는이가을를의와과로])', text))


def validate_comparison_prose(resolved, text, *, field):
    """Reject explicit unauthorized use of an infeasible result in comparison.

    A partially comparable case may still contain valid rows. In that case
    only an explicit infeasible reference/branch in the clause is restricted.
    The existing global ranking/candidate gate stays separate and unchanged.
    """
    if not isinstance(text, str) or len(resolved.scenarios) < 2:
        return
    synthesis = getattr(resolved, 'advice_hierarchy', {}).get('synthesis', {})
    status = synthesis.get('metric_comparison')
    if status not in ('not_comparable', 'comparable_metrics'):
        return
    invalid = {k: i for k, i in resolved.items.items() if i['kind'] == 'M' and i['payload'].get('feasible') is False}
    invalid_sids = {i['payload'].get('scenario_id') for i in invalid.values()}
    labels = [s.get('label') for s in resolved.scenarios if s.get('id') in invalid_sids]
    for sentence in re.split(r'(?<=[.!?。！？])(?=\s|$)|\n+|;', text):
        for match in _POSITIVE.finditer(sentence):
            # Negation or a question in the *same clause* can make it safe.
            # A separate 'not executable, but can compare' clause cannot.
            left = re.split(r'[,;]|(?:지만|으나|반면|다만|그러나|하지만)\s*', sentence[:match.start()])[-1]
            right = re.split(r'[,;]|(?:지만|으나|반면|다만|그러나|하지만)\s*', sentence[match.end():])[0]
            clause = left + match.group() + right
            if _NEGATED.search(clause) or (_SIDE_BY_SIDE.search(clause) and not re.search(r'동일\s*(?:한\s*)?기준|정량\s*비교|차액\s*비교', clause)):
                continue
            refs = set(TOKEN.findall(clause))
            bad = bool(refs.intersection(invalid) or any(_mentions(clause, label) for label in labels))
            execution_claim = bool(re.search(r'전략|방안|대안', match.group()) and re.search(r'실행|선택', match.group()))
            if bad or (status == 'not_comparable' and not execution_claim):
                raise AdviceContractError('COMPARISON_PROSE_MISMATCH', details={
                    'field': field, 'reason': 'comparison_authority_not_granted'})


def repair_comparison_warning(resolved, value, *, field):
    """Warnings have no ref syntax. Preserve safe sentences; neutralize only
    a positively detected contradiction of existing authority."""
    parts = []
    for sentence in re.split(r'(?<=[.!?。！？])(?=\s|$)|\n+', value):
        if not sentence.strip():
            continue
        try:
            validate_comparison_prose(resolved, sentence, field=field)
        except AdviceContractError as exc:
            if str(exc) != 'COMPARISON_PROSE_MISMATCH':
                raise
            sentence = '개별 가정 결과는 참고할 수 있지만, 확인되지 않은 동일 기준 차이와 실행 가능성은 확정하지 않습니다.'
        parts.append(sentence.strip())
    return ' '.join(dict.fromkeys(parts))
