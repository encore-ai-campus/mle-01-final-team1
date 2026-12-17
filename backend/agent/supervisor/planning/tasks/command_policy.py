"""Bounded specialist commands: purpose and user conditions, not retrieval methods."""
from __future__ import annotations
import re


def explicit_rate_sort(question):
    """Return a concrete sort only for an explicitly stated rate basis AND order."""
    compact = re.sub(r'\s+', '', question)
    if re.search(r'제외|말고|아니라|정정|취소', compact):
        return None
    patterns = ((r'기본금리(?:가|이)?(?:가장|제일)?(?:높은|높게|내림차순|상위)', 'base_rate'),
                (r'최고금리(?:가|이)?(?:가장|제일)?(?:높은|높게|내림차순|상위)', 'max_rate'))
    fields = [field for pattern, field in patterns if re.search(pattern, compact)]
    return fields[0] if len(fields) == 1 else None


def explicit_term(question):
    """One exact duration, never a range, lower bound, or multiple alternatives."""
    from agent.supervisor.context.intake import DURATION, months
    if re.search(r'이상|이하|미만|초과|최소|최대|정도|대략|사이|[~～]', question):
        return None
    matches = list(re.finditer(DURATION, question))
    if len(matches) != 1:
        return None
    m = matches[0]
    # A future spending date is not a product maturity condition.
    if re.match(r'\s*(?:뒤|후|지나|이내|이전)', question[m.end():]):
        return None
    return months(m[0])


def public_count(question):
    """User count or existing server candidate cap; no substring of a larger count."""
    matches = re.findall(r'(?<![\d])([1-3]|한|두|세)\s*(?:개|곳)(?![\d])', question)
    if len(set(matches)) != 1:
        return 3
    value = matches[0]
    return int(value) if value.isdigit() else {'한': 1, '두': 2, '세': 3}[value]


ASPECT_ALIASES = {
    '금리': ('금리', '이율', '이자율'),
    '가입조건': ('가입조건', '가입자격', '가입대상', '가입가능', '가입할수'),
    '중도해지조건': ('중도해지', '해지조건', '해지수수료'),
    '중도상환조건': ('중도상환', '조기상환', '상환수수료'),
    '상환방식': ('상환방식', '상환방법', '상환유형'),
    '판매조건': ('판매조건', '판매여부', '판매중'),
    '신청기간': ('신청기간', '모집기간', '접수기간', '신청일', '언제신청', '언제까지'),
    '신청방법': ('신청방법', '신청절차', '어떻게신청', '신청링크'),
    '지원내용': ('지원내용', '혜택', '지원금', '지원액', '얼마지원'),
    '자격조건': ('자격조건', '신청자격', '지원대상', '자격', '신청가능', '신청할수'),
    '중복수혜조건': ('중복수혜', '중복지원', '동시수혜', '동시에신청'),
}


def grounded_aspects(question, aspects):
    compact = re.sub(r'\s+', '', question)
    return [a for a in dict.fromkeys(aspects) if any(alias in compact for alias in ASPECT_ALIASES.get(a, (a,)))]


PRODUCT_ELIGIBILITY_FIELDS = ('product_name', 'institution_name', 'eligible_member', 'join_method',
                              'special_condition', 'additional_note', 'min_subscription_amount_krw')
PRODUCT_CALCULATION_FIELDS = ('product_name', 'institution_name', 'rate_options', 'rate_type',
                              'min_subscription_amount_krw', 'eligible_member', 'special_condition',
                              'additional_note', 'repayment_method', 'join_method')
POLICY_ELIGIBILITY_FIELDS = ('policy_name', 'eligibility_conditions', 'income_condition_note',
                             'min_age', 'max_age', 'application_status', 'application_period')


def append_scope(objective, quote, constraints):
    """Retain the original scope once; constraints are never replaced by inference."""
    already = bool(quote and quote in objective)
    segments = ([] if already or not quote else [quote])
    segments += [c for c in dict.fromkeys(constraints) if c and c not in quote and c not in objective]
    if segments:
        objective += ' 사용자 요청 범위(원문): ' + ' / '.join(segments) + '.'
    guard = '이 범위만 수행; 제외 조건 유지; 검색·계산 방법은 담당 Agent에 위임.'
    if (quote or constraints) and guard not in objective:
        objective += ' ' + guard
    return objective
