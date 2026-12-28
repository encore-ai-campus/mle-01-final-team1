"""One input/selection specification per existing native template ID.

Selection text is intentionally independent of field contracts. Field names,
units, requirement ownership and dynamic requiredness come from the existing
registry/requirements; no second financial requirement registry is introduced.
"""
from dataclasses import dataclass

from agent.supervisor.engine.semantic_contracts import ContractError


@dataclass(frozen=True)
class Spec:
    use: str
    distinguish: str
    input_guidance: str
    fields: tuple[str, ...] = ()
    domains: tuple[str, ...] = ()


P = ('product',)
Y = ('policy',)
BOTH = ('product', 'policy')
TARGET = ('targets', 'product_types', 'institution_name', 'aspects')
LIST = ('product_types', 'institution_name', 'aspects', 'requested_limit')
POLICY_LIST = ('aspects', 'requested_limit')
# This table is descriptive metadata, not an alternative router or execution
# recipe. The model sees use/distinguish ONLY on the first request.
SPECS = {
    'general': Spec('등록된 전문 금융 업무가 없는 개념 설명', '수치 계산·실제 조회·개인 추천·이전 상담 근거 설명은 전문 업무', '설명할 개념과 사용자가 명시한 설명 범위를 보존. 새 상품·계산·개인 조건을 만들지 않는다.'),
    'public_rate': Spec('개인화 없이 공개 예금·적금 금리 정보 조회', '특정 상품 조회와 신규 맞춤 추천, 가정 금리 계산 제외', '예금/적금 등 실제 명시 종류와 공개 금리 요구만 보존. 공시 기준시점과 실제 적용금리는 Product가 확인. 대출을 예금으로 바꾸지 않는다.', ('product_types', 'aspects'), P),
    'saving_recommendation': Spec('신규 월 납입 적금의 개인화 추천', '기존 납입은 배경이고 신규 추천만 요청하면 이 목적. 기존 계약 유지와 추가 가입을 함께 설계하면 maintain_and_add. 저축 여력 산정 결과로 이어지는 추천은 savings_capacity_planning. 독립 확정 예산 추천만 이 ID', '새로 배정할 월 납입액과 희망 기간을 기존 납입액·계약기간과 구분. 우대조건, 은행 제외, 위험 선호 등 실제 요구를 원문 제약에 보존. 과거 추천은 대상 식별에만 사용. 소득·지출은 Profile에서 확인한다.'),
    'savings_capacity_planning': Spec('지속 가능한 월 저축 여력 및 납입 범위 상담', '저축 여력을 먼저 산정한 뒤 그 범위로 적금 추천까지 요청하면 하나의 업무. 이미 확정한 독립 납입액의 추천, 단순 산술과 구분', '실수령액·필수 생활비·기존 의무상환은 월 단위로 구분. 적금이라는 말만으로 상품 추천을 추가하지 않는다. 저축 여력 계산에 더하여 실제 신규 적금 추천을 명시한 경우에만 product_types=[savings].', ('product_types',), P),
    'deposit_allocation': Spec('목돈 예금 운용 및 비상금 분리 상담', '월납 적금 추천, 기존 예금 해지 비교, 단순 차감 계산과 구분', '전체 보유자금, 별도 비상금, 실제 예치 예정액, 희망 기간을 구분. 확정 예치 원금과 전체 잔액을 동일시하지 않는다. 비상금 미지정은 0이 아니다. 기관·상품 선호는 원문 제약으로 보존.'),
    'product_eligibility': Spec('특정 금융상품에 본인이 가입 가능한지 검토', '공개 가입조건의 단순 조회와 상품 추천은 다름', '가입 자격을 판단할 정확한 상품·기관 원문을 보존. 상품 이름과 사용자 보유계약 별칭을 구분. 나이·소득·주거조건은 인증 Profile/현재 입력, 가입요건은 공시 자료에서 확인. 과거 추천은 현재 자격 확정이 아니다.', TARGET, P),
    'loan_eligibility': Spec('실제 대출 탐색 및 개인 대출 자격·필요액 상담', '사용자가 가정한 상환액·대출 원금 역산과 구분', '전세 보증금, 실제 투입 자기자금, 필요 대출액을 구분. 단순 자격 조회에 금액 필수 질문을 만들지 않는다. 대출 종류 및 실제 공개 요구만 추출. 신용대출 등 지원 범위 판단은 기존 검증이 담당하며 전세대출로 대체하지 않는다.', ('product_types', 'aspects'), P),
    'product_based_calculation': Spec('특정 실제 금융상품의 공시 조건으로 이자·만기금·비용 계산', '가정 금리 계산, 공개 금리 조회, 기존 계약 유지·해지 전략과 구분', '정확한 명시 상품명 및 기관, 실제 명시 종류·공개 항목을 보존. 월납액과 일시 예치금을 구분하며 금액·기간은 기존 계산 입력. 금리 옵션은 Product의 검증 결과만 사용. 순번·과거 추천 지칭을 상품명으로 만들지 않는다.', TARGET, P),
    'policy_eligibility': Spec('개인 상황에 맞는 청년 정책 후보 및 수혜 자격 탐색', '공개 정책 목록 조회와 특정 지원 효과 계산은 다름', '지원 목적·지역·대상 선호·중복수혜 제외를 실제 원문 제약으로 보존. 일반적인 공통 필수 프로필을 추가하지 않는다. 나이·소득·지역·가구는 Profile/사용자 입력, 조건은 Policy 확인. 과거 대상의 공개 요구 항목만 aspects로 보존.', ('aspects',), Y),
    'policy_benefit_projection': Spec('정책 지원·매칭·이자 보조가 재무 목표에 미치는 조건부 효과 계산', '공개 정책 조회·별도 정책 추천·확정 수령과 구분. 특정 정책의 개인 신청 가능 검토는 별도 policy_eligibility가 필요한 현행 계약을 보존', '지원 효과 대상 정책과 명시적으로 결합한 상품만 targets. 월 납입액, 초기자금, 목표액, 비교 기한은 서로 구분. 실제 지원금·주기·중복수혜 규칙은 Policy 증거이며 추정 금지. 수혜를 전제하지 않는다.', TARGET, BOTH),
    'product_policy_combination': Spec('기존 상품·정책 병행 활용 상담 유형', '새 독립 추천+정책 탐색은 각각 saving_recommendation/deposit_allocation과 policy_eligibility 선택', '기존 복합 Recipe 호환용. 예금 일시금과 적금 월납을 구분하며 상품·정책의 독립 요구는 원문 보존. 금액·기간·비상금 요구는 기존 동적 Requirements. 혜택 및 실제 자격은 각 전문 Agent 검증.'),
    'context_correction': Spec('이전 답변의 판단 이유·근거 설명 또는 기존 상담 내용 정정', '지난번 추천 상품의 이름·가입조건·금리 재조회는 product_lookup; 과거 정책 조회는 policy_lookup. 새 추천·자격·계산은 해당 목적', '정정 대상과 이전 답변 참조를 원문으로 보존. 단순 과거 추천 조회를 이 템플릿으로 바꾸지 않는다. 이전 상담 기록·실제 설명 가능 여부는 기존 보호 경로에서 확인.'),
    'multi_goal_planning': Spec('독립적인 여러 저축 목표의 예산 배분 로드맵', '단일 목표 및 동일 목표의 경제 전략 비교와 구분', '목표마다 이름·금액·기한을 분리, 공통 월 예산과 초기자금은 중복 계상하지 않는다. 동일 돈을 목표별로 임의 배정하지 않는다. 목표 목록과 배분값은 기존 scoped/Profile 계약에서 검증.'),
    'maintain_and_add': Spec('기존 금융계약을 유지하고 별도 신규 예산으로 추가 가입', '기존 계약 해지·대환·조정 비교 또는 기존 계약과 무관한 신규 추천과 구분. 기존 계약이 배경인 독립 신규 추천은 saving_recommendation', '기존 계약의 상품명/별칭, 납입 원금·전체 기간·경과 기간·기존 월납을 신규 월 납입액/희망 기간과 분리. 현재 보유 계약은 과거 상담 참조가 아님. 유지 조건을 보존하며 실제 계약 변경이나 미납 여부를 추정하지 않는다.'),
    'contract_switch': Spec('기존 적금 유지와 중도해지 후 전환의 전략 비교', '기존 계약 유지+추가 가입, 단일 해지 정산 계산과 구분. 교체 후보 탐색은 기본 목적', '기존 계약과 교체 후보를 구분. 기존 납입 원금·월납·전체/경과 기간·확인 금리, 공통 비교 기간과 실제 해지 정산 조건을 보존. 등록 계약인지 여부는 기존 바인딩이 확인. 과거 추천 참조와 현재 보유 계약을 혼동하지 않는다.'),
    'deposit_switch': Spec('기존 예금 유지와 해지 후 재예치 전략 비교', '적금 월납 계약 비교·신규 목돈 운용과 구분. 교체 후보 검색은 기본 업무', '기존 예금 원금·전체 기간·경과 기간·약정금리·비교 기한을 분리. 해지 환급금은 원금이나 만기금과 같지 않음. 교체 후보의 금리·해지조건을 기존 계약에 대입하지 않는다.'),
    'policy_switch': Spec('기존 금융계약 유지와 정책금융 전환 비교', '독립 정책 탐색 및 신규 상품·정책 병행 추천과 구분', '기존 계약의 사실·조건과 전환 대상 정책을 분리. 실제 신청·중복수혜·해지환수는 전문가 확인. 공통 비교기간과 사용 가능 자금 보존. 현재 계약과 이전 상담 기억을 구분.'),
    'loan_repayment': Spec('기존 대출의 원래 상환 유지와 조기상환 중 전략 선택', '기존 일정 유지 대 조기상환 비교. 같은 여유예산으로 적금 납입 대 추가상환을 비교하면 debt_vs_savings; 단독 수치 계산과 구분', '남은 원금, 즉시 상환에 쓰는 자금, 공통 비교기간 및 기존 상환 일정/약정금리를 구분. 상환 수수료와 기회비용 미확인 값을 0으로 만들지 않는다. 비교 대안에만 적용되는 조건을 혼합하지 않는다.'),
    'loan_refinance': Spec('기존 대출 유지와 새 대출로 대환 비교', '기존 대출 조기상환 또는 신규 단일 대출 자격과 구분', '기존 잔여원금·계약명·약정금리·비교기간과 새 대출 조건 분리. 수수료·실제 승인·금리 조건은 증거 필요. 대환을 실제 실행하지 않는다.'),
    'debt_vs_savings': Spec('월 여유자금을 기존 부채 상환 또는 저축에 배정할 전략 비교', '비교 대안이 적금/저축 vs 추가 부채상환이면 대출 언급이 많아도 이 ID. 목표액 달성+부채배분은 goal_debt_allocation; 기존 상환 유지 vs 즉시 조기상환은 loan_repayment', '공통 월 여유예산과 비교기간, 기존 의무상환과 추가상환, 저축액을 분리. 양쪽 대안에서 같은 여유예산을 중복 사용하지 않는다. 실제 기존 금리·정책 혜택은 확인 전 확정하지 않는다.'),
    'financial_goal': Spec('단일 목표 금액 달성 가능성·월 납입액·달성기간 계획', '단순 부족액 차감, 복수 목표, 실제 지출 조달전략 비교와 구분', '목표 금액, 목표에 배정한 현재자금, 월 납입액/여유예산, 기한을 분리. 기간 역산·납입액 역산·달성 가능성의 동적 Requirements를 따른다. 이자/세후 요구를 원금 계산으로 무단 축소하지 않는다.'),
    'goal_debt_allocation': Spec('하나의 순저축 목표와 기존 부채 추가상환 간 예산 비중 비교', '새로운 대출로 실제 지출자금 마련과 구분', '목표 전용 초기자금, 공통 월 여유예산/기간, 기존 대출 잔액·확정 금리·잔여기간·상환방식, 추가상환 허용·수수료·중간안 비율의 기존 scoped 필드를 구분. 월 의무상환을 여유예산에서 두 번 차감하지 않는다. 신규 대출은 저축액 아님.'),
    'goal_funding_comparison': Spec('실제 지출 목적의 목표자금 자기자금 조달 vs 부족분 대출 비교', '순저축 목표 및 기존 부채 추가상환 배분과 구분', '실제 지출 목표, 초기 목표자금, 월 여유예산, 공통 기한과 부족분 대출 가정 금리·기간·상환방식·수수료·지출 이후 월 상환예산을 구분. 대출 승인·실행·양의 부족분은 기존 검증에서 확인.'),
    'liquidity_crisis': Spec('긴급하게 필요한 유동자금을 마련할 대안 비교', '장기 목표 저축 및 단순 자금 부족액 계산과 구분', '긴급 필요금액과 현재 사용 가능한 현금·계약·부채를 구분. 미확인 계약 해지 가능액이나 대출 가능액을 추정하지 않는다. 긴급 기한/제약은 원문 보존.'),
    'contract_maturity': Spec('기존 계약 만기 이후 수령자금의 보관·재운용 전략', '단일 계약 만기 수령액 계산과 구분', '만기 대상 계약, 실제 수령 가능액과 재운용 기간을 구분. 기존 약정·수령일·신규 금리는 확인 전 확정하지 않는다. 보유계약을 과거 상담 기억으로 취급하지 않는다.'),
    'budget_reallocation': Spec('소득·지출 변화에 따른 기존 계약 유지·조정 및 예산 재배분 비교', '단순 현재 월 현금흐름 산술, 신규 저축 여력 상담과 구분', '변경 전·후 실수령액/필수지출/의무상환/기존 납입, 현재 월 가용자금, 비교기간을 구분. 변경 시점과 유지 제약을 원문으로 보존. 기존 계약을 임의 변경하지 않는다.'),
    'policy_portfolio': Spec('여러 지원정책을 함께 활용할 자격·중복수혜 검토', '단일 정책 검색 또는 혜택의 수치 계산과 구분', '각 정책명·대상·신청 시점·중복 제한을 원문에서 분리. 실제 동시수혜 가능성과 수혜액은 Policy 확인. 과거 정책 재조회 시 요구 공개 항목 보존.', ('aspects',), Y),
    'profile_update': Spec('사용자 프로필의 영구 등록·변경을 명시 요청', '이번 상담만의 조건, 가상 계산과 구분', '사용자 본인의 명시 변경 요청인지, 임시 가정/타인 예시인지와 저장 금지 원문을 보존. 프로필 값이나 승인·쓰기 권한은 생성하지 않는다. 기존 Profile 승인 경로만 사용.'),
    'custom': Spec('등록 목적 조합으로 분류할 수 없는 정상 금융 문의', '정보 부족만으로 비정형 목적을 선택하지 않음', 'adaptive 제어 경로 전용. 신규 실행 계약/필드를 만들지 않는다.'),
    'simple_calculation': Spec('사용자 지정 가정 금리로 적금·예금 이자/만기금 계산', '실제 상품 조건 계산과 원금만 계산은 다름', '월납 또는 일시납, 기간, 명목 연금리, 상품 유형을 분리. 금리·세금·납입 시점 등 명시된 가정을 보존. 기존 정확 계산 입력 계약이 처리.'),
    'savings_principal': Spec('이자 없이 단일 월 납입 저축의 원금 계산', '여러 저축안 비교 및 금리 포함 계산과 구분', '월 납입액과 납입 기간만 사용하며 이자·지원금·수익률을 더하지 않는다. 원금만이라는 범위를 보존.'),
    'deposit_allocation_calculation': Spec('전체 보유금에서 비상금을 분리하는 산술 계산', '맞춤 예금 추천·자금 운용 상담과 구분', '전체 보유금과 별도 남길 비상금을 구분. 실제 예치금은 기존 차감 계산. 비상금이 전체를 초과하면 기존 검증.'),
    'loan_payment_calculation': Spec('가정 대출의 월 상환액·상환 일정 계산', '실제 대출 자격·월예산 기반 원금 역산·기존 대출 전략 비교와 구분', '대출 원금, 연이율, 기간, 상환방식을 구분. 금리/방식 미지정을 임의 보충하지 않는다. 실제 승인 없음.'),
    'cashflow_calculation': Spec('명시한 월 수입과 지출의 단순 산술 현금흐름', '지속 가능한 납입 범위 상담과 구분', '월 실수령액, 월 생활비, 월 의무상환을 같은 기간 단위로 구분. 세전 연봉을 월 실수령액으로 대체하지 않는다.'),
    'net_worth_calculation': Spec('현재 총자산과 총부채의 차이 계산', '미래 자산 전망·목표 부족액과 구분', '총자산과 가용현금은 다르며, 총부채와 월 상환액도 구분. 주어진 합계만 사용.'),
    'debt_burden_calculation': Spec('월 실수령액 대비 월 부채상환 비율 산술 계산', '규제 DSR·실제 대출 자격 판단과 구분', '월 실수령액과 월 의무상환액, 같은 기간 기준. 연소득 DSR로 변환하거나 0 분모 계산 금지.'),
    'housing_gap_calculation': Spec('전세보증금과 자기자금 차액 산술 계산', '월세/전세 전략 비교 및 실제 대출 추천과 구분', '보증금과 실제 투입할 자기자금만 구분. 부족액은 승인 가능 대출액이 아니다.'),
    'goal_gap_calculation': Spec('목표금액과 현재 목표용 자금의 부족액 산술 계산', '달성기간·월납입 계획 및 다중 목표와 구분', '목표금액과 목표에 배정 가능한 현재자금만 사용. 전체 자산을 목표자금으로 대체하지 않는다.'),
    'fixed_rate_comparison': Spec('동일 납입·예치 조건의 두 지정 금리 결과 비교', '납입액이나 기간 자체가 다른 저축안 비교와 구분', '공통 원금/월납·기간과 금리 A/B를 분리. 동일 납입시점·세금 가정 보존. 실제 상품 공시금리 추정 금지.'),
    'product_facts_lookup': Spec('명시적으로 인용한 상품명과 특정 공개 항목 조회', '일반 이름 조회, 개인 자격 및 추천과 구분', '정확한 상품명 및 요청 공개 항목을 원문 범위에 보존. 기존 고정 문법으로 조회하며 과거 추천 재조회 시 aspects만 실제 항목으로 보존.', ('aspects',), P),
    'policy_facts_lookup': Spec('명시적으로 인용한 정책명과 특정 공개 항목 조회', '일반 정책명 조회, 개인 자격 판단과 구분', '정책명 및 신청기간·방법·지원내용 등 실제 요청 항목을 원문에 보존. 기존 고정 문법의 공개 조회. 이전 대상은 인증 기록에서만 식별.', ('aspects',), Y),
    'product_lookup': Spec('특정 상품 또는 이전 추천 상품의 이름·현재 공개정보 조회', '과거 상담 근거 설명·개인 자격·가정 계산은 다른 목적', '명시 상품명과 명시 기관의 정확한 원문 표기. 지난번 추천한 적금의 이름/가입조건 재조회는 상품 조회이며 이전 추천은 참조 유형으로 표현. 공개 항목과 상품 유형만 추출, 금리 숫자 생성 금지.', TARGET, P),
    'product_search': Spec('개인화 없이 유형·조건에 맞는 공개 상품 목록 탐색', '개인 맞춤 추천 및 특정 이름 조회와 구분', '실제 명시 상품 종류, 기관, 공개 항목 및 목록 개수. targets는 허용하지 않음. 금리 선호·제외·정렬 요구는 원문 제약에 보존. 지원 범위를 넘는 대출을 다른 상품군으로 바꾸지 않는다.', LIST, P),
    'institution_products': Spec('지정 금융기관의 공개 상품 목록 조회', '특정 상품 사실 및 개인 맞춤 추천과 구분', '정확한 금융기관 원문 이름, 명시 상품 종류/항목/개수. 상품 이름을 기관 이름으로 만들지 않으며 미지정 기관 추정 금지.', LIST, P),
    'policy_lookup': Spec('특정 정책 또는 이전 추천 정책의 공개 정보 조회', '개인 자격·정책 추천·상담 근거 설명과 구분', '명시 정책명과 요청 공개 항목만. 기관명은 상품 기관 필드에 넣지 않는다. 이전 추천 대상은 과거 참조로 유지하고 이름 추정 금지.', ('targets', 'aspects'), Y),
    'policy_search': Spec('개인화 없이 주제에 맞는 공개 정책 목록 검색', '개인 지원 자격 탐색 및 특정 정책 조회와 구분', '지원 주제·대상·지역 등은 사용자 원문 제약으로 보존. 공개 항목과 명시 목록 개수만 추출. 임의 정책명 생성 금지.', POLICY_LIST, Y),
    'info_compare': Spec('명시 상품·정책 또는 이전 추천 대상의 공개 사실 비교', '실제 보유계약 유지·해지 및 개인 추천 전략과 구분', '비교 대상 각각의 정확한 명시 이름과 상품 기관, 실제 공개 항목. 과거 추천 대상을 현재 이름으로 추정하지 않으며 각 대상을 합치지 않는다. 개인 자격·금리 확정값 생성 금지.', TARGET, BOTH),
    'existing_contract_projection': Spec('기존 단일 계약의 약정 만기 수령액 또는 확인된 해지 정산 계산', '유지·해지 전략 비교 및 신규 상품 계산과 구분', '만기 모드의 기존 유형·약정 기간·금리·이자방식·원금/월납·납입시점·세율과 해지 모드의 확정 정산금·비용·환수금을 구분. 동적 scoped 모드에서 필요한 값만. 0원은 명시 근거 필요.'),
    'loan_prepayment_calculation': Spec('정해진 즉시 상환액을 적용한 기존 대출의 수치 결과 계산', '어떤 상환 전략을 선택할지 비교하는 loan_repayment와 구분', '현재 잔여 원금·금리·금리방식·남은 기간·상환 방식, 즉시 상환 원금·수수료·이후 기간을 분리. 원금만 남는 산술과 실제 일정 비교를 혼동하지 않는다. 기존 scoped 검증이 처리.'),
    'loan_capacity_calculation': Spec('가정 월 상환 예산으로 대출 원금 역산', '실제 은행 한도/승인·대출 추천과 구분', '월 상환 가능 예산, 명목 연금리, 기간, 상환방식·금리방식 및 명시 계산 상한 원금. 계산 상한을 실제 승인한도로 변환하지 않는다.'),
    'asset_projection': Spec('현재 자산·부채·현금흐름의 미래 전망', '현재 순자산 계산·단일 목표 역산 및 별도 거래 전략과 구분', '전망기간, 총/가용자산, 총부채, 월 실수령액·생활비·의무상환·기존 납입 및 추가 지출, 세전/세후와 다른 자산 가격 일정 가정 동의 구분. 미지원 이벤트는 기존 검증에서 차단.'),
    'savings_plan_comparison': Spec('둘 이상의 월 납입액·기간·저축 방식 대안 비교', '동일 납입 조건의 금리만 비교, 단일 원금 계산과 구분. 원금만 비교도 포함', 'A/B 각각 월 납입액·기간·금리, 공통 이자 방식/납입시점/세율을 분리. 원금만 비교라면 이자 입력 강요 금지. 대안별 수치를 서로 섞지 않는다.'),
    'housing_cost_comparison': Spec('월세 유지와 전세 전환의 주거비·현금 비교', '전세 부족액 산술, 단일 대출 자격과 구분', '공통 기간·가용현금, 월세 보증금/월세/기타 비환급 비용, 전세 보증금/기타 비용/부족분 가정 금리 구분. 보증금과 비용을 동일시하지 않는다. 추가 공개 조회의 분기 조건은 해당 원문 전체 범위로 선택.'),
    'multi_contract_reallocation': Spec('복수 기존 계약의 유지·해지 조합 및 운용안 비교', '단일 계약 변경, 여러 독립 저축 목표와 구분', '계약 A/B 각각 순수령액·순환급금·월 납입액, 운용안 A/B의 각각 유지/해지 결정, 공통 기간·계약 밖 가용현금·월예산 구분. 계약 별칭은 상품명이나 등록 ID가 아니다. 실제 변경 승인 금지.'),
}


