"""Last-resort deterministic draft, using only accepted references. No model or new facts."""
from __future__ import annotations
import re

from agent.contracts.search_spec import compare
from .response_builder import _resolve_token
from ..scenario_synthesis.metrics import SCOPED_METRIC_LABELS
from .source_text import safe_source_text
from agent.node_agents.search.catalog_conditions import catalog_records, public_condition_summary

METRIC_LABELS={
    'principal_krw':'원금','monthly_contribution_krw':'월 납입액','gross_interest_krw':'세전 이자',
    'net_interest_krw':'세후 이자','gross_maturity_krw':'세전 만기액','net_maturity_krw':'세후 만기액',
    'projected_net_worth_krw':'예상 순자산','projected_total_assets_krw':'예상 총자산',
    'projected_total_debt_krw':'예상 부채','net_worth_krw':'순자산','ending_cash_krw':'예상 가용 현금',
    'total_assets_krw':'총자산','total_debt_krw':'총부채','monthly_surplus_krw':'월 잉여액',
    'monthly_deficit_krw':'월 부족액','new_savings_capacity_krw':'신규 저축 가능액',
    'projected_goal_amount_krw':'예상 목표 금액','funding_gap_krw':'목표 부족액',
    'required_monthly_contribution_krw':'필요 월 납입액','achievement_pct':'예상 달성률',
    'total_product_interest_krw':'예상 상품 이자','total_loan_interest_krw':'예상 대출 이자',
    'total_cash_support_krw':'예상 현금 지원','base_rate':'기본금리','max_rate':'최고금리',
    'min_rate':'최저금리','average_rate':'평균금리','term_months':'상품 기간',
    'horizon_months':'평가 기간','months':'기간','support_amount_krw':'자료상 지원액',
    'monthly_limit_krw':'월 한도','min_subscription_amount_krw':'최소 가입 금액',
}


METRIC_LABELS.update(SCOPED_METRIC_LABELS)

RATE_TERM = re.compile(r'(?<![\d.])([1-9][0-9]{0,2})\s*개월(?:\s*(이상|이하|초과|미만))?')
RATE_TERM_RANGE = re.compile(r'(?<![\d.])([1-9][0-9]{0,2})\s*(?:개월\s*)?[~∼～–-]\s*([1-9][0-9]{0,2})\s*개월')
FUNDS_USE_HORIZON = re.compile(
    r'(?<![\d.])[1-9][0-9]{0,2}\s*개월\s*(?:뒤|후)(?:에|부터)?\s*(?=쓸|쓰|사용|필요|인출|찾을)',
)
TERM_OPERATORS = {'이상': 'gte', '이하': 'lte', '초과': 'gt', '미만': 'lt'}
RATE_OPTION_LABELS = {
    'rate_type': ('단리', '복리', '고정금리', '변동금리'),
    'saving_type': ('정액적립식', '자유적립식'),
    'repayment_type': ('분할상환방식', '만기일시상환방식'),
}


RATE_ALTERNATIVE = re.compile(
    r'(?:이랑|그리고|또는|(?<!제외)하고|및|와|과|랑|[,/])\s*'
    r'(?=[1-9][0-9]{0,2}\s*개월|단리|복리|고정\s*금리|변동\s*금리|정액\s*적립|자유\s*적립|'
    r'분할\s*상환|만기\s*일시\s*상환)',
)


def _rate_labels(phrase):
    compact = re.sub(r'\s+', '', phrase)
    filters = {}
    for field, choices in RATE_OPTION_LABELS.items():
        include, exclude = set(), set()
        for label in choices:
            keyword = re.escape(label.removesuffix('방식').removesuffix('식'))
            mentions = re.findall(
                keyword + r'(?:방식|식)?(?:으?로|은|는|을|를)?(제외|빼고|말고|아닌)?', compact,
            )
            if '' in mentions:
                include.add(label)
            if any(mentions):
                exclude.add(label)
        filters[field] = (include, exclude)
    return filters


