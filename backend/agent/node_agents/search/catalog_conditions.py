"""Canonical condition semantics from a successful public-catalog detail read.

Absence in an optional catalog field permits consultation, not a claim that the
institution has no other requirements. Missing detail, explicit uncertainty,
conflicts and required numeric inputs are never treated as absence. No I/O.
"""
from __future__ import annotations

from copy import deepcopy
import re
import unicodedata

KEY = 'catalog_conditions'
SCHEMA = 'catalog_conditions.v1'
SCOPE = 'catalog_record'

FIELDS = {
    'eligible_member': ('eligibility', '가입 대상'),
    'join_restriction_code': ('eligibility', '가입 제한 분류'),
    'special_condition': ('preferential_rate', '우대 및 특별 조건'),
    'additional_note': ('note', '기타 공시 사항'),
    'principal_limit_krw': ('amount_limit', '예치 한도'),
    'monthly_limit_krw': ('amount_limit', '월 납입한도'),
    'income_condition_note': ('eligibility', '소득 조건'),
    'age_limit_flag': ('eligibility', '연령 조건'),
    'region_codes': ('applicability', '지역 범위'),
    'policy_description': ('note', '정책 내용'),
}
STATES = {'not_listed', 'no_restriction', 'no_preferential_condition', 'no_limit',
          'disclosed', 'unknown', 'ambiguous'}
NEGATIVE = {'not_listed', 'no_restriction', 'no_preferential_condition', 'no_limit'}
NOT_LISTED = {'', '-', '–', '—', '미기재', '미공시', '미제공', '정보없음',
              '기재없음', '자료없음', 'n/a', 'na', 'null', 'none'}
UNKNOWN = {'미확인', '알수없음', '확인필요', '추가확인필요', '확인불가', '미정', 'unknown'}
NO_MEMBER = {'없음', '해당없음', '제한없음', '가입제한없음', '가입대상제한없음',
             '가입대상제한없다', '누구나', '누구나가입가능', '가입제한없습니다',
             '제한없습니다', '별도가입제한없음', '가입대상누구나', '가입조건없음'}
NO_PREFERENCE = {'없음', '해당없음', '우대조건없음', '우대금리없음', '우대사항없음',
                 '별도우대조건없음', '우대없음', '특별조건없음', '조건없음', '미적용',
                 '별도우대사항없음'}
NO_INCOME = {'없음', '해당없음', '제한없음', '소득제한없음', '소득조건없음',
             '소득무관', '소득기준없음', '소득요건없음', '소득과무관', '소득에관계없음',
             '별도소득조건없음'}
NO_LIMIT = {
    'principal_limit_krw': {'가입한도없음', '예치한도없음', '최대가입금액제한없음',
                            '최대예치금액제한없음', '가입금액제한없음', '예치금액제한없음'},
    'monthly_limit_krw': {'월납입한도없음', '월적립한도없음', '월납입금액제한없음',
                          '월납입금액한도없음', '월저축한도없음', '월불입한도없음', '월가입한도없음'},
}
LIMIT_WORDS = {
    'principal_limit_krw': ('가입한도', '예치한도', '최대가입금액', '최대예치금액', '가입금액제한', '예치금액제한', '가입상한', '예치상한', '가입최대', '예치최대'),
    'monthly_limit_krw': ('월납입한도', '월적립한도', '월납입금액', '월저축한도', '월불입한도', '월최대', '납입상한', '적립상한', '월한도',
                          '월가입한도', '월가입금액한도', '가입한도월', '가입금액한도월'),
}


def _obj(v):
    return v if isinstance(v, dict) else {}


def _rows(v):
    return v if isinstance(v, list) else []


def _norm(v):
    if not isinstance(v, str):
        return ''
    return re.sub(r'[\s.。:：]+', '', unicodedata.normalize('NFKC', v)).casefold()


def _record(field, status, ref=None, **extra):
    scope, label = FIELDS[field]
    return {'field': field, 'scope': scope, 'label': label, 'status': status,
            **({'evidence_ref': ref} if isinstance(ref, str) and ref else {}), **extra}


def _text_record(field, raw, ref, negatives=(), negative_status='no_restriction'):
    if raw is None or isinstance(raw, str) and _norm(raw) in NOT_LISTED:
        return _record(field, 'not_listed', ref)
    if not isinstance(raw, str) or _norm(raw) in UNKNOWN or len(raw) >= 2400:
        return _record(field, 'unknown', ref)
    if _norm(raw) in negatives:
        return _record(field, negative_status, ref)
    return _record(field, 'disclosed', ref)