def spec_for(tid):
    try:
        return SPECS[tid]
    except KeyError:
        raise ContractError('STRUCTURED_INPUT_SPEC_UNREGISTERED:' + str(tid)) from None


def selection_view(template):
    spec = spec_for(template.id)
    return {'id': template.id, 'use': spec.use, 'distinguish': spec.distinguish}


def _field_note(field, kind):
    if field.startswith(('basic_profile.', 'financial_profile.')):
        return '현재 사용자 진술/인증 Profile만 사용. 여기서 값을 생성하거나 저장하지 않는다.'
    if 'contract_name' in field:
        return '현재 사용자가 지칭한 계약의 이름/별칭. 등록 ID 또는 과거 추천 대상으로 추정하지 않는다.'
    if 'fee' in field or 'clawback' in field or 'cost' in field:
        return '비용의 부과 대상·시점·단위 구분. 미확인 비용은 0이 아니다.'
    if 'monthly' in field or 'monthly_' in field:
        return '월 기준; 일시금/전체 잔액/연 단위와 구분. 다른 대안의 월 금액을 승계하지 않는다.'
    if kind == 'months':
        return '개월 기준; 전체 계약기간·경과·잔여·비교기간을 구분.'
    if kind == 'rate':
        return '명목 연금리 % 등 해당 라벨 기준; 사용자 가정과 공시/약정 금리를 분리.'
    if kind == 'money':
        return '원 기준; 현재 잔액·누적 납입·목표·가용·일시금의 의미를 구분.'
    return '명시한 해당 조건만 사용; 모호한 값과 서로 다른 대안은 추측/합산 금지.'


