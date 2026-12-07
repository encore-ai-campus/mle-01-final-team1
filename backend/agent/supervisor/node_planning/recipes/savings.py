"""Financial node command recipes: savings."""

def recipe_saving_recommendation(b, tid, question, facts, v, term, h, amount, name, monthly, context, ctext):
    deposit=tid=='deposit_allocation' or (tid=='product_policy_combination' and '예금' in question and '적금' not in question)
    p=v('deposit_principal_krw') if deposit else amount;kind='deposit' if deposit else 'savings'
    obj=f'{kind} 후보 검색; 기간 {term if term is not None else "미확인"}개월, 금액 {p if p is not None else "미확인"}원. {context}'
    b.product('product_search',kind,term,objective=obj)
    principal_objective = ('예치 원금 및 사용자가 지정한 비상금 분리액을 계산. ' if deposit
                           else '사용자가 제시한 월 납입 예정액과 기간으로 총 납입 원금을 계산. ')
    b.fund('principal_check',principal_objective+obj+
           ' 이미 확보된 정보로 가능하면 납입/예치 여력도 검토하되, 요청되지 않은 소득·생활비·자산 확인 때문에 독립 원금 계산을 중단하지 말 것.'+
           (f' 비상금 {v("emergency_reserve_krw")}원은 예치하지 않음.' if deposit else ''))
    # Same documented assumption as the guided path and simple savings calculation:
    # month-end contribution unless the user stated otherwise, shown as an assumption.
    # Without it an unstated timing makes every candidate needs_input and costs a replan.
    timing='' if deposit else ' 납입 시점이 명시되지 않았으면 월말 납입으로 가정하고 가정임을 표시.'
    b.fund('candidate_calculation',f'배정된 단일 후보의 예상 세전·세후 만기금. {obj}{timing}',('product_search',),source='product_search')
    if tid=='product_policy_combination':
        b.policy('policy_search',question);b.checks+=['상품과 정책은 상호보완 요소이며 경쟁 시나리오 아님','정책 지원금을 적금 만기금에 자동 합산하지 않음']


def recipe_loan_eligibility(b, tid, question, facts, v, term, h, amount, name, monthly, context, ctext):
    b.product('loan_search','loan',objective=('전세자금대출만 검색; ' if '전세' in question else '')+'대출 종류·한도·소득 및 보증 자격 확인. 실제 승인 또는 개인 적용 금리 보장 금지.')
    if v('loan_amount_krw') is not None:b.fund('loan_need',f'필요 대출액 {v("loan_amount_krw")}원 검증. 금융기관 승인 한도와 구분.')
    b.checks+=['필요액과 승인 한도 분리','세전 연소득 및 보증조건 확인']


def recipe_policy_eligibility(b, tid, question, facts, v, term, h, amount, name, monthly, context, ctext):
    b.policy('policy_search',question);b.checks+=['검색 후 실제 정책별 사용자 확인 조건만 추가 질문','종료된 모집에 신청 가능하다고 단정 금지']


def recipe_maintain_and_add(b, tid, question, facts, v, term, h, amount, name, monthly, context, ctext):
    add=v('additional_monthly_krw');newterm=v('new_term_months')
    b.fund('existing_keep',f'{ctext} 기존 납입과 계약을 변경하지 않고 원금·잔여기간 계산. 금리 미확인이면 이자 조건부.')
    b.product('new_search','savings',newterm,objective=f'추가 월 {add}원만 사용; 기간 미지정이면 후보 기간별 표시. 기존 납입액 {monthly}원 재사용 금지.')
    b.fund('new_candidate',f'신규 후보만 월 {add}원으로 독립 계산. 기존 계약 유지. 만기 이후 재가입 자동 가정 금지.',('new_search',),source='new_search')
    b.checks+=['기존 해지 및 납입액 변경 금지','기존 원금과 신규 원금 분리']


