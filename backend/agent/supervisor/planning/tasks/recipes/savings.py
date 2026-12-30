"""Financial node command recipes: savings."""

from agent.supervisor.planning.tasks.commands import target_rows, require_target_reference, facts_task
from agent.supervisor.planning.tasks.work_units import candidate_search, policy_search, projection
from agent.consultation.scope import SAVINGS_PRINCIPAL_OBJECTIVE, DEPOSIT_PRINCIPAL_OBJECTIVE, DEPOSIT_RESERVE_PRINCIPAL_OBJECTIVE


def recipe_saving_recommendation(b, tid, question, facts, v, term, h, amount, name, monthly, context, ctext):
    deposit=tid=='deposit_allocation' or (tid=='product_policy_combination' and '예금' in question and '적금' not in question)
    p=v('deposit_principal_krw') if deposit else amount;kind='deposit' if deposit else 'savings'
    obj=f'{kind} 후보 검색; 기간 {term if term is not None else "미확인"}개월, 금액 {p if p is not None else "미확인"}원. {context}'
    minimum = not deposit and (facts.get('term_months') or {}).get('minimum') is True
    if minimum:
        obj = f'최소 {term}개월 이상 적금 검색. 월 {p}원. 원금과 만기금은 각 후보의 실제 공시 기간으로 계산.'
    from agent.consultation.reference_budget import FIELD, budget_value
    quote = (facts.get(FIELD) or {}).get('quote')
    if not deposit and p is not None and budget_value('template:' + tid, FIELD, quote) == p:
        obj += ' 월 납입액은 사용자의 근사 예산을 기준으로 한 계산 가정이며 확정 약정액이 아님.'
    candidate_search(b,'product_search',kind,term=term,objective=obj,term_op='gte' if minimum else 'eq')
    principal_objective = ((DEPOSIT_PRINCIPAL_OBJECTIVE if v('emergency_reserve_krw') is None else DEPOSIT_RESERVE_PRINCIPAL_OBJECTIVE) if deposit
                           else SAVINGS_PRINCIPAL_OBJECTIVE)
    if not minimum:
        b.fund('principal_check',principal_objective+obj+
           ' 사용자가 정한 납입액을 그대로 쓰며, 요청되지 않은 소득·생활비 기반 여력 진단은 하지 않음.'+
           (f' 비상금 {v("emergency_reserve_krw")}원은 예치하지 않음.' if deposit and v('emergency_reserve_krw') is not None else ''))
    projection(b,'candidate_calculation',f'배정된 단일 후보의 예상 세전·세후 만기금. {obj}',deps=('product_search',),source='product_search')
    if tid=='product_policy_combination':
        policy_search(b,'policy_search',question);b.checks+=['상품과 정책은 상호보완 요소이며 경쟁 시나리오 아님','정책 지원금을 적금 만기금에 자동 합산하지 않음']


def recipe_savings_capacity_planning(b, tid, question, facts, v, term, h, amount, name, monthly, context, ctext):
    saved_capacity = v('financial_profile.reported_monthly_savings_capacity_krw')
    if type(saved_capacity) is int and saved_capacity > 0:
        upstream = b.fund(
            'savings_capacity',
            f'Use the authenticated saved monthly savings capacity {saved_capacity} KRW '
            'as the confirmed contribution for this recommendation. Do not recalculate '
            'it from living expenses or debt payments, and do not overwrite the profile value. '
            'Verify the available-assets context and the requested term before proceeding.'
        )
        if v('recommend_savings') is True:
            b.product(
                'capacity_product', 'savings', term,
                objective='Use the verified saved contribution and requested term to search savings products.',
                deps=(upstream,),
            )
        b.checks += [
            'Use authenticated saved savings capacity without recalculation',
            'Keep profile persistence and recommendation inputs separate',
        ]
        return
    upstream = b.fund('savings_capacity', '확인된 월 실수령액·필수 생활비·의무 부채상환액으로 '
                      '실제 월 여유자금과 비상 유동성을 검토하고 지속 가능한 납입 가능 범위를 산정. '
                      '미확인 지출/부채를 0원으로 가정하거나 여유자금 전액 납입을 강제하지 않음. '
                      '사용자 요청: ' + question)
    if v('recommend_savings') is True:
        b.product('capacity_product', 'savings', term, objective=
                  '선행 Fund의 확인된 가용 예산/납입 범위와 사용자 기간에 맞는 적금 후보 검색. '
                  '미확인 예산을 검색 조건으로 확정하지 않음. 사용자 요청: ' + question, deps=(upstream,))
    b.checks += ['저축 가능액 산정이 상품 추천보다 선행', '사용자가 정한 기존 의무 지출 보호']


