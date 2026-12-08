"""Optional public catalogue snapshots, isolated from search/calculation contracts.

These are display-only source values, not new verified facts or eligibility rules.
No database I/O, LLM calls, arithmetic, or profile-dependent interpretation.
"""
from __future__ import annotations

from datetime import date, datetime
import json
from math import isfinite
from urllib.parse import quote, urlsplit

KEY = 'candidate_display_details'
HIT_KEY = '_display_snapshot'
SCHEMA = 'candidate_display.v1'
MAX_TEXT = 4000
MAX_OPTIONS = 80
MAX_BENEFITS = 20
MAX_LIST = 40
MAX_DETAILS_BYTES = 192_000

# Fields come from the existing ontology/property mapping, not arbitrary node props.
_PRODUCT = {
    'product_code': '기관 상품 코드', 'join_method': '가입 방법',
    'eligible_member': '가입 대상', 'additional_note': '기타 공시 사항',
}
_SAVINGS_DEPOSIT = {
    'join_restriction_code': '가입 제한 코드', 'special_condition': '우대조건',
    'min_subscription_amount_krw': '최소 가입금액', 'max_limit': '공시 최대 가입한도',
    'maturity_interest_note': '만기 이자 지급 조건',
}
_LOAN = {'loan_limit_raw': '대출한도 원문', 'early_repayment_fee': '중도상환수수료',
         'repayment_type': '상환 방식'}
_DISCLOSURE = {
    'disclosure_month': '공시월', 'disclosure_start_date': '공시 시작일',
    'disclosure_end_date': '공시 종료일', 'disclosure_end_date_status': '공시 종료일 상태',
    'collected_at': '수집일',
}
_POLICY = {
    'policy_description': '정책 설명', 'large_category': '대분류',
    'middle_category': '중분류', 'policy_keyword': '정책 키워드',
    'participation_target': '참여 대상', 'age_limit_flag': '연령 제한 코드',
    'min_age': '최소 연령(원천값)', 'max_age': '최대 연령(원천값)',
    'income_condition_code': '소득 조건 코드', 'income_condition_note': '소득 조건',
    'min_income': '최소 소득 기준(원천값)', 'max_income': '최대 소득 기준(원천값)',
    'job_code': '직업 조건 코드', 'school_code': '학력 조건 코드',
    'marital_status_code': '혼인 상태 코드', 'application_period_code': '신청 기간 코드',
    'application_period': '신청 기간', 'application_start_date': '신청 시작일',
    'application_end_date': '신청 종료일', 'application_method': '신청 방법',
    'submission_document': '제출 서류', 'screening_method': '심사 방법',
    'business_start_date': '사업 시작일', 'business_end_date': '사업 종료일',
    'business_period_note': '사업 기간', 'operating_institution': '운영기관',
    'supervising_institution': '주관·감독기관', 'application_url': '신청 URL',
    'reference_url_1': '참고 URL 1', 'reference_url_2': '참고 URL 2',
    'updated_at': '자료 수정일',
}
# Query these fields in the existing POLICY_DETAILS batch. Do not load embeddings.
POLICY_EXTRA_FIELDS = (
    'large_category', 'middle_category', 'policy_keyword', 'participation_target',
    'income_condition_code', 'min_income', 'max_income', 'job_code', 'school_code',
    'marital_status_code', 'submission_document', 'screening_method',
    'operating_institution', 'supervising_institution',
)
_RATE = {
    'term_months': '가입 기간', 'base_rate': '기본금리', 'max_rate': '최고금리',
    'min_rate': '최저금리', 'average_rate': '평균금리', 'rate_type': '금리·이자 유형',
    'rate_type_code': '금리 유형 코드', 'saving_type': '적립 방식',
    'saving_type_code': '적립 방식 코드', 'repayment_type': '상환 방식',
    'repayment_type_code': '상환 방식 코드', 'base_rate_basis': '기본금리 기준',
    'max_rate_basis': '최고금리 기준', 'min_rate_basis': '최저금리 기준',
    'average_rate_basis': '평균금리 기준', 'average_rate_status': '평균금리 공시 상태',
}
_BENEFIT = {
    'description': '지원 내용 원문', 'delivery_method': '지원 방식 코드',
    'condition': '추가 신청 조건 원문',
    'support_scale_limit_flag': '지원 규모 제한 코드',
    'support_arrival_sequence_flag': '선착순·순차 지원 코드',
    # The source mapping can mean support scale/count, not guaranteed KRW.
    'amount_krw': '지원 규모(원천값, 확정 지급액 아님)',
}
_UNITS = {'base_rate': '%/year', 'max_rate': '%/year', 'min_rate': '%/year',
          'average_rate': '%/year', 'term_months': 'month',
          'min_subscription_amount_krw': 'KRW', 'max_limit': 'KRW'}
