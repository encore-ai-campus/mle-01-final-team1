"""Follow-up questions for display-only terminal Fund results.

Do not change AgentOutput status or allow a projected subset to be a dependency.
Only explicit scalar user inputs are offered; catalog conditions and tool failures
are never converted into questions for the user.
"""
from __future__ import annotations

# Explicitly allow a small set of user-supplied financial scalars. This is NOT a
# field alias table and cannot turn a public disclosure into a private contract.
FUND_USER_FIELDS=frozenset({'annual_rate_pct','principal_krw','balance_krw','original_principal_krw',
    'monthly_payment_krw','remaining_months','elapsed_months','horizon_months',
    'target_amount_krw','monthly_budget_krw','initial_goal_assets_krw','monthly_contribution_krw',
    'deposit_principal_krw','term_months','contribution_timing'})
LABELS={'financial_profile.monthly_net_income_krw':'월 실수령액',
    'financial_profile.monthly_living_expenses_krw':'월 생활비',
    'annual_rate_pct':'현재 계약의 약정금리(연 %)', 'principal_krw':'원금',
    'balance_krw':'현재 잔액','original_principal_krw':'최초 계약 원금','monthly_payment_krw':'월 상환액',
    'remaining_months':'남은 계약 기간','elapsed_months':'이미 경과한 기간','horizon_months':'비교할 평가 기간',
    'target_amount_krw':'목표 금액','monthly_budget_krw':'월 저축 예산','initial_goal_assets_krw':'현재 목표 자금',
    'contribution_timing':'납입 시점(beginning: 월초, end: 월말)'}
CATALOG_ONLY=frozenset({'annual_rate_pct','term_months'})


def missing_user_fields(task,output):
    data=output.get('data') or {}; marker=data.get('partial_calculation') or {}
    if output.get('status')=='needs_input':fields=output.get('needed_fields') or []
    elif (task.get('agent')=='fund' and output.get('status')=='completed' and marker.get('scope')=='terminal_display_only'
          and marker.get('original_status')=='needs_input'):
        fields=marker.get('needed_fields') or []
    else:return []
    issues=data.get('missing_requirements') or []
    if not isinstance(fields,list) or not isinstance(issues,list):return []
    result=[]
    for f in fields:
        if not isinstance(f,str):continue
        # Savings projections may state a month-end assumption; this is not a
        # user eligibility fact required to search or compare products.
        if task.get('agent')=='fund' and f=='contribution_timing':continue
        matching=[i for i in issues if isinstance(i,dict) and i.get('field')==f]
        if any(i.get('source') not in ('input','profile',None) for i in matching):continue
        if task.get('candidate_source_task_id') and f in CATALOG_ONLY:
            # A candidate's term/rate must come from its actual chosen option.
            continue
        if marker and not matching:continue
        if f not in result:result.append(f)
    return result


def has_reviewed_display(state):
    """No promotion of unreviewed work; use the same final-advice resolver."""
    try:
        from agent.node_agents.final_advice_agent.tools.result_resolver import resolve_state
        resolved=resolve_state(state)
        return bool(resolved.accepted and (resolved.items or resolved.outcomes))
    except (ValueError,TypeError,KeyError,AttributeError,ArithmeticError):return False