def _positive_age(v):
    return type(v) is int and 0 < v <= 120


_POLICY_AGE_TEXT = re.compile(
    r'(?:만\s*)?[1-9][0-9]?(?:\s*세)?\s*[~∼～–-]\s*(?:만\s*)?[1-9][0-9]?\s*세'
    r'|(?:만\s*)?[1-9][0-9]?\s*세\s*(?:이하|이상|미만|초과)'
)
_POLICY_INCOME_TEXT = re.compile(
    r'중위\s*소득|(?:소득|연봉)\s*(?:기준|요건|구간)|(?:부부\s*합산|본인|가구)\s*소득'
)


def _policy_benefit_lines(attrs):
    for benefit in _rows(attrs.get('benefits')):
        if not isinstance(benefit, dict):
            continue
        raw = benefit.get('description')
        ref = benefit.get('evidence_ref')
        if not isinstance(raw, str) or len(raw) >= 2400 or not isinstance(ref, str):
            continue
        for line in raw.splitlines():
            excerpt = line.strip()
            if 0 < len(excerpt) <= 360:
                yield excerpt, ref


def _policy_condition_source(hit, pattern):
    refs = set(_rows(hit.get('evidence_refs')))
    matches = [(excerpt, ref) for excerpt, ref in _policy_benefit_lines(hit['key_attributes'])
               if ref in refs and pattern.search(excerpt)]
    return matches[0] if matches else (None, None)


