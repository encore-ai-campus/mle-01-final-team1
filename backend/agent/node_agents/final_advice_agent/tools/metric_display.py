"""Canonical display semantics for already verified Final Advice references.

No calculation, ranking, or source promotion. Labels are keyed by native metric
names. The installer supplies the existing label registries without duplication.
"""
from __future__ import annotations

import re

from ..contracts import AdviceContractError

# The installer inserts the existing native label registries here.
# BEGIN_NATIVE_LABELS
METRIC_LABELS = {'achievement_pct': '목표 달성률',
 'affordable_principal_krw': '상환 예산 기준 감당 가능한 원금',
 'average_rate': '평균금리',
 'base_rate': '기본금리',
 'comparison_assets_krw': '비교 종료일 자산',
 'deposit_total_krw': '보유 현금',
 'emergency_reserve_krw': '비상금',
 'ending_cash_krw': '예상 가용 현금',
 'extra_principal_repaid_krw': '추가상환한 원금',
 'funding_gap_at_horizon_krw': '평가 종료일 목표 부족액',
 'funding_gap_krw': '목표 부족액',
 'gross_interest_krw': '세전 이자',
 'gross_maturity_krw': '세전 만기액',
 'horizon_months': '평가 기간',
 'housing_total_cost_krw': '비교 기간 주거비 총액',
 'hypothetical_loan_principal_krw': '부족분 가정 대출 원금',
 'immediate_cash_outflow_krw': '즉시 상환 및 수수료 지출',
 'immediate_net_refunds_krw': '즉시 순환급금',
 'interest_saved_krw': '조기상환 이자 절감액',
 'jeonse_deposit_krw': '전세보증금',
 'loan_principal_krw': '가정 대출 원금',
 'loan_total_cost_krw': '가정 대출 이자 및 수수료',
 'loan_total_interest_krw': '가정 대출 총 이자',
 'locked_own_deposit_krw': '보증금에 묶인 자기자금',
 'max_payment_krw': '최대 월 상환액',
 'max_rate': '최고금리',
 'min_rate': '최저금리',
 'min_subscription_amount_krw': '최소 가입 금액',
 'monthly_budget_shortfall_krw': '월 예산 부족액',
 'monthly_contribution_krw': '월 납입액',
 'monthly_deficit_krw': '월 부족액',
 'monthly_housing_cost_krw': '월 주거비',
 'monthly_limit_krw': '월 한도',
 'monthly_loan_interest_krw': '월 대출 이자',
 'monthly_max_loan_payment_krw': '최대 월 대출 상환액',
 'monthly_payment_shortfall_krw': '월 상환 예산 부족액',
 'monthly_remaining_budget_krw': '월 잔여 예산',
 'monthly_required_krw': '월 필요 납입액',
 'monthly_surplus_krw': '월 잉여액',
 'months': '기간',
 'net_gain_or_loss_krw': '원금 대비 순손익',
 'net_interest_krw': '세후 이자',
 'net_maturity_krw': '세후 만기액',
 'net_position_krw': '목표저축에서 잔여부채를 뺀 순포지션',
 'net_saving_krw': '수수료 차감 후 순절감액',
 'net_worth_krw': '순자산',
 'new_savings_capacity_krw': '신규 저축 가능액',
 'own_funds_krw': '투입할 자기자금',
 'principal_krw': '원금',
 'projected_goal_amount_krw': '예상 목표 금액',
 'projected_net_worth_krw': '예상 순자산',
 'projected_total_assets_krw': '예상 총자산',
 'projected_total_debt_krw': '예상 잔여부채',
 'refund_krw': '비용 차감 후 해지 환급금',
 'refundable_deposit_krw': '반환 가정 보증금',
 'released_mandatory_cash_krw': '완제 등으로 남은 의무상환 예산',
 'remaining_cash_krw': '가용 현금',
 'remaining_debt_krw': '잔여부채',
 'remaining_loan_principal_krw': '잔여 대출 원금',
 'required_monthly_contribution_krw': '필요 월 납입액',
 'required_months': '필요 기간',
 'retained_contract_value_krw': '유지 계약 종료일 가치',
 'support_amount_krw': '자료상 지원액',
 'target_period_months': '목표일까지 남은 기간',
 'term_months': '상품 기간',
 'theoretical_upper_bound_krw': '이론적 대출 원금 상한',
 'total_assets_krw': '총자산',
 'total_cash_support_krw': '예상 현금 지원',
 'total_debt_krw': '총부채',
 'total_expense_offset_krw': '예상 지출 절감',
 'total_interest_krw': '총 이자',
 'total_loan_interest_krw': '예상 대출 이자',
 'total_prepayment_fees_krw': '추가상환 수수료 합계',
 'total_product_interest_krw': '예상 상품 이자',
 'upfront_fee_shortfall_krw': '선납 수수료 부족액'}
