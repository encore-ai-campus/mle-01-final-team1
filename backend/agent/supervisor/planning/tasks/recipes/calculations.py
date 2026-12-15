"""Direct Fund task recipes for known values.

The Fund objective states the calculation purpose and its grounded inputs only.
Tool choice belongs to the Fund Agent; `calculation_contract.tool_hint` is a
preview/diagnostic manifest and is never sent to Fund as a command.
"""
from agent.supervisor.planning.tasks.calculation_catalog import CALCULATIONS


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