def _rate_constraints(phrase):
    durations = RATE_TERM.findall(phrase)
    exact = {int(months) for months, operator in durations if not operator}
    bounds = [(TERM_OPERATORS[operator], int(months)) for months, operator in durations if operator]
    return exact, bounds, _rate_labels(phrase)


def _rate_option_filter(question):
    question = FUNDS_USE_HORIZON.sub(' ', question)
    question = RATE_TERM_RANGE.sub(r'\1개월 이상 \2개월 이하', question)
    shared_exact, shared_bounds, shared_labels = _rate_constraints(question)
    alternatives = []
    for phrase in RATE_ALTERNATIVE.split(question):
        exact, bounds, labels = _rate_constraints(phrase)
        if exact or bounds or any(include or exclude for include, exclude in labels.values()):
            alternatives.append((exact, bounds, labels))
    separate_periods = sum(bool(exact or len(bounds) > 1) for exact, bounds, _ in alternatives) > 1
    separate_types = False
    for field in RATE_OPTION_LABELS:
        choices = [labels[field][0] for _, _, labels in alternatives if labels[field][0]]
        if len(choices) > 1 and len(set.union(*choices)) > 1:
            separate_types = True
            break

    clauses = []
    for exact, bounds, labels in (
        alternatives if separate_periods or separate_types else [(shared_exact, shared_bounds, shared_labels)]
    ):
        # Unqualified clauses can inherit a period and unambiguous conditions from the whole request.
        if not exact and not bounds:
            exact, bounds = shared_exact, shared_bounds
        for field, (include, exclude) in shared_labels.items():
            if not any(labels[field]) and len(include) <= 1:
                labels[field] = (include, exclude)
        clauses.append((exact, bounds, labels))

    def matches(option):
        term = option.get('term_months')
        return any(
            (not exact or term in exact)
            and all(compare(term, op, limit) for op, limit in bounds)
            and all(
                (not include or option.get(field) in include) and option.get(field) not in exclude
                for field, (include, exclude) in labels.items()
            )
            for exact, bounds, labels in clauses
        )

    return matches


LOOKUP_LABELS = {
    'product_name':'상품명', 'institution_name':'금융기관', 'policy_name':'정책명',
    'eligible_member':'가입 대상', 'join_method':'가입 방법', 'additional_note':'가입 안내',
    'special_condition':'우대 조건', 'rate_options':'기간별 공시 금리', 'policy_description':'정책 소개',
    'benefits':'지원 내용', 'application_period':'신청 기간', 'application_method':'신청 방법',
    'eligibility_conditions':'신청 자격', 'income_condition_note':'소득 조건',
    'min_age':'최소 연령', 'max_age':'최대 연령', 'application_start_date':'접수 시작일',
    'application_end_date':'접수 종료일', 'min_subscription_amount_krw':'최소 가입 금액',
}