SCOPED_METRIC_LABELS = {'affordable_principal_krw': '상환 예산 기준 감당 가능한 원금',
 'comparison_assets_krw': '비교 종료일 자산',
 'extra_principal_repaid_krw': '추가상환한 원금',
 'funding_gap_at_horizon_krw': '평가 종료일 목표 부족액',
 'housing_total_cost_krw': '비교 기간 주거비 총액',
 'hypothetical_loan_principal_krw': '부족분 가정 대출 원금',
 'immediate_cash_outflow_krw': '즉시 상환 및 수수료 지출',
 'immediate_net_refunds_krw': '즉시 순환급금',
 'interest_saved_krw': '조기상환 이자 절감액',
 'loan_principal_krw': '가정 대출 원금',
 'loan_total_cost_krw': '가정 대출 이자 및 수수료',
 'loan_total_interest_krw': '가정 대출 총 이자',
 'locked_own_deposit_krw': '보증금에 묶인 자기자금',
 'max_payment_krw': '최대 월 상환액',
 'monthly_budget_shortfall_krw': '월 예산 부족액',
 'monthly_housing_cost_krw': '월 주거비',
 'monthly_loan_interest_krw': '월 대출 이자',
 'monthly_max_loan_payment_krw': '최대 월 대출 상환액',
 'monthly_payment_shortfall_krw': '월 상환 예산 부족액',
 'monthly_remaining_budget_krw': '월 잔여 예산',
 'monthly_required_krw': '월 필요 납입액',
 'net_gain_or_loss_krw': '원금 대비 순손익',
 'net_position_krw': '목표저축에서 잔여부채를 뺀 순포지션',
 'net_saving_krw': '수수료 차감 후 순절감액',
 'refund_krw': '비용 차감 후 해지 환급금',
 'refundable_deposit_krw': '반환 가정 보증금',
 'released_mandatory_cash_krw': '완제 등으로 남은 의무상환 예산',
 'remaining_cash_krw': '가용 현금',
 'remaining_debt_krw': '잔여부채',
 'remaining_loan_principal_krw': '잔여 대출 원금',
 'required_months': '필요 기간',
 'retained_contract_value_krw': '유지 계약 종료일 가치',
 'target_period_months': '목표일까지 남은 기간',
 'theoretical_upper_bound_krw': '이론적 대출 원금 상한',
 'total_interest_krw': '총 이자',
 'total_prepayment_fees_krw': '추가상환 수수료 합계',
 'upfront_fee_shortfall_krw': '선납 수수료 부족액'}
# END_NATIVE_LABELS

