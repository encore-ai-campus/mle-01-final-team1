"""공통 AgentInput의 프로필과 구조화된 검색 후보를 연산용 입력으로 변환한다.
상품명이나 자연어 금리/한도/지원 내용을 임의로 숫자로 추정하지 않는다.
"""
from __future__ import annotations
from copy import deepcopy
from typing import Any
from ..runtime.core import Blocked, decimal_number
from ..tools.deposits import DepositInput, SavingsInput
from ..tools.loans import LoanInput
from ..tools.benefits import BenefitInput
from .search_adapter import upstream_items, normalize_product
from agent.node_agents.search.catalog_conditions import catalog_records, rate_caveat

# Documented calculation defaults (Supervisor guide: savings are month-end fixed
# installments; v36 guided path: monthly compounding when the disclosure has no
# period). The LLM path applies only the timing default, when the user did not state
# it, and always reports it as an assumption. The guided path uses both constants.
DEFAULT_CONTRIBUTION_TIMING = 'end'
DEFAULT_COMPOUNDS_PER_YEAR = 12


def get_path(obj: Any, path: str) -> Any:
    for key in path.split('.'):
        if isinstance(obj,dict) and key in obj: obj=obj[key]
        elif isinstance(obj,list) and key.isdecimal() and int(key)<len(obj): obj=obj[int(key)]
        else: raise Blocked([path],'필드가 제공되지 않았습니다.')
    if obj is None: raise Blocked([path],'필드가 null입니다.')
    return deepcopy(obj)


def profile_fields(request: dict) -> dict:
    f=deepcopy((request.get('profile_view') or {}).get('financial_profile') or {})
    # 대표값은 상세 목록으로 덮어쓰지 않는다. 확인된 전체 보유 내역만 합산.
    view=request.get('profile_view') or {}
    if view.get('holdings_complete') is True and isinstance(f.get('holdings'),list):
        by_id={}; contributions=[]
        for h in f['holdings']:
            if not isinstance(h,dict) or not h.get('holding_id'):
                raise Blocked(['financial_profile.holdings'],'보유상품 식별자 누락',source='profile')
            hid=h['holding_id']
            if hid in by_id and by_id[hid]!=h:
                raise Blocked(['financial_profile.holdings'],'중복 계약 값 충돌',source='profile')
            by_id[hid]=h
        for h in by_id.values():
            if h.get('status')!='active':
                if h.get('status') not in ('closed','matured'): raise Blocked(['financial_profile.holdings.status'],'보유 상태 미확인',source='profile')
                continue
            if h.get('product_type')=='deposit': continue
            x=h.get('monthly_contribution_krw')
            if type(x) is not int or x<0:
                raise Blocked(['financial_profile.holdings.monthly_contribution_krw'],'활성 보유상품 납입액 확인 필요',source='profile')
            contributions.append(x)
        f['existing_monthly_contribution_krw']=sum(contributions)
    return f


def candidate_index(request: dict) -> dict[str,dict]:
    """현재 Dispatcher가 전달한 완료 선행 결과만 읽는다. 식별자 조합으로 후보를 격리."""
    index={}
    for task_id, result, data, refs in upstream_items(request):
        candidates=data.get('candidates',[])
        if not isinstance(candidates,list) or len(candidates)>3: raise Blocked(['upstream_results.data.candidates'],'검색 작업별 후보 상한 또는 형식 오류')
        for c in candidates:
            if not isinstance(c,dict) or not isinstance(c.get('candidate_id'),str) or not c['candidate_id']:
                raise Blocked(['candidate_id'],'후보 ID 누락')
            ref=f'{task_id}/{result["run_id"]}/{c["candidate_id"]}'
            if ref in index: raise Blocked(['candidate_id'],'후보 ID 중복')
            current='search_meta' in data or 'selected_rate_option_id' in c or 'availability' in c and 'evidence_refs' in c
            candidate_refs=c.get('evidence_refs',[])
            issue=None
            if current and (not isinstance(candidate_refs,list) or not candidate_refs or any(not isinstance(r,str) or r not in refs for r in candidate_refs)):
                issue='후보와 선행 결과의 근거 불일치'
            index[ref]={'candidate':deepcopy(c),'source_task_id':task_id,'source_run_id':result['run_id'],
                        'evidence_refs':sorted(refs),'candidate_evidence_refs':candidate_refs if isinstance(candidate_refs,list) else [],
                        'current_search':current,'issue':issue}
    return index