_MISSING = {'', '-', '–', '—', '미기재', '미공시', '미제공', '정보없음', '자료없음', 'n/a', 'na', 'null', 'none'}
_UNKNOWN = {'미확인', '알수없음', '확인필요', '확인불가', '미정', 'unknown'}


def _obj(v):
    return v if isinstance(v, dict) else {}


def _id(v):
    return isinstance(v, str) and 0 < len(v) <= 512 and bool(v.strip()) and not any(ord(c) < 32 for c in v)


def _value(value):
    """JSON-only bounded values. Never coerce missing, invalid or numeric text to 0."""
    if value is None:
        return None, 'not_listed'
    if type(value) in (int, bool):
        return value, 'reported'
    if type(value) is float:
        return (value, 'reported') if isfinite(value) else (None, 'unknown')
    if isinstance(value, (date, datetime)):
        return value.isoformat(), 'reported'
    if isinstance(value, str):
        if value.__class__.__module__.startswith('neo4j'):
            value = str(value)
        normalized = ''.join(value.split()).casefold()
        if normalized in _MISSING:
            return None, 'not_listed'
        if normalized in _UNKNOWN:
            return value, 'unknown'
        return value[:MAX_TEXT], 'truncated' if len(value) > MAX_TEXT else 'reported'
    if isinstance(value, (list, tuple)):
        if not value:
            return None, 'not_listed'
        if any(not isinstance(v, str) for v in value):
            return None, 'unknown'
        cleaned = []; remaining = MAX_TEXT; clipped = len(value) > MAX_LIST
        for v in value[:MAX_LIST]:
            if not v.strip():
                continue
            if remaining <= 0:
                clipped = True; break
            clipped |= len(v) > remaining
            cleaned.append(v[:remaining]); remaining -= len(cleaned[-1])
        if not cleaned:
            return None, 'not_listed'
        return cleaned, 'truncated' if clipped else 'reported'
    # Neo4j DateTime is not a standard datetime.
    if type(value).__module__.startswith('neo4j.time') and type(value).__name__ in {'Date', 'DateTime'}:
        return str(value), 'reported'
    return None, 'unknown'


def _url(value):
    if not isinstance(value, str) or len(value) > 2048 or any(c.isspace() or ord(c) < 32 for c in value):
        return False
    try:
        u = urlsplit(value)
        return u.scheme in {'http', 'https'} and bool(u.hostname) and u.username is None and u.password is None
    except ValueError:
        return False


def _rows(values, fields, label, identifier):
    result = []
    for field, title in fields.items():
        value, status = _value(values.get(field))
        if field.endswith('_url') or field.startswith('reference_url_'):
            if value is not None and not _url(value):
                value, status = None, 'unknown'
        if field in _UNITS and value is not None and type(value) not in (int, float):
            # Raw numeric text is not a typed financial number.
            status = 'unknown'
        item = {'field': field, 'label': title, 'value': value, 'status': status}
        if field in _UNITS and type(value) in (int, float):
            item['unit'] = _UNITS[field]
        if value is not None:
            item['source_ref'] = f'neo4j:{label}:{quote(identifier, safe="")}#{field}'
        result.append(item)
    return result


def _product_fields(category):
    return {**_PRODUCT, **(_LOAN if category == 'loan' else _SAVINGS_DEPOSIT if category in {'deposit', 'savings'} else {})}