METRIC_LABELS.update({
    'monthly_budget_krw': '월 저축 예산',
    'target_amount_krw': '목표 금액',
    'fixed_principal_krw': '적립 원금',
    'additional_liquid_savings_krw': '별도 유동 저축',
    'remaining_months': '남은 계약 기간',
    'keep_interest_krw': '기존 계약 유지 시 세전 이자',
    'break_even_rate_pct': '손익분기 금리',
    'tax_krw': '세금',
    'confirmed_refund_krw': '확인된 해지 환급금',
    'estimated_refund_krw': '예상 해지환급금',
    'fees_krw': '수수료',
    'clawback_krw': '환수액',
    'first_month_payment_krw': '첫 달 상환액',
    'last_month_payment_krw': '마지막 달 상환액',
    'total_principal_krw': '총 상환 원금',
    'total_payment_krw': '총 상환액',
    'total_cost_krw': '총 비용',
    'annual_rate_pct': '연 금리',
    'max_monthly_contribution_krw': '최대 월 납입액',
    'monthly_allocation_krw': '월 배정액',
    'unallocated_monthly_budget_krw': '미배정 월 예산',
    'base_monthly_surplus_krw': '기준 월 잉여액',
    'monthly_shortfall_krw': '월 부족액',
    'debt_burden_pct': '부채 부담률',
    'required_funding_krw': '필요 자금',
    'remaining_available_assets_krw': '잔여 가용자산',
    'unused_support_krw': '미사용 지원액',
    'opening_net_worth_krw': '시작 순자산',
    'nominal_benefit_krw': '자료상 명목 지원액',
    'cash_support_krw': '현금 지원액',
    'expense_offset_limit_krw': '지출 절감 한도',
    'restricted_or_noncash_krw': '용도 제한 또는 비현금 지원액',
    'max_limit_krw': '최대 한도',
    'amount_krw': '자료상 금액',
    'deposit_principal_krw': '예금 원금',
    'available_assets_krw': '가용자산',
    'monthly_available_krw': '월 가용자금',
    'cash_deficit_krw': '자금 부족액',
    'monthly_debt_payment_krw': '월 부채 상환액',
    'eligible_expense_monthly_krw': '월 지원 대상 지출',
    'expense_offset_krw': '지출 절감액',
    'remaining_debt_krw': '잔여부채',
    'interest_krw': '이자',
    'payment_krw': '상환액',
    'after_term_months': '변경 후 기간',
    'total_expense_offset_krw': '예상 지출 절감',
})

VALUE_LABEL = {'actual': '실제', 'estimated': '추정', 'planned': '계획', 'assumed': '가정'}
BASIS_LABEL = {'gross': '세전', 'net': '세후'}
RATE_BASIS_LABEL = {
    ('min_rate', 'advertised_range'): '자료상 최저금리',
    ('max_rate', 'advertised_range'): '자료상 최고금리',
    ('average_rate', 'average_new_loans'): '자료상 신규 대출 평균금리',
}
RATE_NAMES = frozenset(('base_rate', 'max_rate', 'min_rate', 'average_rate'))


def label_for(name):
    return METRIC_LABELS.get(name, '검증된 자료상 지표')


EXISTING_CONTRACT_LABEL = {
    ('existing_paid_principal', 'principal_krw'): '기존 계약 현재까지 납입 원금',
    ('existing_paid_principal', 'term_months'): '기존 계약 납입 경과기간',
    ('existing_total_principal', 'principal_krw'): '기존 계약 만기 시 총 납입 원금',
    ('existing_total_principal', 'term_months'): '기존 계약 전체 약정기간',
}


def metric_label(item):
    payload = item['payload']
    name = payload['name']
    label = label_for(name)
    if name == 'principal_krw' and item.get('internal', {}).get('tool') == 'calculate_deposit_allocation':
        label = '예금 가능 원금'
    # Deposit minus own funds is a shortfall in money, not a savings goal.
    if name == 'funding_gap_krw' and item.get('internal', {}).get('tool') == 'calculate_housing_funding_gap':
        label = '보증금 대비 부족 자금'
    # A kept contract's two principals share one tool; the server alias names which.
    label = EXISTING_CONTRACT_LABEL.get((payload.get('calculation_alias'), name), label)
    if payload.get('candidate_id'):
        label = RATE_BASIS_LABEL.get((name, payload.get('rate_basis')), label)
        if not label.startswith('자료상'):
            label = '자료상 ' + label
    return label