def capture_catalog_conditions(hit, record, *, detail_loaded, ref_for_field):
    """Call only at the mapper boundary, after normal evidence_refs are created.

    `ref_for_field` uses the original record property/evidence mapping. A missing
    property is represented by not_listed, not by an invented evidence reference.
    Preview rows and failed/missing details intentionally get no assessment.
    """
    if not detail_loaded or not isinstance(record, dict) or not record:
        return hit
    attrs = hit['key_attributes']; refs = set(hit['evidence_refs']); result = []

    def ref(field, raw):
        if raw is None or isinstance(raw, str) and not raw.strip():
            return None
        # Exact field mapping, including numeric flag/code. Never use a generic
        # candidate-name or rate reference for a condition.
        exact = {t.get('evidence_ref') for t in _rows(hit.get('review_text'))
                 if isinstance(t, dict) and t.get('field') == field and t.get('text') == raw
                 and isinstance(t.get('evidence_ref'), str) and t['evidence_ref'] in refs}
        if len(exact) == 1:
            return next(iter(exact))
        r = ref_for_field(field)
        if isinstance(r, str) and r:
            refs.add(r)
            return r
        return None

    def txt(field, negatives=(), negative_status='no_restriction'):
        raw = record.get(field)
        return _text_record(field, raw, ref(field, raw), negatives, negative_status)

    if hit.get('domain') == 'product':
        member = txt('eligible_member', NO_MEMBER)
        special = txt('special_condition', NO_PREFERENCE, 'no_preferential_condition')
        note = txt('additional_note', {'없음', '해당없음', '별도조건없음', '특이사항없음', '기타조건없음', '추가조건없음'}, 'not_listed')
        if any(_norm(record.get('additional_note')) in values for values in NO_LIMIT.values()):
            note['status'] = 'no_limit'
        raw_code = record.get('join_restriction_code')
        code = str(raw_code).strip() if raw_code is not None else ''
        code_ref = ref('join_restriction_code', raw_code)
        if _norm(code) in NOT_LISTED:
            restriction = _record('join_restriction_code', 'not_listed', code_ref)
        elif code == '1':
            restriction = _record('join_restriction_code', 'no_restriction', code_ref)
        elif code in {'2', '3'}:
            restriction = _record('join_restriction_code', 'disclosed', code_ref,
                                  unresolved=member['status'] in NEGATIVE or member['status'] in {'unknown', 'ambiguous'})
            if member['status'] == 'no_restriction':
                member['status'] = 'ambiguous'
                restriction['status'] = 'ambiguous'
        else:
            restriction = _record('join_restriction_code', 'unknown', code_ref)
            if member['status'] == 'no_restriction':
                member['status'] = 'ambiguous'
        result.extend([member, special, restriction, note])
        field = {'deposit': 'principal_limit_krw', 'savings': 'monthly_limit_krw'}.get(hit.get('category'))
        if field:
            metric = _obj(attrs.get(field)); value = metric.get('value')
            note_raw = record.get('additional_note'); note_norm = _norm(note_raw)
            # Whole-field negatives only; mixed clauses and numerical limits are
            # never inferred to be unlimited. Minimum subscription is separate.
            if type(value) in (int, float) and value > 0 and metric.get('evidence_ref') in refs:
                status = 'ambiguous' if note_norm in NO_LIMIT[field] else 'disclosed'
                result.append(_record(field, status, metric['evidence_ref']))
            elif note_norm in NO_LIMIT[field]:
                result.append(_record(field, 'no_limit', note.get('evidence_ref')))
            elif (any(w in note_norm for w in LIMIT_WORDS[field])
                  or field == 'principal_limit_krw' and any(w in note_norm for w in ('가입금액', '예치금액'))
                  and any(w in note_norm for w in ('이하', '까지', '상한', '최대'))):
                result.append(_record(field, 'disclosed', note.get('evidence_ref')))
            elif note['status'] == 'unknown':
                result.append(_record(field, 'unknown', note.get('evidence_ref')))
            else:
                result.append(_record(field, 'not_listed'))
    elif hit.get('domain') == 'policy':
        income = txt('income_condition_note', NO_INCOME)
        flag_raw = record.get('age_limit_flag'); flag = str(flag_raw or '').strip().upper()
        lo, hi = record.get('min_age'), record.get('max_age')
        age_ref = ref('age_limit_flag', flag_raw)
        # N is the source flag: numerical defaults do not impose an age limit.
        if flag == 'N':
            age = _record('age_limit_flag', 'no_restriction', age_ref)
        elif flag == 'Y':
            contradictory = _positive_age(lo) and _positive_age(hi) and lo > hi
            malformed = any(v not in (None, '', 0) and not _positive_age(v) for v in (lo, hi))
            age = _record('age_limit_flag', 'ambiguous' if contradictory else
                          'unknown' if malformed or not (_positive_age(lo) or _positive_age(hi)) else 'disclosed', age_ref)
        elif _norm(flag) in NOT_LISTED and not (_positive_age(lo) or _positive_age(hi)):
            age = _record('age_limit_flag', 'not_listed', age_ref)
        else:
            age = _record('age_limit_flag', 'unknown', age_ref or ref('min_age', lo) or ref('max_age', hi))
        age_text, age_text_ref = _policy_condition_source(hit, _POLICY_AGE_TEXT)
        if age_text and age['status'] in {'no_restriction', 'not_listed', 'unknown'}:
            age = (_record('age_limit_flag', 'ambiguous', age_text_ref, source_text=age_text)
                   if flag == 'N' else _record('age_limit_flag', 'disclosed', age_text_ref, source_text=age_text, unresolved=True))
        income_text, income_text_ref = _policy_condition_source(hit, _POLICY_INCOME_TEXT)
        if income_text and income['status'] in {'not_listed', 'unknown', 'no_restriction'}:
            income = (_record('income_condition_note', 'ambiguous', income_text_ref, source_text=income_text)
                      if income['status'] == 'no_restriction' else
                      _record('income_condition_note', 'disclosed', income_text_ref, source_text=income_text, unresolved=True))
        regions = record.get('regions')
        if isinstance(regions, list) and not regions:
            region = _record('region_codes', 'not_listed')
        elif isinstance(regions, list) and all(isinstance(x, str) and x.strip() for x in regions):
            # APPLIES_TO is geographical applicability, not automatically a
            # residence requirement. Existing region_info/codebook is unchanged.
            region = _record('region_codes', 'disclosed')
        else:
            region = _record('region_codes', 'unknown')
        result.extend([income, age, region, txt('policy_description')])
    else:
        return hit
    attrs[KEY] = {'schema_version': SCHEMA, 'basis': SCOPE, 'detail_loaded': True, 'records': result}
    hit['evidence_refs'] = sorted(refs)
    return hit