def capture_product_display(row, detail, selected_option_id):
    """Reuse PRODUCT_SCAN and PRODUCT_DETAILS. Only the selected disclosure is used."""
    pid = row.get('id'); category = row.get('kind'); disclosure = _obj(row.get('disclosure'))
    did = disclosure.get('disclosure_id'); p = _obj(detail.get('product'))
    if not (_id(pid) and _id(did) and _id(selected_option_id) and p):
        return None
    if p.get('product_id') not in (None, pid):
        return None
    options = row.get('options')
    if not isinstance(options, list):
        return None
    by_id = {}
    for option in options:
        o = _obj(option); oid = o.get('rate_option_id')
        if not _id(oid) or o.get('product_id') not in (None, pid) or o.get('disclosure_id') not in (None, did):
            continue
        if oid in by_id:
            # _catalog_rows normally rejects conflicting duplicate IDs already.
            return None
        by_id[oid] = o
    if selected_option_id not in by_id:
        return None
    def sort_key(oid):
        term = by_id[oid].get('term_months')
        return (type(term) not in (int, float) or not isfinite(term), term if type(term) in (int, float) and isfinite(term) else 0, oid)
    ids = sorted(by_id, key=sort_key)
    kept = ids[:MAX_OPTIONS]
    if selected_option_id not in kept:
        kept[-1] = selected_option_id
        kept.sort(key=sort_key)
    return {'schema_version': SCHEMA, 'domain': 'product', 'source_id': pid,
            'category': category, 'disclosure_id': did, 'selected_rate_option_id': selected_option_id,
            'fields': _rows(p, _product_fields(category), 'FinancialProduct', pid),
            'disclosure_fields': _rows(disclosure, _DISCLOSURE, 'ProductDisclosure', did),
            'all_rate_options': [{'rate_option_id': oid, 'disclosure_id': did,
                                  'fields': _rows(by_id[oid], _RATE, 'RateOption', oid)} for oid in kept],
            'option_count': len(by_id), 'options_omitted': len(by_id)-len(kept)}


def capture_policy_display(detail):
    pid = detail.get('id')
    if not _id(pid):
        return None
    # Only explicitly selected public properties from the same detail query.
    p = {**detail, **{k: v for k, v in _obj(detail.get('display_properties')).items() if k in POLICY_EXTRA_FIELDS}}
    benefits = []
    for row in detail.get('benefits') or []:
        b = _obj(_obj(row).get('benefit')); bid = b.get('benefit_id')
        if _id(bid):
            benefits.append({'benefit_id': bid, 'fields': _rows(b, _BENEFIT, 'Benefit', bid)})
    if len({b['benefit_id'] for b in benefits}) != len(benefits):
        # Never bind ambiguous duplicate relationship records.
        benefits = []
    return {'schema_version': SCHEMA, 'domain': 'policy', 'source_id': pid,
            'category': 'youth_policy', 'fields': _rows(p, _POLICY, 'YouthPolicy', pid),
            'benefits': benefits[:MAX_BENEFITS], 'benefits_omitted': max(0, len(benefits)-MAX_BENEFITS)}


def _validated_rows(rows, fields, label, identifier):
    """Reproject optional snapshot from allowlisted names and exact source identity."""
    if not isinstance(rows, list) or len(rows) > len(fields):
        return []
    accepted = []
    seen = set()
    for raw in rows:
        r = _obj(raw); field = r.get('field')
        if not isinstance(field, str) or field not in fields or field in seen:
            continue
        seen.add(field)
        fresh = _rows({field:r.get('value')}, {field:fields[field]}, label, identifier)[0]
        status = r.get('status')
        if not isinstance(status, str) or status not in {'reported','not_listed','unknown','truncated'}:
            continue
        if fresh.get('source_ref') != r.get('source_ref'):
            continue
        # A bounded string already clipped during capture must keep that marker.
        if status == 'truncated' and fresh['status'] == 'reported':
            fresh['status'] = 'truncated'
        elif status == 'unknown' and fresh['status'] in {'not_listed','reported'}:
            fresh['status'] = 'unknown'
        elif status != fresh['status']:
            continue
        accepted.append(fresh)
    return accepted