def fallback_draft(resolved, *, lookup=False):
    """Model-independent draft still goes through build_advice and Output Guard.

    Group by candidate or source task. Don't combine amounts or assign new ranks.
    Bound all sections/refs, retain display-only refs, state omitted details explicitly.
    """
    if resolved.general or not resolved.accepted or not (resolved.items or resolved.outcomes):
        return None
    sections=[]; used=set(); limited=False
    items=resolved.items
    matches_rate_option = _rate_option_filter(resolved.question)
    def append(title, lines, keys):
        nonlocal limited
        if len(sections)>=12:
            limited=True; return
        sections.append({'title':title,'body':'\n'.join(lines),'refs':keys});used.update(keys)
    for key,item in items.items():
        if item['kind']!='C':continue
        related=[k for k,v in items.items() if v['internal'].get('candidate_key')==key and v['kind'] in ('T','M')]
        # Prefer exact policy details and known financial metrics. Full descriptions, never truncated.
        chosen=related[:8]; limited=limited or len(related)>len(chosen)
        lines=[public_condition_summary(item.get('internal',{}).get('candidate',{}))]
        lines.extend('- [['+k+']]' if items[k]['kind']=='T' else '- '+METRIC_LABELS.get(items[k]['payload']['name'],'자료상 지표')+': [['+k+']]' for k in chosen)
        append('[['+key+']]',lines,[key,*chosen])
    # Other accepted metrics/facts and their display-only references, separated by task/scenario.
    for tid in resolved.accepted:
        group=[(k,v) for k,v in items.items() if v['payload'].get('source_task_id')==tid and k not in used and not v['internal'].get('candidate_key') and v['kind'] not in ('C','T','D')]
        if not group:continue
        lines=[]; keys=[]
        lookup_groups = {}
        for key,item in group:
            kind=item['kind']; p=item['payload']
            option = item['internal'].get('rate_option')
            if option is not None and not matches_rate_option(option):
                continue
            if kind in ('M','F'):
                if len(lines)>=12: limited=True;continue
                if kind=='F':
                    value=item['internal'].get('value')
                    scalar = type(value) in (int, float, bool) or (safe_source_text(value) and len(value) <= 1200)
                    if not scalar and 'rate_option' not in item['internal']:
                        limited=True;continue
                # Skip malformed/complex values rather than discarding the whole fallback.
                try:_resolve_token(item)
                except Exception: limited=True;continue
                label=METRIC_LABELS.get(p.get('name') or p.get('field'),'확인된 계산 지표' if kind=='M' else '확인된 조사 정보')
                if lookup:
                    label = LOOKUP_LABELS.get(p.get('field'), label)
                    lookup_groups.setdefault(label, []).append(key)
                lines.append('- '+label+': [['+key+']]');keys.append(key)
            elif kind in ('S','G','A','R'):
                keys.append(key)
        if len(keys)>80: limited=True;keys=keys[:80]
        if not keys: continue
        if lookup:
            for label, refs in lookup_groups.items():
                if label == LOOKUP_LABELS['rate_options']:
                    refs.sort(key=lambda key: items[key]['internal']['rate_option'].get('term_months', float('inf')))
                body = [f'[[{k}]]' for k in refs]
                if label == '상품명' and len(refs) == 1:
                    label, body = '상품 소개', [f'문의하신 상품은 {body[0]}입니다.']
                elif label == '정책명' and len(refs) == 1:
                    label, body = '정책 소개', [f'문의하신 정책은 {body[0]}입니다.']
                append(label, body, refs)
            continue
        sid=resolved.accepted[tid]['scenario_id']
        ordinals=('첫 번째','두 번째','세 번째')
        index=next((i for i,s in enumerate(resolved.scenarios) if s['id']==sid),None)
        title=(ordinals[index]+' 시나리오 확인 결과') if index is not None and index<len(ordinals) else '확인된 계산 및 조사 결과'
        append(title,lines or ['검수된 상세 지표와 시각화 자료를 표시합니다.'],keys)
    if not sections:
        if resolved.items: return None  # no safe representable value; do not fake an answer
        sections=[{'title':'검색 범위 안내','body':'현재 검색에서 표시할 검수 후보가 확인되지 않았습니다. 조건이나 검색 범위를 확인해 주세요. 전체 상품·정책이 없다는 뜻은 아닙니다.','refs':[]}]
    warnings=[]
    if not lookup:
        warnings.append('자동 문장 작성에 실패하여 검수된 원본 정보만 표시합니다. 개인별 자격이나 전략의 우열은 확정하지 않았습니다.')
    if limited: warnings.append('표시 범위 제한으로 일부 상세 정보는 생략했습니다.')
    if any(v['kind']=='C' and v['context']['agent']=='policy' and catalog_records(v.get('internal',{}).get('candidate',{})) is None for v in items.values()):
        warnings.append('정책의 미확인 항목은 공식 안내를 참고해 주세요.')
    if lookup:
        message = '공개 자료에서 확인한 내용입니다.' if used else '조회한 자료에서 요청하신 정보를 찾지 못했습니다.'
        return {'summary':message,'sections':sections,'warnings':warnings}
    return {'summary':'검수된 후보와 계산 결과를 정리했습니다.',
            'sections':sections,'warnings':warnings}