def extraction_view(template, question, *, multiple):
    """Guidance loaded after ID lock; numeric and profile requirements are read-only context."""
    from agent.supervisor.context.requirements import requirements
    from agent.supervisor.planning.scoped_execution import SUPPORTED, registered_fields
    from agent.supervisor.planning.tasks.info_catalog import ASPECTS

    tid = template.id
    spec = spec_for(tid)
    # In a mixed question the scope is not yet selected, so do not derive
    # dynamic requiredness from unrelated amounts/words in another purpose.
    reqs = template.requirements if multiple else requirements(tid, question)
    choices = {key: list(f.choices) for key, f in registered_fields(tid)} if tid in SUPPORTED else {}
    rows = []
    for r in reqs:
        row = {'field': r.field, 'label': r.label, 'kind': r.kind, 'stage': r.stage,
               'source': r.source, 'required': r.required if not multiple else 'scope_dependent',
               'note': _field_note(r.field, r.kind)}
        if choices.get(r.field):
            row['choices'] = choices[r.field]
        rows.append(row)
    field_notes = {
        'targets': '사용자가 직접 쓴 완전한 상품/정책명. 조사·인용부호 제외; domain은 등록 종류, institution_name은 명시 상품 기관만. 계약 별칭·과거 순번·추정 이름 금지.',
        'product_types': '명시된 deposit(예금)/savings(적금)/loan(대출)만. 유형 미지정은 빈 배열.',
        'institution_name': '사용자가 직접 지정한 금융기관 원문 이름만. 미지정은 빈 문자열.',
        'aspects': '질문에서 실제 요구한 공개 항목의 등록 명칭만. 값이나 자격 판정은 생성 금지.',
        'requested_limit': '명시 목록 개수 1~3 또는 0(미지정). 금액/기간/순번과 구분.',
    }
    return {'template_id': tid, 'input_guidance': spec.input_guidance,
            'output_catalog_fields': {k: field_notes[k] for k in spec.fields},
            'catalog_domains': list(spec.domains),
            'allowed_aspects': sorted({a for d in spec.domains for a in ASPECTS[d]}) if 'aspects' in spec.fields else [],
            'existing_context_fields_not_model_outputs': rows,
            'optional_profile_reads_not_questions': list(template.reads),
            'context_rule': '위 context 필드는 원문 범위/제약 의미를 구분하기 위한 기존 수집 계약이다. 출력값을 만들지 않는다. 실제 필요성/출처/유효성은 범위 확정 후 기존 Profile/검증 알고리즘이 결정.'}


def extraction_model_view(template):
    """Only selected-template semantic output guidance; no duplicate Profile contract.

    Full extraction_view remains the documentation/inspection contract. Numeric
    requirements and Profile reads are resolved after scope binding, as before.
    Enum/domain/aspect bounds are already present in the strict output schema.
    """
    spec = spec_for(template.id)
    return {'template_id': template.id, 'input_guidance': spec.input_guidance,
            'output_catalog_fields': list(spec.fields)}