def public_display_details(snapshot, candidate):
    """Validate against the exact selected candidate; omit malformed extras only."""
    s = _obj(snapshot); c = _obj(candidate); attrs = _obj(c.get('key_attributes'))
    domain = 'product' if c.get('product_id') else 'policy' if c.get('policy_id') else c.get('domain')
    pid = c.get('product_id') or c.get('policy_id') or c.get('source_id')
    cat = c.get('product_type') or c.get('policy_category') or c.get('category')
    if (s.get('schema_version') != SCHEMA or domain not in ('product','policy') or not _id(pid)
            or s.get('domain') != domain or s.get('source_id') != pid or s.get('category') != cat):
        return None
    out = {'schema_version': SCHEMA, 'domain': domain, 'source_id': pid, 'category': cat,
           'basis': 'catalog_snapshot', 'usage': 'display_only'}
    if domain == 'product':
        selected = c.get('selected_rate_option_id'); did = c.get('disclosure_id')
        core = attrs.get('rate_options')
        # The core option remains authoritative, always exactly one.
        if not isinstance(core, list) or len(core) != 1 or not isinstance(core[0], dict):
            return None
        if selected is None: selected = core[0].get('rate_option_id')
        if did is None: did = core[0].get('disclosure_id')
        if (not _id(selected) or not _id(did) or selected != core[0].get('rate_option_id')
                or did != core[0].get('disclosure_id') or s.get('selected_rate_option_id') != selected
                or s.get('disclosure_id') != did):
            return None
        out.update(disclosure_id=did, selected_rate_option_id=selected,
                   fields=_validated_rows(s.get('fields'), _product_fields(cat), 'FinancialProduct', pid),
                   disclosure_fields=_validated_rows(s.get('disclosure_fields'), _DISCLOSURE, 'ProductDisclosure', did))
        options = s.get('all_rate_options')
        if not isinstance(options, list) or len(options) > MAX_OPTIONS:
            return None
        seen = set(); clean = []
        for option in options:
            o = _obj(option); oid = o.get('rate_option_id')
            if not _id(oid) or oid in seen or o.get('disclosure_id') != did:
                continue
            seen.add(oid)
            fields = _validated_rows(o.get('fields'), _RATE, 'RateOption', oid)
            if oid == selected:
                # Never display a different selected rate/term than the core.
                values = {f['field']: f['value'] for f in fields}
                if any(values.get(k) != _obj(core[0].get(k)).get('value')
                       for k in ('term_months','base_rate','max_rate','min_rate','average_rate')
                       if k in core[0]):
                    return None
            clean.append({'rate_option_id': oid, 'disclosure_id': did, 'selected_for_calculation': oid == selected, 'fields': fields})
        if not any(o['selected_for_calculation'] for o in clean):
            return None
        count = s.get('option_count')
        count = count if type(count) is int and len(clean) <= count <= 100000 else len(options)
        out.update(all_rate_options=clean, option_count=count, options_omitted=max(0, count-len(clean)))
    else:
        out['fields'] = _validated_rows(s.get('fields'), _POLICY, 'YouthPolicy', pid)
        known = {b.get('benefit_id') for b in (attrs.get('benefits') or []) if isinstance(b, dict) and _id(b.get('benefit_id'))}
        clean = []; seen = set()
        options = s.get('benefits')
        if isinstance(options, list) and len(options) <= MAX_BENEFITS:
            for benefit in options:
                b = _obj(benefit); bid = b.get('benefit_id')
                if not _id(bid) or bid not in known or bid in seen:
                    continue
                seen.add(bid)
                clean.append({'benefit_id':bid,'fields':_validated_rows(b.get('fields'), _BENEFIT, 'Benefit', bid)})
        omitted = s.get('benefits_omitted')
        out.update(benefits=clean, benefits_omitted=(omitted if type(omitted) is int and 0 <= omitted <= 100000 else 0))
    return _bounded_details(out)


def _bounded_details(out):
    # Avoid an unbounded API payload even if a catalogue contains long code lists.
    # Never remove the selected option; remove only optional alternatives/benefits.
    def size():
        return len(json.dumps(out, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf-8'))
    while size() > MAX_DETAILS_BYTES:
        rates = out.get('all_rate_options') or []
        alternatives = [i for i, o in enumerate(rates) if not o['selected_for_calculation']]
        if alternatives:
            rates.pop(alternatives[-1]); out['options_omitted'] += 1
        elif out.get('benefits'):
            out['benefits'].pop(); out['benefits_omitted'] += 1
        else:
            return None
    return out


def optional_display(function, *args):
    """Presentation must not change a core candidate's success/failure status."""
    try:
        return function(*args)
    except Exception as exc:
        import logging
        logging.getLogger(__name__).debug('Optional catalogue details omitted: %s', type(exc).__name__)
        return None


def without_display_details(upstream):
    """Keep the authoritative graph result intact; remove sidecar at dispatch."""
    result = {}
    for tid, out in upstream.items():
        data = _obj(_obj(out).get('data'))
        result[tid] = {**out, 'data': {k:v for k,v in data.items() if k != KEY}} if KEY in data else out
    return result


def candidate_details_for_card(out, ref, candidate, scenario_id):
    """Only the reviewed current output with the exact candidate/run/scenario."""
    out = _obj(out); ref = _obj(ref); c = _obj(candidate)
    if (out.get('status') != 'completed' or out.get('task_id') != ref.get('source_task_id')
            or out.get('run_id') != ref.get('source_run_id') or out.get('scenario_id') != scenario_id
            or not _id(ref.get('candidate_id')) or ref['candidate_id'] != c.get('candidate_id')):
        return None
    data = _obj(out.get('data'))
    matches = [x for x in data.get('candidates', []) if isinstance(x, dict) and x.get('candidate_id') == ref['candidate_id']]
    if len(matches) != 1 or matches[0] != c:
        return None
    return optional_display(public_display_details, _obj(data.get(KEY)).get(ref['candidate_id']), c)