def explicit_feasibility_reason(data, tool, number):
    """Use only validated original calculation data, never a guessed cause."""
    if data.get('feasible') is not False:
        return None
    if tool == 'project_future_assets':
        deficit = data.get('first_cash_deficit')
        if isinstance(deficit, dict):
            amount = number(deficit.get('cash_deficit_krw'))
            if amount is not None and amount > 0:
                return '중간 자금 부족이 계산됨'
    checks = {
        'calculate_scoped_reallocation': (
            ('monthly_budget_shortfall_krw', '월 예산 부족이 계산됨'),),
        'calculate_scoped_goal_funding': (
            ('upfront_fee_shortfall_krw', '선납 수수료 부족이 계산됨'),
            ('monthly_payment_shortfall_krw', '월 상환 예산 부족이 계산됨')),
    }
    reasons = []
    for field, reason in checks.get(tool, ()):
        amount = number(data.get(field))
        if amount is not None and amount > 0:
            reasons.append(reason)
    return '·'.join(reasons) or None


def render_metric(item, format_number, *, include_label=True):
    """Keep source meaning without treating a stored option as a prediction."""
    p = item['payload']
    internal = item.get('internal', {})
    name = p['name']
    from .goal_targets import goal_qualified_label
    label = goal_qualified_label(item, metric_label(item))
    qualifiers = []
    kind = p.get('value_kind')
    value_kind = VALUE_LABEL.get(kind)
    basis = BASIS_LABEL.get(p.get('amount_basis'))
    # Candidate normalization uses estimated for all candidate metrics. The
    # selected native product option is a source observation, not a computed
    # prediction. '자료상' does not promote it to an official/current or actual
    # applied rate. Keep the original payload unchanged.
    product_record = (p.get('candidate_id') and internal.get('source_agent') == 'product'
                      and isinstance(p.get('source_path'), str)
                      and ((p['source_path'].startswith('key_attributes.rate_options.')
                            and isinstance(internal.get('option'), dict)
                            and name in (*RATE_NAMES, 'term_months'))
                           or p['source_path'] in ('key_attributes.min_subscription_amount_krw',
                                                  'key_attributes.monthly_limit_krw',
                                                  'key_attributes.max_limit_krw')))
    if value_kind and value_kind not in label and not (kind == 'estimated' and (
            product_record or '예상' in label or '추정' in label)):
        qualifiers.append(value_kind)
    if basis and basis not in label:
        qualifiers.append(basis + ' 기준')
    if p.get('candidate_id') and internal.get('source_agent') == 'policy':
        # Retain the original estimated label; explain its source.
        if isinstance(p.get('source_path'), str) and p['source_path'].startswith('key_attributes.'):
            qualifiers.append('자료상 지원 조건')
        qualifiers.append('실제 지급 미확정')
    # A single product-rate caveat is emitted by the builder, not one per rate.
    if p.get('feasible') is False:
        qualifiers.append('현재 입력 조건에서 실행 불가')
        reason = internal.get('feasibility_reason')
        if reason:
            qualifiers.append(reason)
    suffix = ' (' + '·'.join(qualifiers) + ')' if qualifiers else ''
    return (label + ' ' if include_label else '') + format_number(p['value'], p['unit']) + suffix


# Only unambiguous, directly attached labels are normalized. Never rewrite
# arbitrary natural-language comparisons or claim that this is a semantic Judge.
_LABEL_ALIASES = {
    '예상 순자산': {'projected_net_worth_krw'},
    '현재 순자산': {'net_worth_krw'},
    '시작 순자산': {'opening_net_worth_krw'},
    '순자산': {'net_worth_krw', 'projected_net_worth_krw', 'opening_net_worth_krw'},
    '예상 총자산': {'projected_total_assets_krw'},
    '현재 총자산': {'total_assets_krw'},
    '총자산': {'total_assets_krw', 'projected_total_assets_krw'},
    '세전 만기액': {'gross_maturity_krw'},
    '세후 만기액': {'net_maturity_krw'},
    '세전 만기 금액': {'gross_maturity_krw'},
    '세후 만기 금액': {'net_maturity_krw'},
    '세전 이자': {'gross_interest_krw'},
    '세후 이자': {'net_interest_krw'},
    '기본금리': {'base_rate'},
    '최고금리': {'max_rate'},
    '최저금리': {'min_rate'},
    '평균금리': {'average_rate'},
}
# Reuse the native registry rather than maintaining a second label list.
# Generic labels such as '기간' are only a rendering hint, not a new semantic
# rejection rule. Preserve the original explicit conflict boundary.
_STRICT_LABELS = set(_LABEL_ALIASES)
_LABEL_ALIASES.update({'보유 현금': {'deposit_total_krw'}, '비상금': {'emergency_reserve_krw'},
                       '예금 가능 원금': {'principal_krw'}, '예금 가능한 원금': {'principal_krw'}})