def _required(row:dict,key:str,source='product'):
    if row.get(key) is None: raise Blocked([key],f'{key} 확인 필요',source=source)
    return row[key]


def _option(entry:dict, option_id:str|None):
    c=entry['candidate']; attributes=c.get('key_attributes') or {}
    options=c.get('rate_options',attributes.get('rate_options'))
    if not isinstance(options,list) or not options: raise Blocked(['rate_options'],'구조화된 금리 옵션이 필요합니다.',source='product')
    if option_id is None and len(options)==1: option_id=options[0].get('rate_option_id')
    matches=[o for o in options if isinstance(o,dict) and o.get('rate_option_id')==option_id and option_id]
    if len(matches)!=1: raise Blocked(['rate_option_id'],'정확히 하나의 금리 옵션을 선택해야 합니다.',source='product')
    return c,attributes,matches[0]


def candidate_terms(entry:dict,*,kind:str,rate_option_id:str|None=None,rate_basis:str='base_rate',**inputs) -> tuple[dict,dict]:
    """동일 상품·공시·금리 옵션의 수치만 결합한다. inputs는 사용자/프로필 기반 계산 조건이다."""
    if entry.get('issue'): raise Blocked(['evidence_refs'],entry['issue'],source='product')
    catalog = catalog_records(entry['candidate'])
    preferential_caveat = rate_caveat(entry['candidate']) if catalog is not None else True
    if entry.get('current_search'):
        entry=normalize_product(entry,rate_option_id,rate_basis)
    c,a,o=_option(entry,rate_option_id)
    source_month=c.get('disclosure_month',a.get('disclosure_month'))
    if source_month and o.get('disclosure_month') and source_month!=o['disclosure_month']:
        raise Blocked(['disclosure_month'],'후보 공시와 금리 옵션의 공시월 불일치',source='product')
    if any(row.get('record_status')=='ended' or row.get('disclosure_end_status')=='ended' or row.get('disclosure_end_date_status')=='ended' for row in (c,a,o)):
        raise Blocked(['record_status'],'종료된 공시/상품: 신규 가입 가정에 적용할 수 없습니다.',source='product')
    product_type=c.get('product_type',c.get('product_type_code',a.get('product_type_code')))
    types={'deposit':{'deposit'},'savings':{'saving','savings','installment_savings'},'loan':{'loan','rent','jeonse_loan','rent_loan','credit_loan','mortgage','mortgage_loan'}}
    if kind not in types or product_type not in types[kind]: raise Blocked(['product_type'],'상품 유형과 계산 도구 불일치',source='product')
    if (c.get('eligibility') or {}).get('status')=='ineligible': raise Blocked(['eligibility.status'],'가입 부적격 후보',source='product')
    allowed={'deposit':{'base_rate','max_rate'},'savings':{'base_rate','max_rate'},'loan':{'min_rate','max_rate','average_rate'}}[kind]
    if rate_basis not in allowed: raise Blocked(['rate_basis'],'상품 유형과 금리 기준 불일치',source='product')
    # 명시적 결측 상태가 있는 숫자를 재사용하지 않는다.
    if o.get(rate_basis+'_status') not in (None,'present','verified'):
        raise Blocked([rate_basis], '금리 결측/미검증 상태',source='product')
    rate=decimal_number(_required(o,rate_basis))
    if kind=='loan' and o.get('min_rate') is not None and o.get('max_rate') is not None and decimal_number(o['min_rate'])>decimal_number(o['max_rate']):
        raise Blocked(['min_rate','max_rate'],'최저·최고금리 역전',source='product')
    if kind!='loan' and o.get('base_rate') is not None and o.get('max_rate') is not None and decimal_number(o['base_rate'])>decimal_number(o['max_rate']):
        raise Blocked(['base_rate','max_rate'],'기본·최고금리 역전',source='product')
    notes=['공시 금리 기준 예상 계산; 실제 계약금리 아님'] if catalog is not None else ['공시 예측값이며 실제 가입/대출 실행 금리 아님; 최신 공시/가입 가능 여부는 검색 Agent에서 확인 필요']
    assumptions=[]
    if rate_basis=='max_rate' and kind!='loan' and preferential_caveat: notes.append('우대 최고금리 충족을 전제로 한 조건부 계산')
    if rate_basis=='average_rate': notes.append('과거 신규 취급 평균금리 가정; 개별 적용금리 아님')
    if (c.get('eligibility') or {}).get('status')!='eligible': notes.append('기재된 가입 조건 일부 미확인' if catalog is not None else '가입 자격 미확인')
    # 외부에서 금리나 이자 유형을 덮어쓸 수 없다.
    allowed_inputs={'deposit':{'principal_krw','tax_rate_pct','compounds_per_year','term_months'},'savings':{'monthly_contribution_krw','tax_rate_pct','compounds_per_year','contribution_timing','term_months'},'loan':{'principal_krw','term_months','fees_krw'}}[kind]
    if set(inputs)-allowed_inputs: raise Blocked(['candidate_terms'],'상품 금리/옵션을 외부 인자로 덮어쓸 수 없습니다.')
    if kind in ('deposit','savings'):
        # The user's term may be restated; it must equal the option's term (the option governs).
        requested_term=inputs.pop('term_months',None)
        if requested_term is not None and requested_term!=o.get('term_months'):
            raise Blocked(['term_months'],'금리 옵션 기간과 요청 기간 불일치',source='product')
        interest={'단리':'simple','S':'simple','simple':'simple','복리':'compound','M':'compound','compound':'compound'}.get(o.get('rate_type',o.get('rate_type_code')))
        if interest is None: raise Blocked(['rate_type'],'단리/복리 구분 필요',source='product')
        saving_type=o.get('saving_type',o.get('saving_type_code'))
        fixed_installment=saving_type in ('정액적립식','S','fixed','fixed_installment')
        if kind=='savings' and not fixed_installment:
            if saving_type not in ('자유적립식','F','free','free_installment'):
                raise Blocked(['saving_type'],'적립 방식(정액/자유) 확인 필요',source='product')
            # A free-installment product has no fixed schedule of its own; the user's
            # monthly amount (required below) is the schedule. Shown as an assumption.
            assumptions.append('자유적립식: 매월 같은 금액을 납입한다고 가정')
        term=_required(o,'term_months')
        cp=o.get('compounds_per_year')
        if cp is not None:
            if inputs.get('compounds_per_year') not in (None,cp): raise Blocked(['compounds_per_year'],'공시 복리 주기와 입력 충돌')
            inputs['compounds_per_year']=cp
        elif interest=='compound':
            # Not disclosed: the documented default (monthly) is used and shown as an
            # assumption, like the payment timing; the user cannot supply it either.
            inputs.setdefault('compounds_per_year',DEFAULT_COMPOUNDS_PER_YEAR)
            if inputs['compounds_per_year'] is None:inputs['compounds_per_year']=DEFAULT_COMPOUNDS_PER_YEAR
            assumptions.append(f'공시에 복리 주기가 없어 연 {inputs["compounds_per_year"]}회(월복리) 가정')
        if inputs.get('tax_rate_pct') is not None:
            assumptions.append(f'개인 과세 조건 미확인: 세율 {inputs["tax_rate_pct"]}% 가정')
        if kind=='savings':
            # Documented default (month-end) unless the user stated the timing.
            inputs.setdefault('contribution_timing',DEFAULT_CONTRIBUTION_TIMING)
            assumptions.append(('정액 적립 및 ' if fixed_installment else '')+('월초' if inputs['contribution_timing']=='beginning' else '월말')+' 납입 가정')
        amount_field='principal_krw' if kind=='deposit' else 'monthly_contribution_krw'
        amount=_required(inputs,amount_field,'input')
        minimum=c.get('min_subscription_amount_krw',a.get('min_subscription_amount_krw'))
        if kind=='deposit' and minimum is not None and amount<minimum: raise Blocked([amount_field],'최소 가입금액 미달',source='product')
        limit=c.get('monthly_limit_krw',a.get('monthly_limit_krw')) if kind=='savings' else c.get('principal_limit_krw',a.get('principal_limit_krw'))
        limit_field='monthly_limit_krw' if kind=='savings' else 'principal_limit_krw'
        limit_record=next((r for r in catalog or [] if r['field']==limit_field),{})
        if limit is None:
            if limit_record.get('status') not in ('not_listed','no_limit'):
                notes.append('납입/예치 한도의 적용 단위 미확인; 한도 충족 확정 불가')
        elif amount>limit: raise Blocked([amount_field],'확인된 납입/예치 한도 초과',source='product')
        values={**inputs,'annual_rate_pct':rate,'term_months':term,'interest_type':interest}
        model=DepositInput if kind=='deposit' else SavingsInput
    else:
        method={'만기일시상환방식':'bullet','만기일시상환':'bullet','bullet':'bullet','원리금균등':'equal_payment','원리금균등상환':'equal_payment','원리금균등상환방식':'equal_payment','equal_payment':'equal_payment','원금균등':'equal_principal','원금균등상환':'equal_principal','원금균등상환방식':'equal_principal','equal_principal':'equal_principal'}.get(o.get('repayment_type'))
        if method is None: raise Blocked(['repayment_type'],'분할상환만으로 원금균등/원리금균등을 판정할 수 없습니다.',source='product')
        rate_kind={'고정금리':'fixed','fixed':'fixed','변동금리':'variable_assumed','variable':'variable_assumed'}.get(o.get('rate_type'))
        if rate_kind is None: raise Blocked(['rate_type'],'고정/변동금리 구분 필요',source='product')
        term=o.get('term_months')
        if term is not None:
            if inputs.get('term_months') not in (None,term): raise Blocked(['term_months'],'금리 옵션 기간과 요청 기간 불일치',source='product')
            inputs['term_months']=term
        if c.get('loan_limit_krw',a.get('loan_limit_krw')) is not None:
            if _required(inputs,'principal_krw','input')>c.get('loan_limit_krw',a.get('loan_limit_krw')): raise Blocked(['principal_krw'],'확인된 대출 한도 초과',source='product')
        else: notes.append('개인별 대출 가능 한도 미확인')
        values={**inputs,'annual_rate_pct':rate,'repayment_method':method,'rate_kind':rate_kind};model=LoanInput
    effect_ids=o.get('included_effect_ids',[])
    if not isinstance(effect_ids,list) or any(not isinstance(e,str) or not e for e in effect_ids):
        raise Blocked(['included_effect_ids'],'금리에 포함된 혜택 ID 형식 오류',source='product')
    refs=o.get('evidence_refs') or []
    field_refs=o.get('field_evidence_refs') or {}
    fr=field_refs.get(rate_basis,[])
    if isinstance(fr,str):fr=[fr]
    refs=list(dict.fromkeys([*refs,*fr]))
    if not refs: notes.append('금리 속성별 근거 참조 미제공')
    return model.model_validate(values).model_dump(), {'product_id':c.get('product_id'), 'rate_option_id':o['rate_option_id'],
        'disclosure_month':o.get('disclosure_month',c.get('disclosure_month',a.get('disclosure_month'))),'disclosure_id':o.get('disclosure_id'),'rate_basis':rate_basis,
        'source_task_id':entry['source_task_id'],'source_run_id':entry['source_run_id'],'candidate_id':c['candidate_id'],
        'evidence_refs':refs,'included_effect_ids':effect_ids,'warnings':[*notes,*assumptions],'calculation_assumptions':assumptions,'value_kind':'assumed' if assumptions or kind=='loan' or rate_basis=='max_rate' or (entry.get('current_search') and (c.get('availability')!='active' or (c.get('eligibility') or {}).get('status')!='eligible')) else 'planned'}


