"""v3 coverage additions: typed standalone calculation modes.

Only scalar single-scope Fund tasks can be emitted here. These are request
contracts, not implementations of financial formulas or execution results.
"""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    kind: str = 'money'
    choices: tuple[str, ...] = ()


F = Field
RATE_KIND = F('rate_kind', '금리 방식(고정/변동 가정)', 'text', ('fixed', 'variable_assumed'))
METHOD = F('repayment_method', '상환 방식', 'text', ('equal_payment', 'equal_principal', 'bullet'))
TERM = F('term_months', '잔여 또는 계산 기간(개월)', 'months')
RATE = F('annual_rate_pct', '명목 연이율(%)', 'rate')
PRINCIPAL = F('principal_krw', '현재 잔여 원금')

# Numeric values come only from validated consultation rows. A missing cost is
# not zero. A rate kind or repayment method is not guessed.
MODES = {
    'existing_contract_projection': (
        'calculate_early_termination',
        (F('principal_krw', '해지 대상 납입 원금'), F('confirmed_refund_krw', '비용 차감 전 확정 해지 정산금'),
         F('fees_krw', '별도 해지 수수료'), F('clawback_krw', '별도 환수금')),
        '확정 정산금에서 별도 수수료와 환수금을 차감. 실제 금융기관 정산 또는 해지 실행을 보장하지 않음.'),
    'loan_prepayment_calculation': (
        'calculate_early_repayment',
        (PRINCIPAL, RATE, TERM, METHOD, RATE_KIND, F('prepayment_krw', '즉시 상환할 원금'),
         F('prepayment_fee_krw', '중도상환 수수료'), F('after_term_months', '조기상환 후 잔여 기간', 'months')),
        '현재 잔여 원금과 확인된 상환 방식의 조기상환 전후 일정·비용 계산. 실제 약정 변경 없음.'),
    'loan_capacity_calculation': (
        'solve_loan_capacity',
        (F('monthly_payment_budget_krw', '월 상환 가능 예산'), RATE, TERM, METHOD, RATE_KIND,
         F('principal_limit_krw', '명시한 계산 상한 원금')),
        '명시한 계산 상한 및 월 상환 예산 안에서 보수적 대출 원금을 역산. 금융기관 승인·DSR·실제 상품 추천 아님.'),
    'asset_projection': (
        'project_future_assets',
        (F('horizon_months', '전망 기간', 'months'), F('total_assets_krw', '현재 총자산'),
         F('available_assets_krw', '현재 가용자산'), F('total_debt_krw', '현재 총부채'),
         F('monthly_net_income_krw', '월 실수령액'), F('monthly_living_expenses_krw', '월 생활비'),
         F('monthly_debt_payment_krw', '월 의무상환액'), F('existing_monthly_contribution_krw', '기존 월 납입액'),
         F('amount_basis', '세전 또는 세후 기준', 'text', ('gross', 'net')),
         F('assume_other_assets_constant', '다른 자산 가격 일정 가정 동의', 'text', ('true',))),
        '검증된 단일 현금흐름의 자산 전망. 다른 자산 가격 일정 가정; 신규 거래·이자·지원금은 추가하지 않음.'),
}
STRATEGY_CANDIDATES = {
    'savings_plan_comparison': ('납입액·기간·저축 방식 대안 비교', ('plan_a', 'plan_b'), 'simple_calculation'),
    'housing_cost_comparison': ('월세 유지와 전세 전환 비용 비교', ('rent', 'jeonse'), 'asset_projection'),
    'multi_contract_reallocation': ('복수 계약 운용안 비교', ('allocation_a', 'allocation_b'), 'asset_projection'),
}
DESCRIPTIONS = {
    'existing_contract_projection': ('기존 단일 계약 유지 수령액 또는 해지 정산. 실행 가능 모드는 확인된 해지 정산금 계산.', '새 상품 만기 계산이나 유지와 전환의 비교가 아님.'),
    'loan_prepayment_calculation': ('기존 대출 단독 조기상환 후 이자·잔액·비용 계산.', '대출 상환과 저축의 대안 비교 또는 단순 신규 대출 월 상환액이 아님.'),
    'loan_capacity_calculation': ('사용자 지정 금리·기간·월상환 예산·계산 상한의 대출 원금 역산.', '실제 금융기관 한도 또는 승인 자격 검색 아님.'),
    'asset_projection': ('사용자가 명시한 현재 자산·부채·월 현금흐름의 미래 전망.', '현재 순자산 계산이나 단일 저축 목표 역산과 구분.'),
}


