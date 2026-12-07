"""Financial node command recipes: control."""
from ..commands import Builder, value
from ...planning.allocation import allocate_goals
from ...context.intake import months, DURATION

def recipe_general(b, tid, question, facts, v, term, h, amount, name, monthly, context, ctext):
    b.extra['control_action']={'general':'compose_general','context_correction':'load_verified_prior_advice_then_explain','profile_update':'prepare_profile_change_then_approval','custom':'adaptive_planning_required'}[tid]
    if tid=='context_correction':b.checks+=['이전 상담의 실제 근거와 실행 결과 복원','정책 지원금과 상품 만기금 분리','새 상품 검색으로 오해 정정을 대체하지 않음']


def recipe_public_rate(b, tid, question, facts, v, term, h, amount, name, monthly, context, ctext):
    import re
    kind='deposit' if '예금' in question else 'savings';m=re.search(r'([1-3])\s*개',question);n=int(m[1]) if m else (1 if '한 개' in question else 2 if '두 개' in question else 3)
    from ...context.intake import months,DURATION
    m=re.search(DURATION,question);t=months(m[0]) if m else None
    b.product('rate_search',kind,t,n,sort='base_rate' if '기본금리' in question else 'max_rate')


