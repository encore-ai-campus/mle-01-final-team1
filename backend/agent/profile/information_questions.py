from copy import deepcopy

from agent.profile.contracts import (
    InformationRequest,
    InformationResult,
    PendingInformationQuestion,
)
from agent.profile.contract_validation import (
    validate_information_request,
)
from agent.profile.result_validation import (
    information_key,
    validate_information_result,
    validate_pending_question,
)
from agent.profile.information_fields import (
    resolve_information_field,
)
from agent.supervisor.node_planning.registry import REGISTRY


PROFILE_QUESTIONS = {
    "basic_profile.age":
        "현재 만 나이가 어떻게 되시나요?",

    "basic_profile.birth_date":
        "생년월일이 어떻게 되시나요?",

    "basic_profile.region_sido":
        "현재 거주하시는 시·도는 어디인가요?",

    "basic_profile.region_sigungu":
        "현재 거주하시는 시·군·구는 어디인가요?",

    "basic_profile.employment_status":
        "현재 취업 상태가 어떻게 되시나요?",

    "basic_profile.has_regular_income":
        "현재 정기적인 소득이 있으신가요?",

    "basic_profile.household_size":
        "본인을 포함한 가구원 수는 몇 명인가요?",

    "basic_profile.owns_home":
        "현재 본인 명의의 주택을 보유하고 계신가요?",

    "basic_profile.marital_status":
        "현재 혼인 상태가 어떻게 되시나요?",

    "basic_profile.risk_tolerance":
        "어느 정도의 금융 위험을 감수할 수 있으신가요?",

    "basic_profile.goals":
        "현재 금융 목표와 목표 금액, 기한을 알려주시겠어요?",

    "financial_profile.monthly_net_income_krw":
        "세후 월 실수령액은 얼마인가요?",

    "financial_profile.annual_gross_income_krw":
        "세전 연봉은 얼마인가요?",

    "financial_profile.monthly_living_expenses_krw":
        "매월 생활비로 얼마를 지출하시나요?",

    "financial_profile.reported_monthly_savings_capacity_krw":
        "매월 얼마씩 저축할 수 있으신가요?",

    "financial_profile.total_assets_krw":
        "현재 보유하고 계신 총자산은 얼마인가요?",

    "financial_profile.available_assets_krw":
        "현재 사용 가능한 자산은 얼마인가요?",

    "financial_profile.total_debt_krw":
        "현재 남아 있는 총부채는 얼마인가요?",

    "financial_profile.monthly_debt_payment_krw":
        "매월 부채 상환에 얼마를 지출하시나요?",

    "financial_profile.holdings":
        "현재 보유 중인 금융상품 정보를 알려주시겠어요?",

    "financial_profile.liabilities":
        "현재 이용 중인 대출 정보를 알려주시겠어요?",

    "financial_profile.policy_benefits":
        "현재 이용 중인 지원 정책이 있으신가요?",
}


CONSULTATION_QUESTIONS = {
    "loan_balance_krw":
        "현재 남아 있는 대출 잔액은 얼마인가요?",

    "own_funds_krw":
        "이번 계획에 투입할 수 있는 자기자금은 얼마인가요?",

    "term_months":
        "희망하시는 기간은 몇 개월인가요?",

    "horizon_months":
        "이번 상담에서 고려할 기간은 몇 개월인가요?",

    "monthly_budget_krw":
        "이번 목표에 매월 사용할 수 있는 예산은 얼마인가요?",

    "monthly_contribution_krw":
        "매월 얼마씩 납입할 계획이신가요?",

    "target_amount_krw":
        "이번 목표에 필요한 금액은 얼마인가요?",

    "initial_savings_krw":
        "이번 목표에 사용할 수 있는 초기 자금은 얼마인가요?",

    "contract_name":
        "상담하려는 기존 금융상품의 이름은 무엇인가요?",

    "deposit_total_krw":
        "운용하려는 전체 자금은 얼마인가요?",

    "emergency_reserve_krw":
        "별도로 남겨둘 비상금은 얼마인가요?",

    "calculation_kind":
        "예금과 적금 중 어떤 상품을 계산할까요?",

    "calculation_amount_krw":
        "계산할 월 납입액 또는 일시 예치금은 얼마인가요?",

    "goals":
        "목표별 이름과 목표 금액, 기한을 알려주시겠어요?",
}


def get_question_text(field: str) -> str:
    resolved = resolve_information_field(field)
    canonical = resolved["field"]
    category = resolved["category"]

    if category in {"profile", "derived"}:
        if canonical not in PROFILE_QUESTIONS:
            raise ValueError("Profile question template missing")

        return PROFILE_QUESTIONS[canonical]

    if canonical in CONSULTATION_QUESTIONS:
        return CONSULTATION_QUESTIONS[canonical]

    definitions = {
        (req.label, req.kind)
        for template in REGISTRY.values()
        for req in template.requirements
        if req.field == canonical
    }

    if not definitions:
        raise ValueError("Consultation question template missing")

    kinds = {kind for _, kind in definitions}

    if len(kinds) != 1:
        raise ValueError("Conflicting consultation field types")

    labels = {label for label, _ in definitions}

    if len(labels) != 1:
        raise ValueError("Ambiguous consultation question label")

    label = next(iter(labels))
    kind = next(iter(kinds))

    if kind == "money":
        return f"{label}은 얼마인가요?"

    if kind == "months":
        return f"{label}은 몇 개월인가요?"

    if kind == "rate":
        return f"{label}을 알려주시겠어요?"

    return f"{label} 정보를 알려주시겠어요?"


def build_information_questions(
    question_required_fields: list[InformationRequest],
    observations: list[InformationResult],
) -> list[PendingInformationQuestion]:
    """Build questions for unresolved required information."""

    if not isinstance(question_required_fields, list):
        raise ValueError("Invalid question requests")

    if not isinstance(observations, list):
        raise ValueError("Invalid observations")

    observation_map = {}

    for observation in observations:
        validate_information_result(observation)

        key = information_key(observation)

        if key in observation_map:
            raise ValueError("Duplicate information observation")

        observation_map[key] = observation

    questions = []
    seen = set()

    for request in question_required_fields:
        validate_information_request(request)

        if request["requirement"] == "optional":
            continue

        key = information_key(request)

        if key in seen:
            continue

        observation = observation_map.get(key)

        if observation is None:
            continue

        status = observation["status"]

        if status not in {
            "missing",
            "ambiguous",
            "invalid",
        }:
            continue

        if (
            status == "invalid"
            and observation.get("source") not in {
                "user_input",
                "current_consultation",
                "temporary_scenario",
            }
        ):
            continue

        question_text = get_question_text(
            request["field"]
        )

        if status == "ambiguous":
            question_text = (
                "말씀해 주신 정보를 정확히 확인하고 싶어요. "
                + question_text
            )

        elif status == "invalid":
            question_text = (
                "입력하신 정보를 다시 확인해 주세요. "
                + question_text
            )

        question: PendingInformationQuestion = {
            "field": request["field"],
            "scope": deepcopy(request["scope"]),
            "question": question_text,
            "reason": observation.get("reason", status),
        }

        validate_pending_question(question)

        questions.append(question)
        seen.add(key)

    return questions


