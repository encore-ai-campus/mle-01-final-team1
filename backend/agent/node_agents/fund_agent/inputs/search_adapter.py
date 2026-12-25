"""main 검색 Agent의 후보/사실 결과를 Fund 입력으로 연결한다. 원본은 변경하지 않는다."""
from __future__ import annotations
from copy import deepcopy
from datetime import date
from functools import lru_cache
import json
from pathlib import Path
import re

from agent.node_agents.search.contracts import rate_option_evidence_matches
from ..runtime.core import Blocked, decimal_number

RATE_FIELDS = ('base_rate', 'max_rate', 'min_rate', 'average_rate')
PRIVATE = {'holding_id': 'holdings', 'liability_id': 'liabilities', 'enrollment_id': 'policy_benefits'}


def upstream_items(request):
    upstream = request.get('upstream_results') or {}
    if not isinstance(upstream, dict):
        raise Blocked(['upstream_results'], '선행 결과 형식 오류', source='supervisor')
    for tid, out in upstream.items():
        if (not isinstance(out, dict) or out.get('task_id') != tid or out.get('status') != 'completed'
                or out.get('plan_revision') != request.get('plan_revision')
                or out.get('scenario_id') not in (None, request.get('scenario_id'))
                or not isinstance(out.get('run_id'), str) or not out['run_id']):
            raise Blocked(['upstream_results'], '선행 작업/실행/분기/리비전 불일치', source='supervisor')
        data = out.get('data')
        refs = out.get('evidence_refs')
        if not isinstance(data, dict) or not isinstance(refs, list) or any(not isinstance(r, str) for r in refs):
            raise Blocked(['upstream_results'], '선행 결과 데이터/근거 형식 오류', source='supervisor')
        yield tid, out, data, set(refs)


def metric(raw, field, unit, refs, *, required=True):
    """검색기의 {value,unit,evidence_ref,as_of}를 정확히 검사한 뒤 수치만 추출."""
    if raw is None and not required:
        return None, None
    if not isinstance(raw, dict) or raw.get('value') is None:
        raise Blocked([field], '검색 수치 또는 근거 누락', source='product')
    ref = raw.get('evidence_ref')
    if raw.get('unit') != unit or not isinstance(ref, str) or not ref or ref not in refs:
        raise Blocked([field], '검색 수치의 단위 또는 근거 불일치', source='product')
    value = raw['value']
    if type(value) not in (int, float):
        raise Blocked([field], '검색 수치 타입 오류', source='product')
    n = decimal_number(value)
    if n < 0 or (unit == '%/year' and n > 100):
        raise Blocked([field], '검색 수치 범위 오류', source='product')
    if unit in ('KRW', 'KRW/month', 'month'):
        if n != n.to_integral_value():
            raise Blocked([field], '정수 단위 수치 필요', source='product')
        value = int(n)
    if raw.get('as_of') is not None:
        try: date.fromisoformat(raw['as_of'])
        except (ValueError, TypeError): raise Blocked([field], '검색 기준일 오류', source='product') from None
    return value, ref


