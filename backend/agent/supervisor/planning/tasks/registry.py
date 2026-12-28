"""Declarative requirements, not golden answers. All money/rates come from inputs."""
from dataclasses import dataclass
from agent.supervisor.planning.tasks.coverage import MODES, STRATEGY_CANDIDATES, DESCRIPTIONS
from agent.supervisor.planning.tasks.calculation_catalog import CALCULATIONS
from agent.supervisor.planning.tasks.lookup_catalog import LOOKUPS
from agent.supervisor.planning.tasks.info_catalog import INFO

@dataclass(frozen=True)
class Requirement:
    field: str
    label: str
    kind: str = 'money'
    # Hard requirements block only their consuming stage; others are conditional.
    stage: str = 'intake'
    required: bool = True
    source: str = 'user'

@dataclass(frozen=True)
class Template:
    id: str
    title: str
    pattern: str
    # Relevant read scope, not a list of mandatory user questions.
    reads: tuple[str, ...] = ()
    requirements: tuple[Requirement, ...] = ()
    mode: str = 'candidate_compare'
    memory: bool = True
    version: int = 1

B = 'basic_profile.'
F = 'financial_profile.'
PERSON = (B+'birth_date', B+'employment_status', F+'monthly_net_income_krw')
POLICY = (B+'birth_date', B+'region_sido', B+'region_sigungu', B+'employment_status', B+'household_size', F+'annual_gross_income_krw', F+'policy_benefits')
# Reuse the existing projections; no changes to the shared profile or search payload schema.
# The search binding already reads goals/risk/assets/cashflow and policy basic fields.
SAVING_READS = PERSON + (B+'goals', B+'risk_tolerance', B+'owns_home', B+'region_sido', B+'region_sigungu', F+'available_assets_krw', F+'monthly_living_expenses_krw', F+'monthly_debt_payment_krw', F+'reported_monthly_savings_capacity_krw')
POLICY_READS = POLICY + (B+'owns_home', B+'marital_status', B+'goals')
HOLD = (F+'holdings', F+'available_assets_krw', F+'monthly_net_income_krw')
DEBT = (F+'liabilities', F+'available_assets_krw', F+'monthly_net_income_krw', F+'monthly_debt_payment_krw')
R = Requirement
SAVING = (R('monthly_contribution_krw','월 신규 저축 가능액'), R('term_months','희망 저축 기간','months'))
DEPOSIT = (R('deposit_total_krw','운용할 보유자금'), R('emergency_reserve_krw','별도 비상금'), R('term_months','희망 예치 기간','months'))
# Contract identity is separate from catalogue information. User-reported contracts are allowed.
CONTRACT = (R('contract_name','기존 계약 상품명','text'), R('contract_principal_krw','현재 납입 원금'), R('contract_term_months','기존 계약 전체 기간','months'), R('contract_elapsed_months','이미 납입한 기간','months'), R('contract_monthly_krw','기존 월 납입액'), R('contract_rate_pct','기존 약정금리(연 %)','rate',required=False))
# Keep-or-switch computes the kept contract's maturity, so its rate is required.
SWITCH = CONTRACT[:-1] + (R('contract_rate_pct','기존 약정금리(연 %)','rate'),) + (R('horizon_months','비교 기간','months'), R('early_termination_terms','실제 해지 이율·환급 규칙','text','evidence',False,'catalog'))
GOAL_COMMON = (R('target_amount_krw','목표 금액'), R('horizon_months','공통 목표 기한','months'),
               R('initial_savings_krw','비상금을 제외하고 목표에 배정 가능한 초기 자금'),
               R('monthly_budget_krw','생활비 및 기존 의무 상환 후 매월 목표에 배정할 여유예산'))