def catalog_records(item):
    """Return validated canonical records, or None for legacy/incomplete metadata."""
    data = _obj(_obj(item.get('key_attributes')).get(KEY))
    if data.get('schema_version') != SCHEMA or data.get('basis') != SCOPE or data.get('detail_loaded') is not True:
        return None
    rs = data.get('records'); refs = {r for r in _rows(item.get('evidence_refs')) if isinstance(r, str)}
    domain = item.get('domain') or ('product' if item.get('product_id') else 'policy' if item.get('policy_id') else None)
    category = item.get('category') or item.get('product_type')
    expected = {'eligible_member', 'special_condition', 'join_restriction_code', 'additional_note'} if domain == 'product' else {'income_condition_note', 'age_limit_flag', 'region_codes', 'policy_description'} if domain == 'policy' else None
    if expected is None or not isinstance(rs, list):
        return None
    if domain == 'product' and category in {'deposit', 'savings'}:
        expected.add('principal_limit_krw' if category == 'deposit' else 'monthly_limit_krw')
    seen = set()
    for r in rs:
        if not isinstance(r, dict) or r.get('field') not in expected or r['field'] in seen or r.get('status') not in STATES:
            return None
        field = r['field']; seen.add(field)
        if (r.get('scope'), r.get('label')) != FIELDS[field]:
            return None
        if 'unresolved' in r and type(r['unresolved']) is not bool:
            return None
        ev = r.get('evidence_ref')
        if ev is not None and (not isinstance(ev, str) or ev not in refs):
            return None
        if 'source_text' in r:
            if field not in {'age_limit_flag', 'income_condition_note'} or (
                    r['source_text'], ev) not in _policy_benefit_lines(_obj(item.get('key_attributes'))):
                return None
        if r['status'] in {'no_restriction', 'no_preferential_condition', 'no_limit'} and not ev:
            return None
        if r['status'] in {'disclosed', 'ambiguous'} and field != 'region_codes' and not ev:
            return None
    return rs if seen == expected else None


def unresolved_eligibility(item):
    records = catalog_records(item)
    if records is None:
        return None
    return [r['label'] + ' 확인 필요' for r in records if r['scope'] == 'eligibility'
            and (r['status'] in {'unknown', 'ambiguous'} or r.get('unresolved') is True)]


def grounded_review_checks(hit, checks):
    """Do not let a model turn an absent condition or generic product ref into a check.

    Explicit request constraints are validated separately in validation.py. Keep
    real text evidence (including policy descriptions and additional notes).
    """
    records = catalog_records(hit)
    if records is None:
        return deepcopy(checks)
    by_field = {r['field']: r for r in records}
    allowed = {r['evidence_ref'] for r in records if r.get('evidence_ref') and r['status'] not in NEGATIVE}
    for t in _rows(hit.get('review_text')):
        if not isinstance(t, dict) or not t.get('evidence_ref'):
            continue
        r = by_field.get(t.get('field'))
        if r is None or r['status'] not in NEGATIVE:
            allowed.add(t['evidence_ref'])
    # A structured profile condition is real even if another field is absent.
    allowed.update(c['evidence_ref'] for c in _rows(hit.get('conditions'))
                   if isinstance(c, dict) and c.get('evidence_ref'))
    seen = set(); out = []
    for c in checks:
        if c.get('evidence_ref') not in allowed:
            continue
        key = (c.get('condition'), c.get('evidence_ref'))
        if key not in seen:
            seen.add(key); out.append(deepcopy(c))
    return out


def rate_caveat(item):
    """Only omit a preferential-rate caveat for a known equal base/max option
    with no listed or explicit separate preferential condition. No arithmetic.
    """
    rates = _rows(_obj(item.get('key_attributes')).get('rate_options'))
    relevant = [r for r in rates if isinstance(r, dict) and _obj(r.get('max_rate')).get('value') is not None]
    if not relevant:
        return False
    records = catalog_records(item)
    pref = next((r for r in records or [] if r['field'] == 'special_condition'), None)
    if not pref or pref['status'] not in {'not_listed', 'no_preferential_condition'}:
        return True
    return any(type(_obj(r.get('base_rate')).get('value')) not in (int, float)
               or type(_obj(r.get('max_rate')).get('value')) not in (int, float)
               or _obj(r.get('base_rate')).get('value') != _obj(r.get('max_rate')).get('value')
               for r in relevant)


def public_review_checks(hit, sort_field):
    """The public-rate path has no model call; emit only actual known conditions."""
    records = catalog_records(hit)
    if records is None:
        return [{'condition': '개인 가입 자격 및 우대금리 적용 조건은 별도 확인이 필요합니다.',
                 'evidence_ref': hit['evidence_refs'][0]}]
    checks = []
    for r in records:
        if r['status'] in NEGATIVE or not r.get('evidence_ref'):
            continue
        field = r['field']
        if field == 'eligible_member' and r['status'] == 'disclosed':
            checks.append({'condition': '공시 가입 대상 조건에 대한 개인별 충족 여부', 'evidence_ref': r['evidence_ref']})
        elif field == 'special_condition' and sort_field == 'max_rate' and rate_caveat(hit):
            checks.append({'condition': '공시 우대조건에 대한 개인별 충족 여부', 'evidence_ref': r['evidence_ref']})
        elif field == 'additional_note' and r['status'] == 'disclosed':
            raw = _norm(_obj(hit.get('key_attributes')).get(field) or next(
                (t.get('text') for t in _rows(hit.get('review_text')) if isinstance(t, dict) and t.get('field') == field), ''))
            # Real restrictions in notes, not every note about interest payment.
            if any(w in raw for w in ('가입대상', '가입자격', '가입조건', '가입제한', '가입불가', '가입가능')):
                checks.append({'condition': '기타 공시의 가입 조건에 대한 개인별 충족 여부', 'evidence_ref': r['evidence_ref']})
    return checks