def normalize_product(entry, option_id, rate_basis):
    """선택된 공시 옵션만 정규화한다. 다른 옵션의 금리/기간을 섞지 않는다."""
    c = deepcopy(entry['candidate']); a = c.get('key_attributes') or {}
    if not isinstance(a, dict): raise Blocked(['key_attributes'], '상품 속성 형식 오류', source='product')
    options = a.get('rate_options')
    chosen = c.get('selected_rate_option_id')
    if not isinstance(chosen, str) or not chosen:
        raise Blocked(['selected_rate_option_id'], '검색 Agent가 선택한 금리 옵션 필요', source='product')
    if option_id is not None and option_id != chosen:
        raise Blocked(['rate_option_id'], '검색 Agent가 선택하지 않은 금리 옵션', source='product')
    if not isinstance(options, list) or len(options) != 1 or not isinstance(options[0], dict) or options[0].get('rate_option_id') != chosen:
        raise Blocked(['rate_options'], '선택된 단일 옵션 계약 불일치', source='product')
    o = options[0]
    if not c.get('disclosure_id') or c['disclosure_id'] != o.get('disclosure_id'):
        raise Blocked(['disclosure_id'], '상품과 금리 옵션 공시 ID 불일치', source='product')
    if c.get('availability') in ('expired','upcoming') or a.get('disclosure_status') in ('expired','upcoming'):
        raise Blocked(['availability'], '현재 가입할 수 없는 공시', source='product')
    refs = entry['candidate_evidence_refs']; field_refs = {}
    kind = c.get('product_type')
    bases = {'base_rate':'advertised_base_rate','max_rate':'advertised_max_rate'} if kind != 'loan' else {'min_rate':'advertised_range','max_rate':'advertised_range','average_rate':'average_new_loans'}
    if rate_basis not in bases:
        raise Blocked(['rate_basis'], '상품 유형과 금리 기준 불일치', source='product')
    if o.get(rate_basis+'_basis') != bases[rate_basis]:
        raise Blocked([rate_basis+'_basis'], '공시 금리 기준 미확인 또는 불일치', source='product')
    for f in (*RATE_FIELDS,'term_months'):
        if f == rate_basis or o.get(f) is not None:
            v, ref = metric(o.get(f), f, 'month' if f == 'term_months' else '%/year', refs)
            o[f] = v; field_refs[f] = [ref]
    for f, unit in [('min_subscription_amount_krw','KRW'),('monthly_limit_krw','KRW/month'),('principal_limit_krw','KRW'),('loan_limit_krw','KRW')]:
        if a.get(f) is not None:
            a[f], ref = metric(a[f], f, unit, refs); field_refs[f] = [ref]
    o['field_evidence_refs'] = field_refs
    o['evidence_refs'] = list(dict.fromkeys(r for values in field_refs.values() for r in values))
    c['key_attributes'] = a
    c['rate_options'] = [o]
    return {**entry,'candidate':c}


def fact_index(request):
    """사실 조회는 후보 한도와 별개. 계약 ID/스냅샷/출처를 보존한다."""
    result = {}
    for tid, out, data, refs in upstream_items(request):
        rows = data.get('facts', [])
        if not isinstance(rows,list) or len(rows)>30:
            raise Blocked(['facts'], '사실 조회 상한 또는 형식 오류', source='supervisor')
        for f in rows:
            if not isinstance(f,dict) or not isinstance(f.get('fact_id'),str) or not f['fact_id']:
                raise Blocked(['fact_id'], '사실 식별자 누락', source='supervisor')
            ref = f'{tid}/{out["run_id"]}/{f["fact_id"]}'
            if ref in result: raise Blocked(['fact_id'], '사실 식별자 중복', source='supervisor')
            result[ref] = {'fact':deepcopy(f),'source_task_id':tid,'source_run_id':out['run_id'],'evidence_refs':sorted(refs)}
    return result


def _mentions_product(institution, title, texts):
    if not institution or not title:
        return False
    title = r'\s*'.join(re.escape(part) for part in title.split())
    institution = r'\s*'.join(re.escape(part) for part in institution.split())
    product_name = re.compile(
        rf'(?<![\w]){institution}\s*(?:의\s*)?{title}'
        r'(?=$|[.,!?;:\n]|(?:에서는|에서|에는|으로|에|은|는|이|가|을|를|과|와)(?=\s|[.,!?;:]|$)'
        r'|\s+(?=\d|기간|기본금리|최고금리|가입|예치|월|매달|매월))',
        re.IGNORECASE,
    )
    return any(product_name.search(text) for text in texts)


def _mentions_unique_title(product_kind, product_id, title, texts):
    """A bare product name is enough when no other catalogue product shares it.

    Same-name products of different institutions ("정기적금") still need the
    institution, so the bare name can only point at the looked-up product.
    """
    if not title or not product_id:
        return False
    key = re.sub(r'\s+', '', title).casefold()
    products, _ = _maturity_catalog(product_kind)
    owners = {p.get('product_id') for p in products
              if isinstance(p.get('product_name'), str)
              and re.sub(r'\s+', '', p['product_name']).casefold() == key}
    if owners != {product_id}:
        return False
    pattern = r'\s*'.join(re.escape(part) for part in title.split())
    name = re.compile(
        rf'(?<![\w-]){pattern}'
        r'(?=$|[.,!?;:\n]|(?:에서는|에서|에는|으로|에|은|는|이|가|을|를|과|와|의)(?=\s|[.,!?;:]|$)'
        r'|\s+(?=\d|기간|기본금리|최고금리|가입|예치|월|매달|매월))',
        re.IGNORECASE,
    )
    return any(name.search(text) for text in texts)