TEMPLATES = (
    Template('general','금융 개념 설명',r'금융 용어/개념에 관한 일반 질문',memory=False),
    Template('public_rate','공개 금융상품 금리 조회',r'개인화 없는 금리 순위/상품 조회',memory=False),
    Template('saving_recommendation','맞춤 적금 추천',r'새로운 적금 추천 및 저축 계획',SAVING_READS+(F+'holdings',),SAVING),
    Template('savings_capacity_planning','저축 여력 및 납입 계획',
             '실수령액·생활비·의무 상환을 고려하여 지속 가능한 월 납입 범위를 산정하고 요청 시 적금 추천',
             (F+'monthly_net_income_krw',F+'monthly_living_expenses_krw',F+'monthly_debt_payment_krw',F+'available_assets_krw',F+'reported_monthly_savings_capacity_krw'),
             (R(F+'monthly_net_income_krw','월 실수령액',stage='calculation',source='profile'),
              R(F+'monthly_living_expenses_krw','월 필수 생활비',stage='calculation',source='profile'),
              R(F+'monthly_debt_payment_krw','월 의무 부채상환액',stage='calculation',source='profile'),
              R('term_months','희망 가입 기간','months','calculation',False)),memory=False),
    Template('deposit_allocation','목돈·비상금 분리 예금',r'보유 현금의 예금 운용',SAVING_READS,DEPOSIT),
    Template('product_eligibility','특정 금융상품 개인 자격 검토',
             '지정 상품 또는 이전 추천 후보의 실제 가입 자격을 개인 조건과 대조',
             tuple(dict.fromkeys(PERSON+(B+'owns_home',B+'region_sido',B+'region_sigungu',F+'annual_gross_income_krw',F+'holdings'))),
             (),memory=False),
    Template('loan_eligibility','전세/기타 대출 자격 검토',r'필요액 및 대출 자격 검토',PERSON+(B+'owns_home',B+'region_sido',B+'region_sigungu',F+'annual_gross_income_krw',F+'liabilities'),(R('jeonse_deposit_krw','전세보증금',required=False),R('own_funds_krw','전세에 사용할 자기자금',required=False),R('loan_amount_krw','필요 대출액',required=False))),
    Template('product_based_calculation','실제 상품 조건 기반 금융 계산',
             '지정 상품의 검증된 실제 금리 옵션으로 납입·예치 및 만기/이자 계산; 사용자 지정 가정 금리 계산과 구분',
             (), (R('calculation_amount_krw','계산할 월 납입액 또는 일시 예치금',stage='calculation'),
                  R('term_months','계산 기간','months','calculation'),
                  R('rate_options','실제 상품 금리 옵션','text','evidence',False,'catalog')),memory=False),
    Template('policy_eligibility','정책 검색·자격 판단',r'개인화 정책 지원 검색',POLICY_READS,()),
    Template('policy_benefit_projection','정책 혜택 반영 재무 계산',
             '정책 혜택 금액과 지급조건이 현금흐름·저축 목표에 미치는 효과를 조건부 계산',
             POLICY_READS+(F+'available_assets_krw',F+'reported_monthly_savings_capacity_krw'),
             (R('horizon_months','혜택 비교 기간','months','calculation',False),
              R('monthly_contribution_krw','비교 월 납입액',stage='calculation',required=False),
              R('initial_savings_krw','비교 초기자금',stage='calculation',required=False),
              R('target_amount_krw','저축 목표 금액',stage='calculation',required=False),
              R('amount_krw','실제 정책 지원금액','money','evidence',False,'catalog'),
              R('payment_frequency','실제 정책 지급방식','text','evidence',False,'catalog'),
              R('duplication_rules','실제 중복수혜 조건','text','evidence',False,'catalog')),memory=False),
    Template('product_policy_combination','상품·정책 병행 활용',r'금융상품과 정책을 함께 활용',tuple(dict.fromkeys(SAVING_READS+POLICY_READS+(F+'holdings',))),SAVING),
    Template('context_correction','이전 상담 설명·오해 정정',r'직전 답변·추천 조건 재확인',(),(),mode='followup'),
    Template('multi_goal_planning','다중 목표 저축',r'서로 다른 금액/기간 목표를 동시에 달성',PERSON+(B+'goals',F+'available_assets_krw',F+'holdings'),(R('goals','목표별 이름·금액·기한','goals'),R('monthly_budget_krw','전체 월 저축 예산'),R('initial_savings_krw','목표에 배정 가능한 초기 저축액')),mode='roadmap'),
    Template('maintain_and_add','기존 계약 유지 및 추가 가입',r'기존 계약 변경 금지, 신규 예산 사용',HOLD,CONTRACT[:-1]+(R('additional_monthly_krw','추가 월 저축 가능액'),R('new_term_months','신규 적금 희망 기간','months',required=False))),
    Template('contract_switch','적금 유지 vs 해지 후 전환',r'기존 적금 유지와 중도해지 재운용 비교',HOLD,SWITCH,mode='strategy_compare'),
    Template('deposit_switch','예금 유지 vs 해지 후 재예치',r'기존 예금의 중도해지 비교',HOLD,tuple(r for r in SWITCH if r.field!='contract_monthly_krw'),mode='strategy_compare'),
    Template('policy_switch','기존 계약 vs 정책금융 전환',r'기존 계약과 정책형 금융상품 전환/병행 비교',tuple(dict.fromkeys(HOLD+POLICY)),CONTRACT+(R('horizon_months','비교 기간','months'),),mode='strategy_compare'),
    Template('loan_repayment','대출 유지 vs 조기 상환',r'기존 대출의 부분/전액 조기 상환',DEBT,(R('loan_balance_krw','남은 대출 원금'),R('repayment_budget_krw','상환에 사용할 자금'),R('horizon_months','비교 기간','months')),mode='strategy_compare'),
    Template('loan_refinance','대출 유지 vs 대환',r'대환 대출과 기존 대출 비교',DEBT,(R('loan_balance_krw','남은 대출 원금'),R('horizon_months','비교 기간','months'),R('contract_name','기존 대출 상품명','text',required=False),R('loan_rate_pct','기존 대출 약정금리','rate',required=False)),mode='strategy_compare'),
    Template('debt_vs_savings','부채 상환 vs 저축',r'저축과 부채 상환 중 선택',DEBT,(R('monthly_budget_krw','월 여유자금'),R('horizon_months','비교 기간','months')),mode='strategy_compare'),
    Template('financial_goal','단일 금융 목표 계획',r'목표 금액과 기한에 맞는 납입 계획',PERSON+(B+'goals',F+'available_assets_krw'),(R('target_amount_krw','목표 금액'),R('horizon_months','목표까지 남은 기간','months'),R('initial_savings_krw','목표에 사용할 현재 저축액'), R('monthly_budget_krw','목표에 배정할 월 여유예산',required=False)),mode='roadmap'),
    Template('goal_debt_allocation','목표 저축·기존 대출 추가상환 배분',
             '순저축 목표 달성을 위한 기존 부채 추가상환과 적금의 예산 비중 비교',
             tuple(dict.fromkeys(SAVING_READS+DEBT)), GOAL_COMMON+(R('loan_balance_krw','기존 대출 잔여 원금'),
             R('loan_rate_pct','기존 대출 약정 금리','rate','calculation',False),
             R('early_repayment_terms','실제 중도상환 조건','text','evidence',False,'catalog')),
             mode='strategy_compare',memory=False),
    Template('goal_funding_comparison','실제 지출 목표 자기자금·대출 조달 비교',
             '실제 지출 목적의 목표 비용을 자기자금과 저축으로 마련하거나 부족액만 대출로 조달하는 비교; 순저축 목표에 대출을 포함하지 않음',
             tuple(dict.fromkeys(SAVING_READS+DEBT)), GOAL_COMMON,mode='strategy_compare',memory=False),
    Template('liquidity_crisis','긴급 유동자금 마련',r'급한 자금의 확보 수단 비교',HOLD+DEBT,(R('target_amount_krw','필요한 긴급 자금'),),mode='strategy_compare'),
    Template('contract_maturity','만기 후 재운용',r'만기 수령액 재예치 또는 보관',HOLD,(R('contract_name','만기 대상 계약','text'),R('horizon_months','재운용 기간','months')),mode='strategy_compare'),
    Template('budget_reallocation','소득·지출 변화와 재배분',r'소득 감소 후 계약 유지/조정',HOLD+DEBT,(R('monthly_budget_krw','현재 월 가용자금'),R('horizon_months','비교 기간','months')),mode='strategy_compare'),
    Template('policy_portfolio','복수 정책 활용',r'복수 정책 지원의 자격 및 중복수혜 판단',POLICY,()),
    Template('profile_update','프로필 변경 요청',r'사용자가 프로필 저장·변경 명시',PERSON+HOLD,(),mode='approval'),
    Template('custom','비정형·혼합 상담',r'명확한 기존 템플릿으로 안전하게 결정할 수 없음',(),(),mode='adaptive'),
)
TEMPLATES += tuple(Template(k,s.title,'사용자가 직접 지정한 조건의 계산; 상품/정책 추천 아님',(),tuple(R(f.key,f.label,f.kind) for f in s.fields),mode='strategy_compare' if k=='fixed_rate_comparison' else 'candidate_compare',memory=False,version=2) for k,s in CALCULATIONS.items())
TEMPLATES += tuple(Template(k,s.title,'명시된 공개 상품/정책의 특정 사실만 조회',(),(),memory=False,version=2) for k,s in LOOKUPS.items())
TEMPLATES += tuple(Template(k,s.title,'명시된 상품/정책 정보의 조회·검색·비교; 개인 상담 아님',(),(),memory=False,version=3) for k,s in INFO.items())
# Coverage definitions are registered once; the same registry feeds Decision and compiler.
TEMPLATES += tuple(Template(tid, DESCRIPTIONS[tid][0].split('.')[0], DESCRIPTIONS[tid][0], (),
                            tuple(R(f.key, f.label, f.kind, 'calculation') for f in spec[1]),
                            memory=False, version=4) for tid, spec in MODES.items())
TEMPLATES += tuple(Template(tid, spec[0], spec[0] + '; 분기별 값 전달 검증 전에는 실행 보류.', (), (),
                            mode='strategy_compare', memory=False, version=4) for tid, spec in STRATEGY_CANDIDATES.items())
# Scoped jobs register every field for the existing Profile v1 contract.
from dataclasses import replace as _replace
from agent.supervisor.planning.scoped_execution import SUPPORTED as _SCOPED, registered_fields as _registered_fields

TEMPLATES = tuple(_replace(t, requirements=tuple(R(k, f.label, f.kind, 'calculation', f.required)
    for k, f in _registered_fields(t.id)), reads=(), version=5,
    pattern=t.pattern.replace('; 분기별 값 전달 검증 전에는 실행 보류.', '; 명시한 분기별 입력으로 독립 계산.'))
    if t.id in _SCOPED else t for t in TEMPLATES)
REGISTRY = {t.id:t for t in TEMPLATES}
assert len(REGISTRY) == len(TEMPLATES)
# One intake can ask for every user input of one template, each as its own question.
MAX_USER_INPUTS = max(sum(r.source != 'catalog' for r in t.requirements) for t in TEMPLATES)
