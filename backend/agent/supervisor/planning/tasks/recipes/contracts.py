"""Compile native strategy compositions with shared task work units."""
from agent.consultation.amounts import written
from agent.supervisor.planning.scenarios.composition import compile_core
from agent.supervisor.planning.tasks.registry import REGISTRY
from agent.supervisor.planning.tasks.work_units import candidate_search, contract_terms, policy_search, projection


def recipe_contract_switch(b, tid, question, facts, v, term, h, amount, name, monthly, context, ctext):
    def emit(step, sid, deps):
        kind, task_id = step.template_id, step.task_id
        if kind == 'contract_keep_projection':
            return projection(b, task_id, f'{ctext} 동일 {h}개월 시점 자산가치; 만기 이후 현금 보유 가정 명시; 과세 기준 동일.', sid=sid)
        if kind == 'contract_terms_lookup':
            return contract_terms(b, task_id, name, sid=sid)
        if kind == 'policy_candidate_search':
            return policy_search(b, task_id, question, limit=1, sid=sid)
        if kind == 'deposit_candidate_search':
            return candidate_search(b, task_id, 'deposit', term=h, limit=1, sid=sid,
                objective='해지 환급금 재예치 후보 1개. 실제 가입 한도 검증; 해지환급금은 신규 정액적립식에 일시납 금지.')
        if kind == 'savings_candidate_search':
            return candidate_search(b, task_id, 'savings', term=h, limit=1, sid=sid,
                objective=f'향후 월 {monthly}원 신규 적금 후보 1개; 해지환급금과 분리.')
        if kind == 'contract_switch_projection':
            if tid == 'policy_switch':
                objective = f'{ctext} 해지 환급액, 정책 자격 및 중복 제한·기여금 손실을 분리 검증.'
            else:
                extra = ' 및 미래 납입 적금 만기금' if tid == 'contract_switch' else ''
                objective = (f'{ctext} 기존 해지 환급액과 재예치 만기금{extra} 계산. 동일 {h}개월·동일 과세·동일 미래 납입. '
                             '실제 해지율 미확인 시 가정으로 명시 또는 손익분기점/판단 유보.')
            return projection(b, task_id, objective, deps=deps, sid=sid)
        raise ValueError('UNKNOWN_CONTRACT_WORK_UNIT')

    compile_core(b, tid, contract_name=name, emit=emit)
    b.checks += ['시나리오별 독립 실행 및 동일 비교 시점/총투입금/과세 기준', '기존 약정금리를 중도해지율로 사용하지 않음',
                 '공시 해지율의 산식·적용 구간 불명확 시 확정 수령액 금지']


def recipe_loan_repayment(b, tid, question, facts, v, term, h, amount, name, monthly, context, ctext):
    labels = {branch['id']: branch['label'] for branch in b.scenarios}
    # Labelled and with units: a branch reads its shared inputs only from here.
    confirmed = [f'{r.label} {written(r.kind, v(r.field))}' for r in REGISTRY[tid].requirements
                 if r.source == 'user' and v(r.field) is not None]
    basis = ' 확인된 상담 입력: ' + ', '.join(confirmed) + '. 미확인 약정·수수료·기간은 임의 확정하지 않음.'

    def emit(step, sid, deps):
        kind, task_id = step.template_id, step.task_id
        if kind == 'contract_terms_lookup':
            return contract_terms(b, task_id, name, sid=sid, loan=True)
        if kind == 'loan_candidate_search':
            return candidate_search(b, task_id, 'loan', limit=1, sid=sid, objective='대환 자격 및 실효 금리·수수료 검증')
        if kind in ('savings_candidate_search', 'deposit_candidate_search'):
            return candidate_search(b, task_id, kind.split('_', 1)[0], term=h, limit=1, sid=sid)
        if kind == 'branch_financial_projection':
            return projection(b, task_id, f'{labels[sid]}; {context} 잔여원금·이율·수수료·현금흐름 및 비교시점 확인.' + basis, deps=deps, sid=sid)
        raise ValueError('UNKNOWN_FINANCIAL_WORK_UNIT')

    compile_core(b, tid, contract_name=name, emit=emit)
    b.checks += ['같은 비교 기준으로 순자산 또는 비용 비교', '기존 계약의 실제 해지·상환 조건 확인']
