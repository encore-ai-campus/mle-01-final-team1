"""Direct Fund task recipes for known values.

The Fund objective states the calculation purpose and its grounded inputs only.
Tool choice belongs to the Fund Agent; `calculation_contract.tool_hint` is a
preview/diagnostic manifest and is never sent to Fund as a command.
"""
from agent.supervisor.planning.tasks.calculation_catalog import CALCULATIONS
from agent.supervisor.planning.tasks.commands import target_rows, require_target_reference, facts_task
from agent.supervisor.context.continuity.session import has_prior_target_reference


def recipe_product_based_calculation(b, tid, question, facts, v, term, h, amount, name, monthly, context, ctext):
    targets = target_rows(facts, 'product')
    if not targets:
        require_target_reference(b, 'product')
        return
    amount_value = v('calculation_amount_krw')
    amount_text = f'{amount_value}원' if amount_value is not None else '미확인'
    term_text = f'{term}개월' if term is not None else '미확인'
    inputs = (f'계산 대상 금액 {amount_text}, 기간 {term_text}. '
              '미확인 금액/기간은 확정하지 않음.')
    from agent.supervisor.planning.tasks.command_policy import PRODUCT_CALCULATION_FIELDS
    for i, target in enumerate(targets, 1):
        upstream = facts_task(b, f'calculation_product_{i}', 'product', [target],
            '지정 상품의 실제 공시 금리 옵션·기간·가입/납입 조건 확인. '
            '기본/우대금리 및 이자방식을 구분하고 옵션 일치 확인. 사용자 요청: ' + question, fields=PRODUCT_CALCULATION_FIELDS)
        # facts-mode results are not recommendation fanout candidates.
        # Normal verified upstream result dependency is the existing contract.
        b.fund(f'product_calculation_{i}', inputs + ' 선행 조회의 해당 상품과 일치하는 옵션만 계산. '
               '확인된 이자방식, 세금, 납입시점과 한도 사용. 우대 미확인 시 조건부 비교 또는 판단 유보. '
               '과거 추천금리 또는 최고금리를 확정 적용하지 않음. '
               # The quoted request may also mention a policy; that is a separate
               # task. This one only has the product lookup upstream.
               '지정 상품의 만기·이자 계산만 수행. 정책 지원금·혜택은 합산하지 않고 정책 혜택 계산 도구도 호출하지 않음(정책은 별도 작업). '
               '사용자 요청: ' + question,
               (upstream,))
    b.checks += ['상품별 실제 옵션의 출처와 입력 조건 일치', '다른 상품의 금리/원금 혼용 금지']


def recipe_policy_benefit_projection(b, tid, question, facts, v, term, h, amount, name, monthly, context, ctext):
    policies = target_rows(facts, 'policy')
    products = target_rows(facts, 'product')
    status = v('target_reference_status')
    if not policies and (status in {'reference_required', 'ambiguous_prior_identity'} or has_prior_target_reference(question)):
        require_target_reference(b, 'policy')
        return
    deps = []
    if policies:
        deps.append(facts_task(b, 'benefit_policy', 'policy', policies,
                    '지정 정책의 지원금액, 지급시점, 자격, 중복수혜·환수 조건을 확인. 사용자 요청: ' + question))
    else:
        deps.append(b.policy('benefit_policy', question, objective=
                    '사용자가 명시한 목적의 정책 후보 및 실제 혜택·자격·지급 조건 확인. 사용자 요청: ' + question))
    for i, target in enumerate(products, 1):
        deps.append(facts_task(b, f'benefit_product_{i}', 'product', [target],
                    '지정 금융상품의 실제 옵션·가입 및 납입 조건 확인. 사용자 요청: ' + question))
    b.fund('benefit_projection', '선행 정책 근거(및 요청된 상품 근거)로 혜택 미수령/조건부 수령의 '
           '현금흐름 또는 목표 달성 효과를 분리 계산. 혜택 종류·기간·지급시점·세금과 중복 조건 확인. '
           '미확정 지원금은 확정소득 또는 상품 원금에 자동 합산하지 않음. 사용자 요청: ' + question,
           tuple(deps))
    b.checks += ['지원 자격과 수령 확정 구분', '지원금/매칭/이자보조 중복 계산 금지']


