"""Adapt the existing Registry as the sole source of requirements and recipes."""
from agent.supervisor.engine.semantic_contracts import Requirement, Template, ContractError
from agent.supervisor.planning.tasks.coverage import DESCRIPTIONS
from agent.supervisor.planning.scoped_execution import SUPPORTED
from agent.supervisor.planning.scenarios.registry import draft_only

# Semantic distinctions, not keyword routing. The original Registry remains authoritative.
_DISTINCTIONS = {
    'general': ('금융 개념을 설명한다. 실제 검색·추천·계산이 아닌 설명.', ('실제 상품 검색', '개인별 추천', '명시 조건 계산')),
    'public_rate': ('개인정보 없이 공개 상품 금리를 조회한다.', ('사용자 자산 기준 추천', '지정 금리의 만기 계산')),
    'saving_recommendation': ('새로 저축할 적금 추천. 월 납입 예정액과 기간은 상담 입력이다.', ('특정 상품의 사실만 조회', '기존 계약 변경 비교', '상품 검색 없는 계산')),
    'savings_capacity_planning': ('소득·생활비·기존 의무상환으로 아직 정하지 않은 지속 가능한 납입 범위를 산정하고 명시 요청 시 상품 추천. 예: 내 월급과 생활비 기준 얼마짜리 적금이 적당해?', ('사용자가 납입액을 이미 결정한 적금 추천', '단순 현금흐름 산술 계산만 요청', '기존 계약 유지·조정 전략 비교')),
    'deposit_allocation': ('목돈을 예금으로 운용하거나 비상금과 구분한다.', ('정기적 월 납입 적금', '기존 예금 중도해지 비교')),
    'product_eligibility': ('특정 상품에 본인이 가입 가능한지 또는 개인 가입 자격 충족 여부를 검토. 예: 그 적금에 나도 가입 가능해?', ('공개 가입조건만 조회', '특정 상품 없는 일반 맞춤 추천', '대출 필요액/대출 탐색')),
    'product_based_calculation': ('지정 상품 또는 이전 추천 후보의 실제 공시 조건을 조회하여 납입/예치에 따른 이자·만기금·비용 계산. 예: 두 번째 적금에 월 50만원 넣으면 얼마야?', ('사용자가 직접 지정한 가정 금리 계산', '단순 공개 금리 조회', '기존 계약 유지·해지 비교')),
    'policy_eligibility': ('개인 상황에 맞는 지원정책 후보·자격 조건 탐색. 초기 검색에 보편 필수 프로필 없음.', ('정책 일반 조회', '다른 상품을 검색하지 말라는 제외 요청')),
    'policy_benefit_projection': ('정책 지원·매칭·이자보조 등 실제 혜택이 저축 목표나 현금흐름에 주는 효과를 조건부 계산. 예: 아까 추천한 지원금을 받으면 얼마나 더 모여?', ('정책 공개 내용만 조회', '개인 정책 후보 검색만 요청', '지원금 확정 수령 단정')),
    'product_policy_combination': ('기존 복합 레시피. 신규 요청은 적금/예금 추천과 정책 추천을 각각 선택한다.', ()),
    'maintain_and_add': ('기존 금융 계약을 유지하며 별도 예산으로 추가 가입.', ('기존 계약 해지·변경 비교', '기존 계약과 무관한 공개 조회')),
    'context_correction': ('직전 상담의 의미·조건을 설명하거나 정정한다. 새로운 추천이 주목적이면 해당 추천 템플릿에 과거 참조를 포함한다.', ('새로운 독립 추천',)),
    'goal_debt_allocation': ('한 순저축 목표와 기존 대출의 추가상환 간 월 여유예산 비중을 여러 전략으로 비교. 신규 대출금은 저축액이 아님.', ('새로운 대출로 지출 자금 조달', '단일 저축 계획', '기존 대출 없는 단순 적금 추천')),
    'goal_funding_comparison': ('실제로 지출할 구체적인 목적의 자금을 저축 또는 부족분 대출로 마련하는 전략 비교. 순저축 목표에는 적용 금지.', ('기존 대출 추가상환과 저축 배분', '순저축·순자산 자체를 늘리는 목표')),
    'financial_goal': ('목표 금액·기한의 달성 가능성과 자금 계획.', ('여러 독립 목표', '단순 원금 계산',)),
    'multi_goal_planning': ('목표별 금액·기한이 다른 복수 목표의 예산 배분.', ('단일 목표',)),
    'profile_update': ('현재 사용자 정보의 영구 등록·변경을 명시적으로 요청.', ('이번 상담에만 쓰는 조건', '가상 조건')), 
    'custom': ('정상 금융 상담이지만 등록 업무 조합으로 처리하기 어려움. route adaptive 사용.', ()),
    'product_lookup': ('이름이 특정된 상품의 공개 정보만 확인. 개인 자격이나 만기금 추천 없음.', ('개인별 가입 가능성', '개인화 추천')),
    'product_search': ('개인화 없이 유형·금리 등 일반 상품 목록 검색.', ('내 상황에 맞는 추천',)),
    'institution_products': ('특정 금융기관의 상품 목록 조회.', ('개인화 추천',)),
    'policy_lookup': ('이름이 특정된 정책의 공개 내용 확인.', ('개인별 자격 판정',)),
    'policy_search': ('개인화 없이 특정 주제의 정책 목록 검색.', ('개인 상황에 맞는 정책 추천',)),
    'info_compare': ('명시된 상품·정책의 공개 사실 비교. 가입·해지 전략 비교는 아님.', ('개인 계약 유지·해지 전략',)),
}