def _maturity_rate_fields(query):
    prefers_max = bool(re.search(r'최고금리|최대금리', query))
    prefers_base = bool(re.search(r'기본금리|우대없이|우대빼고|우대제외', query))
    if prefers_max != prefers_base:
        return ('max_rate',) if prefers_max else ('base_rate',)
    return ('base_rate', 'max_rate')



def _maturity_query(texts):
    query = re.sub(r'\s+', '', ' '.join(texts)).casefold()
    if re.search(r'가입했|가입한|가입중|기존계약|이미납입|가입당시|내가가입|제가가입', query):
        return None
    return query


MATURITY_PRODUCT_FIELDS = ('product_id', 'institution_name', 'product_name', 'disclosure_month',
                           'disclosure_start_date', 'disclosure_end_date')
MATURITY_RATE_FIELDS = ('product_id', 'disclosure_month', 'term_months', 'base_rate', 'max_rate', 'rate_type')
# Built by scripts/build_catalog_indexes.py and shipped inside the backend image.
_MATURITY_INDEX = Path(__file__).resolve().parents[4] / 'config' / 'maturity_interest.json'


@lru_cache(maxsize=2)
def _maturity_catalog(product_kind):
    """A missing index is a build defect, never "no such product"."""
    source = json.loads(_MATURITY_INDEX.read_text(encoding='utf-8'))
    if source.get('schema_version') != 1:
        raise ValueError('MATURITY_INTEREST_INDEX_INVALID')
    rows = source[product_kind]
    return ([dict(zip(MATURITY_PRODUCT_FIELDS, row)) for row in rows['products']],
            [dict(zip(MATURITY_RATE_FIELDS, row)) for row in rows['rates']])


def snapshot_maturity_interest(texts, product_kind, term_months, annual_rate_pct, as_of):
    """Use the stored disclosure only for an explicitly quoted rate on one named product."""
    query = _maturity_query(texts)
    if (query is None or as_of is None
            or re.search(r'각각|비교|갈아타|해지|최신|현재금리|지금금리|오늘금리', query)):
        return None
    products, rates = _maturity_catalog(product_kind)
    versions = []
    for product in products:
        if not isinstance(product, dict):
            continue
        institution, title = product.get('institution_name'), product.get('product_name')
        if not all(isinstance(value, str) for value in (institution, title)):
            continue
        if not _mentions_product(institution, title, texts):
            continue
        month = product.get('disclosure_month')
        product_id = product.get('product_id')
        if (not isinstance(product_id, str) or not product_id
                or not isinstance(month, str) or not re.fullmatch(r'\d{4}(?:0[1-9]|1[0-2])', month)):
            return None
        try:
            starts = date.fromisoformat(product['disclosure_start_date'])
            ends = date.fromisoformat(product['disclosure_end_date']) if product.get('disclosure_end_date') else None
        except (KeyError, ValueError, TypeError):
            return None
        if starts <= as_of:
            versions.append((product_id, month, starts, ends))
    if len({product_id for product_id, _, _, _ in versions}) != 1:
        return None
    product_id, month, _, end = max(versions, key=lambda item: (item[1], item[2]))
    if end is not None and end < as_of:
        return None

    rate_fields = _maturity_rate_fields(query)
    methods = set()
    for option in rates:
        if (not isinstance(option, dict) or option.get('product_id') != product_id
                or option.get('disclosure_month') != month or option.get('term_months') != term_months):
            continue
        if any(type(option.get(field)) in (int, float)
               and decimal_number(option[field]) == annual_rate_pct for field in rate_fields):
            method = option.get('rate_type')
            if method not in ('단리', '복리'):
                return None
            methods.add(method)
    if len(methods) != 1:
        return None
    return ('simple' if methods == {'단리'} else 'compound'), {
        'field': 'interest_type',
        'source_kind': 'catalog_snapshot',
        'product_id': product_id,
        'disclosure_month': month,
        'term_months': term_months,
        'ref': f'data/processed/{product_kind}_rates.json',
        'warnings': [f'{month[:4]}년 {month[4:]}월 공시의 이자 방식과 입력 금리를 적용한 예상액입니다.'],
    }