_LABEL_ALIASES.setdefault('기간', set()).update(('term_months', 'months', 'horizon_months'))
_LABEL_ALIASES.setdefault('가입 기간', set()).add('term_months')
for _name, _label in METRIC_LABELS.items():
    _LABEL_ALIASES.setdefault(_label, set()).add(_name)
# Equivalent native role surfaces; never use equal values to choose a role.
_LABEL_ALIASES.setdefault('보증금에 묶이는 자기자금', set()).add('locked_own_deposit_krw')
for _name in (*RATE_NAMES, 'term_months', 'min_subscription_amount_krw', 'monthly_limit_krw', 'max_limit_krw'):
    _label = '자료상 ' + label_for(_name)
    _LABEL_ALIASES.setdefault(_label, set()).add(_name)
    if _name in RATE_NAMES:
        _STRICT_LABELS.add(_label)
for (_name, _basis), _label in RATE_BASIS_LABEL.items():
    _LABEL_ALIASES.setdefault(_label, set()).add(_name)
    _STRICT_LABELS.add(_label)

# Whitespace variants of the native rate labels have the same exact identity.
# Keep the original strictness: a base rate cannot become a maximum rate.
for _label, _names in list(_LABEL_ALIASES.items()):
    if _label.endswith('금리') and len(_label) > 2 and _label[-3] != ' ':
        _spaced = _label[:-2] + ' 금리'
        _LABEL_ALIASES.setdefault(_spaced, set()).update(_names)
        if _label in _STRICT_LABELS:
            _STRICT_LABELS.add(_spaced)

_LABEL_PATTERN = re.compile(
    r'(?<!\w)(?P<label>'
    + '|'.join(re.escape(label) for label in sorted(_LABEL_ALIASES, key=lambda x: (-len(x), x)))
    + r')\s*(?:(?P<joiner>은|는|이|가|[:：=])\s*)?(?P<distribution>(?:각각|각|모두)\s+)?'
    r'(?P<cadence>(?:월|연)\s+)?'
    r'(?P<token>\[\[(?P<key>M[0-9]{4})(?::v)?\]\])'
)


_POLICY_LABEL_PATTERN = re.compile(
    r'(?<!\w)(?:공시|확정|실제\s*지급)\s*(?:월\s*)?(?:지원금|지원액|지급액)'
    r'\s*(?:(?:은|는|이|가)\s*|[:：=]\s*)?\[\[(?P<key>M[0-9]{4})\]\]'
)

def attached_metric_labels(value, items):
    for match in _LABEL_PATTERN.finditer(value):
        item = items.get(match['key'], {})
        p = item.get('payload', {})
        if p.get('name') not in _LABEL_ALIASES[match['label']]:
            continue
        cadence = (match['cadence'] or '').strip()
        if cadence and p.get('unit') != {'월': 'KRW/month', '연': '%/year'}[cadence]:
            continue
        yield match