# Catalog describes the native recipes; compiler remains the authority.
_CONSULTATION_AGENTS = {
    'savings_capacity_planning': ('fund','product'),
    'product_eligibility': ('product',),
    'saving_recommendation': ('product','fund'), 'deposit_allocation': ('product','fund'),
    'product_based_calculation': ('product','fund'),
    'policy_benefit_projection': ('policy','fund','product'),
    'product_policy_combination': ('product','policy','fund'), 'loan_eligibility': ('product','fund'),
    'policy_eligibility': ('policy',), 'policy_portfolio': ('policy',),
    'public_rate': ('product',), 'maintain_and_add': ('product','fund'),
    'contract_switch': ('product','fund'), 'deposit_switch': ('product','fund'),
    'policy_switch': ('product','policy','fund'), 'loan_repayment': ('fund',),
    'loan_refinance': ('product','fund'), 'debt_vs_savings': ('product','fund'),
    'financial_goal': ('fund',), 'multi_goal_planning': ('product','fund'),
    'goal_debt_allocation': ('product','fund'), 'goal_funding_comparison': ('product','fund'),
    'liquidity_crisis': ('fund',), 'contract_maturity': ('product','fund'),
    'budget_reallocation': ('fund',),
}


def from_native():
    from agent.supervisor.planning.tasks.registry import REGISTRY
    from agent.supervisor.planning.tasks.calculation_catalog import CALCULATIONS
    from agent.supervisor.planning.tasks.lookup_catalog import LOOKUPS
    from agent.supervisor.planning.tasks.info_catalog import INFO
    result = {}
    for tid, t in REGISTRY.items():
        spec = CALCULATIONS.get(tid) or LOOKUPS.get(tid) or INFO.get(tid)
        cat = ('calculation' if tid in CALCULATIONS else 'lookup' if tid in LOOKUPS else
               'information' if tid in INFO else 'control' if tid in {'general','custom','profile_update','context_correction','public_rate'} else 'consultation')
        description, exclusions = _DISTINCTIONS.get(tid, (t.pattern, ()))
        if tid in DESCRIPTIONS:
            description, exclusion = DESCRIPTIONS[tid]
            exclusions = (exclusion,)
        if tid == 'existing_contract_projection':
            description = '기존 단일 예금·적금의 확정 약정 만기 수령액 또는 확인된 해지 정산금 계산. 실제 거래 아님.'
        if tid in SUPPORTED:
            description += ' 범위별 확인된 입력으로 독립 계산; 대출 상품 승인 및 실제 변경을 보장하지 않음.'
        if draft_only(tid):
            description += ' 현재 분기별 실행 계약 미검증으로 안내 전용.' 
        policy = 'required' if tid == 'context_correction' else 'none'
        purpose = (('이전 상담 및 설명 대상 식별',) if policy == 'required' else
                   ('상담 연속성에 필요한 이전 상담 문맥 확인',) if policy == 'if_relevant' else ())
        reqs = []
        for r in t.requirements:
            stage = 'calculation' if tid in {'saving_recommendation','deposit_allocation'} and r.stage=='intake' else r.stage
            reqs.append(Requirement(r.field,r.label,r.kind,stage,r.required,r.source))
        agents = ('fund',) if tid in CALCULATIONS else (spec.agent,) if tid in LOOKUPS else tuple(spec.agents) if tid in INFO else _CONSULTATION_AGENTS.get(tid, ())
        if tid in SUPPORTED:
            agents = ('fund',)
        result[tid] = Template(tid,t.title,description,tuple(reqs),tuple(t.reads),policy,purpose,
                               (spec.example,) if spec else (),tuple(exclusions),agents,t.mode,cat,t.version)
    if not result or 'custom' not in result:
        raise ContractError('NATIVE_REGISTRY_UNAVAILABLE')
    return result
