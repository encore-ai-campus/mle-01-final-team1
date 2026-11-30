"""검색 작업에 필요한 State View를 코드로 투영하고 허용된 값만 전달한다."""
from __future__ import annotations
from copy import deepcopy

POLICY_FIELDS = {"basic_profile": {"birth_date", "age", "region_sido", "region_sigungu", "employment_status", "household_size", "owns_home", "marital_status", "goals"},
                 "financial_profile": {"annual_gross_income_krw", "policy_benefits"}}
PRODUCT_FIELDS = {"basic_profile": {"birth_date", "age", "employment_status", "owns_home", "risk_tolerance", "region_sido", "region_sigungu", "goals"},
                  "financial_profile": {"available_assets_krw", "monthly_net_income_krw", "monthly_living_expenses_krw", "annual_gross_income_krw", "total_debt_krw", "monthly_debt_payment_krw", "holdings", "liabilities"}}
RECORD_FIELDS = {"goals": {"goal_id", "goal_type", "target_amount_krw", "target_amount_type", "target_date", "target_date_precision", "priority", "status"},
                 "holdings": {"holding_id", "product_type", "product_ref", "balance_krw", "monthly_contribution_krw", "annual_rate_pct", "opened_at", "maturity_date", "status"},
                 "liabilities": {"liability_id", "liability_type", "balance_krw", "annual_rate_pct", "monthly_payment_krw", "repayment_method", "maturity_date", "status"}}
RECORD_FIELDS['holdings'].update({'product_name','institution_name','rate_option_ref','rate_type','principal_krw','contract_snapshot_ref','early_termination_terms'})
RECORD_FIELDS['liabilities'].update({'product_ref','product_name','institution_name','rate_option_ref','original_principal_krw','opened_at','rate_type','contract_snapshot_ref','early_repayment_terms'})
RECORD_FIELDS['policy_benefits']={'enrollment_id','policy_ref','benefit_ref','policy_name','status','benefit_type','amount_krw','payment_frequency','start_date','end_date','contract_snapshot_ref'}
# 시나리오의 작업 관련 가정만 유지; 실제 프로필을 변경하지 않는다.
SCENARIO_KEYS = ("holding_actions", "horizon_months", "allocation_pct", "notes", "holding_baseline", "liability_actions", "baseline_ref")


def project_profile(domain, view):
    allowed = POLICY_FIELDS if domain == "policy" else PRODUCT_FIELDS
    result = {}
    for section, fields in allowed.items():
        source = view.get(section, {})
        if not isinstance(source, dict):
            raise ValueError("invalid profile section")
        result[section] = {}
        for key in sorted(fields & source.keys()):
            value = source[key]
            if key in RECORD_FIELDS and value is not None:
                if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
                    raise ValueError("invalid profile records")
                value = [{k: v for k, v in row.items() if k in RECORD_FIELDS[key]} for row in value]
            result[section][key] = deepcopy(value)
    if domain in {"product", "policy"}:
        result.update({k: deepcopy(view[k]) for k in SCENARIO_KEYS if k in view})
    return result