def verified_maturity_interest(facts, texts, product_kind, term_months, annual_rate_pct):
    """Read an interest method only from matching options for one named product."""
    query = _maturity_query(texts)
    if query is None:
        return None
    product_namespace = 'fss:saving:' if product_kind == 'savings' else 'fss:deposit:'
    subjects = [
        entry for entry in facts.values()
        if entry['fact'].get('field') == 'rate_options'
        and isinstance(entry['fact'].get('entity_ref'), dict)
        and entry['fact']['entity_ref'].get('kind') == 'product_id'
    ]
    if len(subjects) != 1:
        return None
    entry = subjects[0]
    fact = entry['fact']
    product_id = fact['entity_ref'].get('id')
    if not all(isinstance(value, str) for value in (product_id, fact.get('target_name'), fact.get('institution_name'))):
        return None
    if (not product_id.startswith(product_namespace)
            or not (_mentions_product(fact['institution_name'], fact['target_name'], texts)
                    or _mentions_unique_title(product_kind, product_id, fact['target_name'], texts))
            or fact.get('source_kind') != 'catalog' or fact.get('status') != 'verified'
            or fact.get('evidence_ref') not in entry['evidence_refs']
            or not isinstance(fact.get('value'), list)):
        return None

    interested_rates = _maturity_rate_fields(query)

    matches = []
    for option in fact['value']:
        if not isinstance(option, dict):
            return None
        option_id = option.get('rate_option_id')
        if not isinstance(option_id, str) or not option_id.startswith(product_id + ':'):
            return None
        try:
            period, period_ref = metric(option.get('term_months'), 'term_months', 'month', entry['evidence_refs'])
            if period != term_months:
                continue
            for rate_basis in interested_rates:
                rate, rate_ref = metric(option.get(rate_basis), rate_basis, '%/year', entry['evidence_refs'], required=False)
                if rate is None or decimal_number(rate) != annual_rate_pct:
                    continue
                if (not rate_option_evidence_matches(period_ref, option_id, 'term_months')
                        or not rate_option_evidence_matches(rate_ref, option_id, rate_basis)):
                    return None
                matches.append((option_id, option.get('rate_type'), period_ref, rate_ref))
        except Blocked:
            return None
    methods = {row[1] for row in matches if isinstance(row[1], str)}
    if len(methods) != 1 or any(row[1] not in ('단리', '복리') for row in matches):
        return None
    method = 'simple' if methods == {'단리'} else 'compound'
    return method, {
        'field': 'interest_type', 'source_kind': 'catalog',
        'rate_option_ids': sorted({row[0] for row in matches}),
        'evidence_refs': sorted({fact['evidence_ref'], *(ref for row in matches for ref in row[2:])}),
    }


# 변환 가능한 사실 필드와 연산 입력의 의미 대응. 임의의 숫자 재사용은 금지한다.
FACT_TARGETS = {
    'annual_rate_pct': {'annual_rate_pct'}, 'principal_krw': {'principal_krw'},
    'balance_krw': {'principal_krw','balance_krw'}, 'original_principal_krw': {'original_principal_krw'},
    'monthly_contribution_krw': {'monthly_contribution_krw'},
    'monthly_payment_krw': {'monthly_payment_krw'}, 'min_subscription_amount_krw': {'min_subscription_amount_krw'},
    'repayment_method': {'repayment_method'}, 'rate_type': {'rate_kind','interest_type'},
    'maturity_date': {'target_date'}, 'opened_at': {'target_date'},
    'amount_krw': {'amount_krw'},
}