def normalize_metric_labels(value, items, *, field, keep_matching=False):
    def replace(match):
        item = items.get(match.group('key'))
        if not item or item['kind'] != 'M':
            return match.group(0)
        name = item['payload']['name']
        label = match.group('label')
        if name not in _LABEL_ALIASES[label] and label not in _STRICT_LABELS:
            return match.group(0)
        if name not in _LABEL_ALIASES[label]:
            raise AdviceContractError('METRIC_LABEL_CONFLICT', details={
                'field': field, 'reason': 'explicit_metric_label_mismatch',
                'reference': match.group('key'),
            })
        # The token supplies the canonical label; remove only the redundant
        # directly attached label/particle, not surrounding meaning.
        return match.group(0) if keep_matching else (match.group('distribution') or '') + match.group('token')
    # Policy estimates are not payment confirmations. The current resolver
    # does not expose an independent verified public-disclosure status for M.
    # Reject only a directly attached affirmative label, not arbitrary prose.
    for match in _POLICY_LABEL_PATTERN.finditer(value):
        item = items.get(match.group('key'))
        if item and item['kind'] == 'M' and item.get('internal', {}).get('source_agent') == 'policy':
            raise AdviceContractError('METRIC_LABEL_CONFLICT', details={
                'field': field, 'reason': 'unsupported_policy_source_or_payout_label',
                'reference': match.group('key'),
            })
    return _LABEL_PATTERN.sub(replace, value)


# Ordered generic result metrics, never individual evaluation case IDs.
_PRIMARY = (
    'net_maturity_krw', 'gross_maturity_krw', 'net_interest_krw', 'gross_interest_krw',
    'projected_net_worth_krw', 'projected_total_assets_krw', 'net_worth_krw',
    'projected_goal_amount_krw', 'funding_gap_krw', 'required_monthly_contribution_krw',
    'achievement_pct', 'refund_krw', 'net_gain_or_loss_krw', 'break_even_rate_pct',
    'total_payment_krw', 'total_interest_krw', 'net_saving_krw', 'affordable_principal_krw',
    'monthly_surplus_krw', 'new_savings_capacity_krw', 'housing_total_cost_krw',
    'comparison_assets_krw', 'net_position_krw', 'remaining_debt_krw',
    'required_months', 'funding_gap_at_horizon_krw',
)
_PRIMARY_RANK = {name: i for i, name in enumerate(_PRIMARY)}
_QUESTION_ALIASES = {
    'net_maturity_krw': ('세후만기', '실수령', '세후수령', '만기액', '만기금액'),
    'gross_maturity_krw': ('세전만기', '만기액', '만기금액'),
    'net_interest_krw': ('세후이자', '실수령이자', '이자'),
    'gross_interest_krw': ('세전이자', '이자'),
    'projected_net_worth_krw': ('순자산',),
    'projected_total_assets_krw': ('총자산',),
    'net_worth_krw': ('순자산',),
    'total_assets_krw': ('총자산',),
    'break_even_rate_pct': ('손익분기', '최소금리'),
    'required_monthly_contribution_krw': ('월얼마', '월납입', '매달얼마'),
    'funding_gap_krw': ('부족액', '얼마부족'),
    'achievement_pct': ('달성률',),
    'refund_krw': ('해지환급', '해지하면얼마'),
    'total_payment_krw': ('총상환',),
    'total_interest_krw': ('총이자',),
    'projected_total_debt_krw': ('잔여부채', '남은부채', '남은대출잔액'),
    'total_loan_interest_krw': ('대출이자', '대출총이자', '누적대출이자'),
    'monthly_surplus_krw': ('월잉여', '매달남'),
    'monthly_housing_cost_krw': ('월주거비',),
    'housing_total_cost_krw': ('주거비총액', '총주거비'),
}


def metric_relevance(name, question):
    compact = re.sub(r'\s+', '', question or '')
    labels = (*_QUESTION_ALIASES.get(name, ()), re.sub(r'\s+', '', label_for(name)))
    return max((len(term) for term in labels if term and term in compact), default=0)


def primary_metric_keys(items, keys, question, *, limit=2, explicit_only=False):
    """Prioritize named results within the supplied scope; never select a new candidate."""
    choices = []
    for index, key in enumerate(dict.fromkeys(keys)):
        item = items.get(key)
        if not item or item['kind'] != 'M' or item['payload'].get('candidate_id'):
            continue
        name = item['payload']['name']
        if name not in METRIC_LABELS:
            continue
        relevance = metric_relevance(name, question)
        if explicit_only and not relevance:
            continue
        choices.append((-relevance, _PRIMARY_RANK.get(name, len(_PRIMARY)), index, key))
    return [row[-1] for row in sorted(choices)[:limit]]