INTEREST_TYPES = {'단리':'simple','S':'simple','simple':'simple','복리':'compound','M':'compound','compound':'compound'}
FACT_PRODUCT_NAMESPACES = {'savings':'fss:saving:','deposit':'fss:deposit:'}


def fact_option_terms(entry:dict,*,kind:str,rate_option_id:str|None=None,**inputs) -> tuple[dict,dict]:
    """One option of a verified catalogue `rate_options` fact (a facts lookup of a named
    product), bound like candidate_terms: the option's disclosed base rate, term and
    interest method, plus the user's amount/term/timing. The rate cannot be overridden.
    """
    from agent.node_agents.search.contracts import rate_option_evidence_matches
    from .search_adapter import metric
    f=entry['fact']; entity=f.get('entity_ref') if isinstance(f.get('entity_ref'),dict) else {}
    product_id=entity.get('id') if entity.get('kind')=='product_id' else None
    namespace=FACT_PRODUCT_NAMESPACES.get(kind)
    if (f.get('field')!='rate_options' or f.get('source_kind')!='catalog' or f.get('status')!='verified'
            or namespace is None or not isinstance(product_id,str) or not product_id.startswith(namespace)
            or not isinstance(f.get('evidence_ref'),str) or f['evidence_ref'] not in entry['evidence_refs']
            or not isinstance(f.get('value'),list)):
        raise Blocked(['rate_options'],'검증된 단일 상품 금리 옵션 사실이 필요합니다.',source='product')
    matches=[o for o in f['value'] if isinstance(o,dict) and o.get('rate_option_id')==rate_option_id]
    if not isinstance(rate_option_id,str) or not rate_option_id.startswith(product_id+':') or len(matches)!=1:
        raise Blocked(['rate_option_id'],'정확히 하나의 금리 옵션을 선택해야 합니다.',source='product')
    o=matches[0]; disclosure=o.get('disclosure_id')
    if (not isinstance(disclosure,str) or not rate_option_id.startswith(disclosure+':')
            or disclosure.rpartition(':')[0]!=product_id):
        raise Blocked(['disclosure_id'],'상품과 금리 옵션 공시 ID 불일치',source='product')
    if o.get('base_rate_status') not in (None,'present','verified') or o.get('base_rate_basis') not in (None,'advertised_base_rate'):
        raise Blocked(['base_rate'],'금리 결측/미검증 상태',source='product')
    refs=entry['evidence_refs']
    term,term_ref=metric(o.get('term_months'),'term_months','month',refs)
    rate,rate_ref=metric(o.get('base_rate'),'base_rate','%/year',refs)
    if not (rate_option_evidence_matches(term_ref,rate_option_id,'term_months')
            and rate_option_evidence_matches(rate_ref,rate_option_id,'base_rate')):
        raise Blocked(['rate_options'],'금리 옵션 근거 불일치',source='product')
    allowed={'deposit':{'principal_krw','term_months'},'savings':{'monthly_contribution_krw','term_months','contribution_timing'}}[kind]
    if set(inputs)-allowed: raise Blocked(['fact_option_terms'],'상품 금리/옵션을 외부 인자로 덮어쓸 수 없습니다.')
    requested_term=inputs.pop('term_months',None)
    if requested_term is not None and requested_term!=term:
        raise Blocked(['term_months'],'금리 옵션 기간과 요청 기간 불일치',source='product')
    interest=INTEREST_TYPES.get(o.get('rate_type',o.get('rate_type_code')))
    if interest is None: raise Blocked(['rate_type'],'단리/복리 구분 필요',source='product')
    assumptions=[]
    if kind=='savings':
        saving_type=o.get('saving_type',o.get('saving_type_code'))
        fixed_installment=saving_type in ('정액적립식','S','fixed','fixed_installment')
        if not fixed_installment:
            if saving_type not in ('자유적립식','F','free','free_installment'):
                raise Blocked(['saving_type'],'적립 방식(정액/자유) 확인 필요',source='product')
            assumptions.append('자유적립식: 매월 같은 금액을 납입한다고 가정')
    if interest=='compound':
        inputs['compounds_per_year']=DEFAULT_COMPOUNDS_PER_YEAR
        assumptions.append(f'공시에 복리 주기가 없어 연 {DEFAULT_COMPOUNDS_PER_YEAR}회(월복리) 가정')
    if kind=='savings':
        if inputs.get('contribution_timing') is None:inputs['contribution_timing']=DEFAULT_CONTRIBUTION_TIMING
        assumptions.append(('정액 적립 및 ' if fixed_installment else '')+('월초' if inputs['contribution_timing']=='beginning' else '월말')+' 납입 가정')
    amount_field='principal_krw' if kind=='deposit' else 'monthly_contribution_krw'
    _required(inputs,amount_field,'input')
    values={**inputs,'annual_rate_pct':decimal_number(rate),'term_months':term,'interest_type':interest}
    model=DepositInput if kind=='deposit' else SavingsInput
    notes=['공시 기본금리 기준 예상 계산; 우대금리·실제 계약금리 미반영']
    return model.model_validate(values).model_dump(), {
        'entity_ref':deepcopy(entity),'source_kind':'catalog','fact_status':'verified','product_id':product_id,
        'rate_option_id':rate_option_id,'disclosure_id':disclosure,'rate_basis':'base_rate',
        'source_task_id':entry['source_task_id'],'source_run_id':entry['source_run_id'],
        'evidence_refs':list(dict.fromkeys([f['evidence_ref'],term_ref,rate_ref])),
        'warnings':[*notes,*assumptions],'calculation_assumptions':assumptions,
        'value_kind':'assumed' if assumptions else 'planned'}