def recipe_calculation(b, tid, question, facts, v, term, h, amount, name, monthly, context, ctext):
    spec=CALCULATIONS[tid]
    kind=v('calculation_kind')
    deposit=kind in ('deposit','예금','일시납')
    maturity=tid in ('simple_calculation','fixed_rate_comparison') and kind
    tool=('calculate_deposit_maturity' if deposit else 'calculate_savings_maturity') if maturity else spec.tool
    purpose=(('예금' if deposit else '적금')+' 만기금 계산' if maturity else spec.title)
    required=[f.key for f in spec.fields if v(f.key) is None]
    b.extra['calculation_contract']={'tool_hint':tool,'bindings':dict(spec.bindings),'assumptions':spec.assumptions,'missing_fields':required,'search_required':False,'per_task':{}}
    b.checks.extend(['사용자가 지정한 숫자 또는 검증된 추가 답변만 사용','상품/정책 검색 호출 없음',spec.assumptions])
    def instr(fields):
        result=[]
        for f in spec.fields:
            if f.key not in fields:continue
            x=facts.get(f.key) or {};val=x.get('value');quote=x.get('quote')
            # The explicit quote makes numeric provenance visible to the existing Fund tool.
            ref=x.get('answer_ref')
            result.append(f'{f.label}({f.key})={val if val is not None else "미확인"}'+(f' [검증된 참조: {ref}]' if ref else f' [사용자 원문/답변: {quote}]' if quote and val is not None else ''))
        return '; '.join(result)
    def command(task_id,bindings):
        inputs={}
        for target,key in bindings:
            row=facts.get(key) or {}
            if row.get('answer_ref'):inputs[target]={'ref':row['answer_ref']}
            elif row.get('quote') and row.get('source')=='user_reported':inputs[target]={'quote':row['quote'],'value':row.get('value')}
            else:inputs[target]={'field':key,'status':'waiting' if row.get('value') is None else 'preview_value','value':row.get('value')}
        assumptions={}
        if tid in ('simple_calculation','fixed_rate_comparison'):
            assumptions={'interest_type':'simple','tax_rate_pct':None}
            if not deposit:assumptions['contribution_timing']='end'
        if tid=='loan_payment_calculation':assumptions={'rate_kind':'fixed','fees_krw':None}
        b.extra['calculation_contract']['per_task'][task_id]={'tool_hint':tool,'arguments_from':inputs,'assumptions':assumptions,'note':'계산 지시/입력 출처 매니페스트. 실제 실행은 기존 Fund 도구 검증을 사용.'}
    if tid=='fixed_rate_comparison':
        for sid,field in zip(b.require_branches('rate_a','rate_b'),('rate_a_pct','rate_b_pct')):
            # No cross-branch dependency and no other branch's rate in objective.
            command(sid+'_calculation',((('principal_krw' if deposit else 'monthly_contribution_krw'),'calculation_amount_krw'),('term_months','term_months'),('annual_rate_pct',field)))
            b.fund(sid+'_calculation',f'{purpose}. {instr({"calculation_kind","calculation_amount_krw","term_months",field})}. {spec.assumptions} 금리 비교에 필요한 결과만 반환.',sid=sid)
    else:
        bindings=spec.bindings if tid!='simple_calculation' else ((('principal_krw' if deposit else 'monthly_contribution_krw'),'calculation_amount_krw'),('term_months','term_months'),('annual_rate_pct','calculation_rate_pct'))
        command('calculation',bindings)
        b.fund('calculation',f'{purpose}. {instr({f.key for f in spec.fields})}. {spec.assumptions} 숫자 원문 quote 또는 검증된 extra_answers 참조만 사용. 상품 검색 없음.')