def resolve_fact(entry, key, request, facts):
    f = entry['fact']; entity=f.get('entity_ref'); field=f.get('field'); source=f.get('source_kind')
    if not isinstance(entity,dict) or not isinstance(entity.get('id'),str) or not entity['id']:
        raise Blocked(['entity_ref'], '사실 대상 누락', source='supervisor')
    kind=entity.get('kind'); domain='policy' if kind in ('policy_id','enrollment_id') else 'product'
    if key not in FACT_TARGETS.get(field,set()):
        raise Blocked([str(field)], '사실 필드와 계산 인자의 의미 불일치', source=domain)
    if f.get('status') not in ('verified','user_reported') or f.get('value') is None:
        raise Blocked([str(field)], '미확인 또는 충돌한 사실', source=domain)
    if any(x['fact'].get('entity_ref')==entity and x['fact'].get('field')==field and (x['fact'].get('status')=='conflicting' or (x['fact'].get('status') in ('verified','user_reported') and x['fact'].get('value')!=f['value'])) for x in facts.values()):
        raise Blocked([str(field)], '선행 작업 간 동일 사실 값 충돌', source=domain)
    view=request.get('profile_view') or {}; baseline=view.get('baseline_ref') or (view.get('holding_baseline') or {}).get('baseline_ref')
    if kind in PRIVATE:
        if source not in ('contract_snapshot','user_report'):
            raise Blocked([str(field)], '공개 공시를 개인 계약으로 사용할 수 없음', source=domain)
        records=(view.get('financial_profile') or {}).get(PRIVATE[kind]) or []
        if not any(isinstance(r,dict) and r.get(kind)==entity['id'] for r in records):
            raise Blocked(['entity_ref'], '현재 프로필에 없는 개인 계약', source='profile')
        if source=='contract_snapshot' and (not baseline or f.get('baseline_ref')!=baseline):
            raise Blocked(['baseline_ref'], '개인 계약 스냅샷 불일치', source='profile')
        if source=='user_report' and f.get('status')!='user_reported':
            raise Blocked([str(field)], '사용자 진술은 기관 검증값이 아님', source=domain)
    elif source not in ('catalog','policy_record') or field in ('annual_rate_pct','principal_krw','balance_krw','original_principal_krw','monthly_contribution_krw','monthly_payment_krw'):
        raise Blocked([str(field)], '공시 수치를 개인 계약값으로 사용할 수 없음', source=domain)
    ref=f.get('evidence_ref')
    if f.get('status')=='verified' and (not isinstance(ref,str) or ref not in entry['evidence_refs']):
        raise Blocked([str(field)], '검증 사실의 근거 참조 불일치', source=domain)
    value=f['value']
    if field.endswith('_krw') or field=='annual_rate_pct':
        unit='%/year' if field=='annual_rate_pct' else 'KRW'
        if f.get('unit')!=unit or type(value) not in (int,float) or (field.endswith('_krw') and type(value) is not int):
            raise Blocked([str(field)], '사실의 수치/단위 불일치', source=domain)
        n=decimal_number(value)
        if n<0 or (unit=='%/year' and n>100): raise Blocked([str(field)], '사실 수치 범위 오류', source=domain)
    elif field=='repayment_method':
        value={'bullet':'bullet','만기일시상환':'bullet','만기일시상환방식':'bullet','equal_payment':'equal_payment','원리금균등':'equal_payment','원리금균등상환':'equal_payment','equal_principal':'equal_principal','원금균등':'equal_principal','원금균등상환':'equal_principal'}.get(value)
        if value is None: raise Blocked([field], '상환 방식 상세 확인 필요', source=domain)
    elif field=='rate_type':
        value=({'fixed':'fixed','고정금리':'fixed','variable':'variable_assumed','변동금리':'variable_assumed'} if key=='rate_kind' else {'simple':'simple','단리':'simple','compound':'compound','복리':'compound'}).get(value)
        if value is None: raise Blocked([field], '금리/이자 유형 확인 필요', source=domain)
    elif field in ('maturity_date','opened_at'):
        try: date.fromisoformat(value)
        except (ValueError,TypeError): raise Blocked([field], '날짜 형식 오류', source=domain) from None
    return value, {'entity_ref':deepcopy(entity),'source_kind':source,'fact_status':f['status'],'source_task_id':entry['source_task_id'],'source_run_id':entry['source_run_id'],'evidence_refs':[ref] if ref else [],'value_kind':'assumed' if f['status']=='user_reported' else 'estimated','warnings':['사용자 진술 기반 계약값; 기관 검증값 아님'] if f['status']=='user_reported' else []}