def candidate_benefit(entry:dict,benefit_id:str)->tuple[dict,dict]:
    """Policy Agent가 구조화한 지급 조건만 받는다. description/카드 포인트를 현금으로 파싱하지 않는다."""
    if entry.get('issue'): raise Blocked(['evidence_refs'],entry['issue'],source='policy')
    c=entry['candidate']; a=c.get('key_attributes') or {}; rows=c.get('benefits',a.get('benefits'))
    if entry.get('current_search') and (c.get('availability') in ('expired','upcoming') or (c.get('eligibility') or {}).get('status')=='ineligible'):
        raise Blocked(['eligibility.status'],'신청 불가 또는 부적격 정책',source='policy')
    if not isinstance(rows,list): raise Blocked(['benefits'],'정책 지급 정보 구조화 필요',source='policy')
    matches=[b for b in rows if isinstance(b,dict) and b.get('benefit_id')==benefit_id]
    if len(matches)!=1: raise Blocked(['benefit_id'],'혜택 참조가 유일하지 않습니다.',source='policy')
    b=matches[0]; normalized={k:v for k,v in b.items() if k in BenefitInput.model_fields}
    if entry.get('current_search'):
        # 현재 policy 검색기는 description 및 일부 조건부 매칭 금액까지만 제공한다.
        # 최대액/적립액을 실제 현금 지급으로 승격하지 않는다.
        ref=b.get('evidence_ref')
        if ref not in entry['candidate_evidence_refs']:
            raise Blocked(['benefits.evidence_ref'],'정책 혜택 근거 불일치',source='policy')
        if b.get('benefit_type')=='matching_contribution' and ('amount_krw' not in normalized or b.get('amount_kind')=='conditional'):
            raise Blocked(['benefits.required_contribution_krw','benefits.payment_timing','benefits.duration_months','benefits.delivery_type','benefits.status'], '매칭 납입 조건·지급 시점·기간·수단·자격 확인 필요; 공시 매칭액은 지급 확정액이 아닙니다.',source='policy')
        if b.get('amount_kind') in ('maximum','range','conditional'):
            raise Blocked(['benefits.amount_krw','benefits.status'],'최대/범위/조건부 혜택은 확정 지급액이 아님',source='policy')
        normalized['evidence_refs']=[ref]
        if c.get('availability')!='active' or (c.get('eligibility') or {}).get('status')!='eligible':
            normalized['status']='needs_check'
        elif normalized.get('status')=='confirmed' and (b.get('payment_confirmed') is not True or catalog_records(c) is not None):
            # A catalogue-level qualification is never a verified personal payment.
            normalized['status']='assumed'

    # 자격 확인만으로 입금이 확정된 것은 아니다. 정책 후보는 지급확정 자료 없으면 가정만 허용.
    if (c.get('eligibility') or {}).get('status')=='ineligible': normalized['status']='ineligible'
    elif (c.get('eligibility') or {}).get('status')!='eligible' and normalized.get('status')=='confirmed': normalized['status']='needs_check'
    elif normalized.get('status')=='confirmed' and b.get('payment_confirmed') is not True: normalized['status']='assumed'
    try: validated=BenefitInput.model_validate(normalized)
    except Exception as exc: raise Blocked(['benefits.amount_krw','benefits.frequency','benefits.start_month','benefits.payment_count','benefits.delivery_type','benefits.status','benefits.effect_id'],'정책 금액·지급 시기·수단·자격·중복 식별자 구조화 필요',source='policy') from exc
    return validated.model_dump(),{'policy_id':c.get('policy_id'),'benefit_id':benefit_id,'candidate_id':c['candidate_id'],'source_task_id':entry['source_task_id'],'source_run_id':entry['source_run_id'],'evidence_refs':validated.evidence_refs}