def catalog_presentation(candidate):
    records = catalog_records(candidate)
    if records is None:
        return None
    eligibility = _obj(candidate.get('eligibility')); attrs = _obj(candidate.get('key_attributes'))
    refs = {r for r in _rows(candidate.get('evidence_refs')) if isinstance(r, str)}
    checks = [c for c in _rows(eligibility.get('text_review_checks')) if isinstance(c, dict) and c.get('evidence_ref') in refs]
    check_refs = {c['evidence_ref'] for c in checks}; result = []; displayed = set()
    for r in records:
        field = r['field']
        if r['scope'] == 'note' or field == 'join_restriction_code' and r['status'] in NEGATIVE:
            continue
        row = deepcopy(r)
        if row.get('unresolved') is True or (row['status'] == 'disclosed' and row.get('evidence_ref') in check_refs):
            row['status'] = 'needs_check'
        if row['status'] == 'unknown':
            row['status'] = 'needs_check'
        raw = attrs.get(field)
        # Never duplicate huge source text or invent a source for absent fields.
        if 'source_text' not in row and row.get('evidence_ref') and isinstance(raw, str) and raw.strip() and len(raw) < 2400:
            row['source_text'] = raw
        result.append(row)
        if row.get('evidence_ref') and row['status'] == 'needs_check':
            displayed.add(row['evidence_ref'])
    for c in _rows(eligibility.get('checks')):
        if not isinstance(c, dict) or c.get('evidence_ref') not in refs:
            continue
        result.append({'field': c.get('field'), 'scope': 'eligibility', 'label': c.get('label'),
                       'status': {'matched': 'satisfied', 'not_matched': 'not_satisfied', 'unknown': 'needs_check'}.get(c.get('status'), 'needs_check'),
                       'evidence_ref': c['evidence_ref']})
    for c in checks:
        if c['evidence_ref'] not in displayed:
            result.append({'scope': 'eligibility', 'label': c.get('condition'), 'status': 'needs_check', 'evidence_ref': c['evidence_ref']})
    return {'assessment_scope': SCOPE, 'eligibility_status': eligibility.get('status', 'needs_check'),
            'availability_status': candidate.get('availability', 'unknown'), 'conditions': result,
            'actual_rate_status': 'not_confirmed' if candidate.get('product_id') else 'not_applicable',
            'preferential_rate_caveat': rate_caveat(candidate) if candidate.get('product_id') else False,
            'complete': eligibility.get('status') == 'eligible' and not any(r['scope'] == 'eligibility' and r['status'] in {'needs_check', 'ambiguous', 'not_satisfied'} for r in result),
            'note': '공시 기록 기준이며 실제 가입·수혜 심사 및 적용금리와 구분합니다.'}


def public_condition_summary(candidate):
    """Qualitative statements safe for deterministic Final Advice and fallback."""
    records = catalog_records(candidate)
    if records is None:
        return '확인된 자료 기준의 검토 후보입니다.'
    by_field = {r['field']: r for r in records}; parts = []
    member = by_field.get('eligible_member')
    restriction = by_field.get('join_restriction_code')
    if member and member['status'] == 'no_restriction' and not (restriction and restriction.get('unresolved')):
        parts.append('가입 대상 제한 없음')
    elif member and member['status'] == 'not_listed' and restriction and restriction['status'] in NEGATIVE:
        parts.append('별도 가입 제한 기재 없음')
    pref = by_field.get('special_condition')
    if pref and pref['status'] == 'no_preferential_condition':
        parts.append('별도 우대조건 없음')
    elif pref and pref['status'] == 'not_listed':
        parts.append('별도 우대조건 기재 없음')
    for field, label in [('income_condition_note', '소득'), ('age_limit_flag', '연령')]:
        r = by_field.get(field)
        if r and r['status'] == 'no_restriction':
            parts.append(label + ' 제한 없음')
        elif r and r['status'] == 'not_listed':
            parts.append('별도 ' + label + ' 조건 기재 없음')
    if _obj(candidate.get('eligibility')).get('status') == 'needs_check':
        parts.append('기재된 조건 중 미확인 항목은 상세 정보에 표시')
    return '공시 자료 기준: ' + ' · '.join(parts) + '.' if parts else '확인된 공시 자료 기준입니다.'