def mode_supported(tid, question):
    if tid == 'existing_contract_projection':
        return '해지' in question and not re.search(r'비교|갈아타|유지.*해지|해지.*유지', question)
    if tid == 'loan_prepayment_calculation':
        # Balance-only arithmetic has no independently verified Fund binding.
        return not re.search(r'잔액만|원금만|얼마\s*남(?:아|는지|을까)|남은\s*원금만', question)
    if tid == 'asset_projection':
        # Existing typed events/debt schedules are not yet passed by this
        # scalar recipe. Do not silently ignore an explicitly requested event.
        return not re.search(r'이사|해지|갈아타|대환|신규|추가\s*(?:가입|대출|저축)|지원금|보조금|금리|복리|수익률|투자|일회성|일시\s*지출|목돈\s*지출|상여금|보너스|월급\s*인상|소득\s*변동', question)
    return True


ENUM_ALIASES = {
    '원리금균등': 'equal_payment', '원리금균등상환': 'equal_payment',
    '원금균등': 'equal_principal', '원금균등상환': 'equal_principal',
    '만기일시': 'bullet', '만기일시상환': 'bullet',
    '고정': 'fixed', '고정금리': 'fixed', '변동가정': 'variable_assumed', '변동금리가정': 'variable_assumed',
    '세전': 'gross', '세후': 'net', '동의': 'true', '예': 'true', '네': 'true', 'True': 'true',
}


def validated_inputs(tid, facts):
    _, fields, _ = MODES[tid]
    result = {}
    for f in fields:
        row = facts.get(f.key)
        if not isinstance(row, dict) or row.get('value') is None:
            raise ValueError('COVERAGE_MISSING_FIELD:' + f.key)
        v = row['value']
        if f.choices:
            v = ENUM_ALIASES.get(v, v) if isinstance(v, str) else v
            if f.key == 'assume_other_assets_constant' and v is True:
                v = 'true'
            if v not in f.choices:
                raise ValueError('COVERAGE_INVALID_ENUM:' + f.key)
        elif f.kind == 'rate':
            if type(v) not in (int, float) or not 0 <= v <= 100:
                raise ValueError('COVERAGE_INVALID_RATE:' + f.key)
        elif f.kind == 'months':
            if type(v) is not int or not 1 <= v <= 600:
                raise ValueError('COVERAGE_INVALID_PERIOD:' + f.key)
        elif type(v) is not int or v < 0:
            raise ValueError('COVERAGE_INVALID_MONEY:' + f.key)
        result[f.key] = v
    if tid == 'existing_contract_projection' and result['confirmed_refund_krw'] < result['fees_krw'] + result['clawback_krw']:
        raise ValueError('COVERAGE_SETTLEMENT_BASIS_CONFLICT')
    if tid == 'loan_prepayment_calculation' and not (0 < result['prepayment_krw'] <= result['principal_krw'] and result['after_term_months'] <= result['term_months']):
        raise ValueError('COVERAGE_PREPAYMENT_BOUNDS')
    if tid == 'asset_projection' and (result['total_debt_krw'] or result['monthly_debt_payment_krw'] or result['available_assets_krw'] > result['total_assets_krw']):
        raise ValueError('COVERAGE_ASSET_SCOPE_UNSUPPORTED')
    return result


def recipe(b, tid, question, facts, v, term, h, amount, name, monthly, context, ctext):
    tool, fields, purpose = MODES[tid]
    try:
        if not mode_supported(tid, question):
            raise ValueError('COVERAGE_MODE_NOT_VERIFIED')
        data = validated_inputs(tid, facts)
    except ValueError as exc:
        b.extra['execution_blocker'] = str(exc)
        b.checks.append('확인된 단일 범위의 필수 입력이 모두 충족되어야 발행 가능.')
        return
    values = '; '.join(f'{f.label}({f.key})={data[f.key]}' + ('원' if f.kind == 'money' else '개월' if f.kind == 'months' else '%' if f.kind == 'rate' else '') for f in fields)
    b.fund(tid, f'{purpose} {values}. 검증된 consultation/extra_answers 또는 사용자 원문 근거로만 {tool}에 해당하는 연산을 수행. 수치나 미입력 값을 추정하지 않음.')
    b.extra['coverage_mode'] = tool
    b.checks.append('정산·상환·전망 입력의 단위, 범위, 출처 및 가정을 Fund에서 재검증.')


def scenario_preview(b, tid, question, facts, v, term, h, amount, name, monthly, context, ctext):
    b.extra['execution_blocker'] = 'SCENARIO_AMOUNT_BINDING_NOT_VERIFIED'
    b.extra['branch_template_ids'] = {}
    _, _, leaf = STRATEGY_CANDIDATES[tid]
    for branch in b.scenarios:
        sid = branch['id']
        b.fund(sid + '_preview', '미실행 명세: 분기별 확인된 입력 및 비교 기준이 필요함.', sid=sid)
        b.extra['branch_template_ids'][sid] = [leaf]