def recipe_product_eligibility(b, tid, question, facts, v, term, h, amount, name, monthly, context, ctext):
    targets = target_rows(facts, 'product')
    if not targets:
        require_target_reference(b, 'product')
        return
    from agent.supervisor.planning.tasks.command_policy import PRODUCT_ELIGIBILITY_FIELDS
    from agent.supervisor.planning.tasks.info_catalog import ASPECTS
    from agent.supervisor.planning.tasks.command_policy import grounded_aspects
    asked = grounded_aspects(question, ASPECTS['product'])
    fields = tuple(dict.fromkeys((*PRODUCT_ELIGIBILITY_FIELDS, *(f for a in asked for f in ASPECTS['product'][a]))))
    facts_task(b, 'eligibility_product', 'product', targets,
                '지정 상품의 현재 공개 가입조건 조회 및 확인된 개인 조건과 대조. '
                '충족/불충족/확인 필요를 분리하고 개인 자격·가입을 보장하지 않음. '
                '실제 후보가 요구하는 정보만 추가 확인. 사용자 요청: ' + question, fields=fields)
    b.checks += ['특정 상품에 한정, 다른 후보 추천으로 대체 금지', '우대금리 조건과 가입 자격 구분']


def recipe_loan_eligibility(b, tid, question, facts, v, term, h, amount, name, monthly, context, ctext):
    deposit, own = v('jeonse_deposit_krw'), v('own_funds_krw')
    # Both components stated: the need is plain arithmetic (deposit - own funds)
    # for the Fund housing-gap tool, never an approved loan amount.
    gap = type(deposit) is int and type(own) is int
    need = v('loan_amount_krw')
    if gap and (facts.get('loan_amount_krw') or {}).get('source') == 'derived':
        basis = f'보증금-자기자금 단순 부족액 {need}원(대출 승인 한도 아님); '
    elif need is not None:
        basis = f'사용자가 확인한 필요액 {need}원; '
    else:
        basis = '필요 대출액 미확인: 일반 자격·조건만 검토하고 금액 추정 금지; '
    candidate_search(b,'loan_search','loan',objective=('전세자금대출만 검색; ' if '전세' in question else '')+basis+'대출 종류·한도·소득 및 보증 자격 확인. 실제 승인 또는 개인 적용 금리 보장 금지.')
    if gap:
        b.fund('loan_need', f'전세보증금 부족액 산술 계산: 전세보증금 {deposit}원 - 투입할 자기자금 {own}원'
               + (f' = 필요 자금 {need}원' if need is not None else '')
               + '. 단순 차액이며 금융기관 대출 한도·승인 가능액이 아님. 수수료·보증 심사 미반영.')
    elif need is not None:
        b.fund('loan_need',f'필요 대출액 {need}원 검증. 금융기관 승인 한도와 구분.')
    b.checks+=['필요액과 승인 한도 분리','세전 연소득 및 보증조건 확인']


def recipe_policy_eligibility(b, tid, question, facts, v, term, h, amount, name, monthly, context, ctext):
    policy_search(b,'policy_search',question);b.checks+=['검색 후 실제 정책별 사용자 확인 조건만 추가 질문','종료된 모집에 신청 가능하다고 단정 금지']


def recipe_maintain_and_add(b, tid, question, facts, v, term, h, amount, name, monthly, context, ctext):
    add=v('additional_monthly_krw');newterm=v('new_term_months')
    b.fund('existing_keep',f'{ctext} 기존 납입과 계약을 변경하지 않고 원금·잔여기간 계산. 금리 미확인이면 이자 조건부.')
    b.product('new_search','savings',newterm,objective=f'추가 월 {add}원만 사용; 기간 미지정이면 후보 기간별 표시. 기존 납입액 {monthly}원 재사용 금지.')
    b.fund('new_candidate',f'신규 후보만 월 {add}원으로 독립 계산. 기존 계약 유지. 만기 이후 재가입 자동 가정 금지.',('new_search',),source='new_search')
    b.checks+=['기존 해지 및 납입액 변경 금지','기존 원금과 신규 원금 분리']


