"""Pure helpers shared by the live retriever and SearchAgent's second-pass validation.

No guessed region/benefit mappings, external calls or State mutation.
"""
from __future__ import annotations

from collections import defaultdict, deque
from decimal import Decimal
import math
import json
import re
from pathlib import Path


def balanced_pool(hits, spec, domain):
    """Round-robin already ranked category queues only when no explicit sort exists."""
    if domain != 'product' or spec.get('sort') or len(spec.get('product_types', [])) < 2:
        return list(hits)
    kinds = list(spec['product_types'])
    groups = {k: deque() for k in kinds}
    for hit in hits:
        groups.setdefault(hit['category'], deque()).append(hit)
    out = []
    while any(groups.values()):
        for group in groups.values():
            if group:
                out.append(group.popleft())
    return out


def _benefit_types(hit):
    return {b.get('benefit_type') for b in hit['key_attributes'].get('benefits', []) if isinstance(b, dict) and isinstance(b.get('benefit_type'), str)}


def known_benefit_conflict(hit, spec):
    """Only reject a proven contradiction; absent/incomplete types are never evidence of absence."""
    types = _benefit_types(hit)
    complete = hit['key_attributes'].get('benefits_complete') is True
    for rule in spec.get('review_constraints', []):
        if not rule.get('required'): continue
        if rule['kind'] == 'exclude_benefit_type' and rule['value'] in types: return True
        if rule['kind'] == 'require_benefit_type' and complete and rule['value'] not in types: return True
    return False


def required_benefits_confirmed(hit, spec):
    types = _benefit_types(hit)
    return all(r['value'] in types for r in spec.get('review_constraints', [])
               if r.get('required') and r['kind'] == 'require_benefit_type')


# 지역 코드가 이 수 이상이면 사실상 전국 시군구 전체에 걸린 전국형 정책으로 본다.
POLICY_NATIONWIDE_REGION_MIN = 200


def _coverage_area(attrs):
    """사용자 지역 판정이 없을 때의 순서: 전국형 0, 지역 한정 1.

    사는 곳을 모르면 지역 한정 정책은 해당 여부를 알 수 없다. 전국형을 앞에 둔다
    (지역 판정이 있으면 이 값은 쓰지 않는다)."""
    codes = attrs.get('region_codes')
    if not isinstance(codes, list) or not codes: return 1
    return 0 if len(set(codes)) >= POLICY_NATIONWIDE_REGION_MIN else 1


def residence_unknown(profile, spec):
    """프로필에 시도·시군구가 없고 검색 계획에도 대상 지역이 없는 추천 검색이면 True.

    이름을 지정한 조회(targets)는 그 정책을 찾는 것이라 해당하지 않는다."""
    basic = (profile or {}).get('basic_profile') or {}
    return (not (basic.get('region_sido') or basic.get('region_sigungu'))
            and not (spec.get('retrieval') or {}).get('target_regions') and not spec.get('targets'))


def local_only_policy(attrs, policy_id, book=None):
    """적용 지역이 전국형 기준(200곳) 미만인 지역 한정 정책. 지역 코드가 없으면 판단하지 않는다."""
    codes = attrs.get('region_codes')
    return (isinstance(codes, list) and bool(codes) and _coverage_area(attrs) == 1
            and policy_id not in VERIFIED_NATIONWIDE_POLICIES
            and not set(codes).intersection((book or {}).get('nationwide_codes', [])))


def _local_with_unknown_residence(attrs):
    codes = attrs.get('region_codes')
    return attrs.get('region_match') is None and isinstance(codes, list) and bool(codes) and _coverage_area(attrs) == 1


def policy_priority(hit, spec):
    attrs = hit['key_attributes']
    # Do not fabricate a new semantic score; use a separate stable ordering key.
    region = (attrs.get('region_match') or {}).get('status')
    area = ({'matched_area': 0, 'possible_area': 1, 'unverified': 1, 'different_area': 2}.get(region, 1)
            if region is not None else _coverage_area(attrs))
    rank=attrs.get('retrieval_rank')
    if type(rank) is int and rank>=0:
        target={'graph_local':0,'text_hint':1,'graph_nationwide':2,'unverified':3}.get(attrs.get('retrieval_target_area'))
        return (target if target is not None else area,0 if required_benefits_confirmed(hit,spec) else 1,0,rank,hit['source_id'])
    score=attrs.get('semantic_score')
    if isinstance(score,dict): score=score.get('value')
    valid=type(score) in (int,float) and math.isfinite(score)
    return (area, 0 if required_benefits_confirmed(hit, spec) else 1,
            0 if valid else 1, -score if valid else 0, hit['source_id'])


def parse_krw(text):
    match = re.fullmatch(r'\s*([0-9][0-9,]*(?:\.[0-9]+)?)\s*(만\s*원|원)\s*', text)
    if not match:
        return None
    value = Decimal(match[1].replace(',', '')) * (10000 if match[2].startswith('만') else 1)
    return int(value) if value == int(value) else None


_KRW_PATTERN = r'[0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?\s*(?:만\s*원|원)'

_PUBLISHED_PAYMENT = re.compile(
    r'(?P<label>현금\s*(?:지원금)?|월세\s*(?:지원금|를)?|임대료|임차료|이자\s*지원금)\s*[:：]?\s*'
    r'(?:(?P<prefix_months>[1-9]\d*)\s*개월간\s*)?'
    r'(?P<frequency>매월|월|일시금)\s*'
    rf'(?P<amount>{_KRW_PATTERN})\s*(?:을|를)?\s*'
    r'(?:지원|지급)(?:\s*\(\s*(?P<months>[1-9]\d*)\s*개월(?:간)?\s*\))?\.?'
)
_CASH_PAYMENT = re.compile(
    rf'(?P<frequency>매월|월|일시금)\s*(?P<amount>{_KRW_PATTERN})\s*현금\s*지급'
    r'(?:\s*\(본인\s*명의\s*계좌\s*이체\))?\.?'
)
_MONTHLY_MATCH = re.compile(
    rf'(?:매월|월)\s*(?P<contribution>{_KRW_PATTERN})\s*(?:을|를)?\s*'
    r'(?:저축|납입)\s*(?:시|하면)\s*[,，]?\s*'
    rf'정부(?:가|에서)?\s*(?:매월|월)\s*(?P<amount>{_KRW_PATTERN})\s*(?:을|를)?\s*'
    r'(?:지원|적립|매칭)\.?'
)
_PAYMENT_PREFIX = re.compile(
    r'^(?:ㅇ|[○❍□ㆍ·\-\s])*\s*'
    r'(?:\(\s*(?:지원\s*(?:내용|금액)|주요\s*내용)\s*\)\s*|'
    r'(?:지원\s*(?:내용|금액)|주요\s*내용)\s*[:：]\s*)?'
)


_PUBLISHED_CAP = re.compile(
    r'(?P<actual>실제\s*납부하는\s*)?'
    r'(?:(?P<label>월세(?:\s*\(임대료\))?|임대료|임차료|대출\s*이자|이자)\s*(?:지원금\s*)?)?'
    r'(?P<frequency>매월|월|연간|연)?\s*최대\s*'
    rf'(?P<amount>{_KRW_PATTERN})\s*(?:까지|씩)?\s*'
    r'(?:[,，]?\s*(?:최대\s*)?(?P<months>[1-9]\d*)\s*개월(?:간|\(회\))?\s*)?'
    r'(?:(?P<suffix>월세|임대료|임차료|대출\s*이자|이자)\s*)?'
    r'(?:지원|지급)'
    r'(?:\s*\(\s*(?:※?\s*생애\s*1회\s*,\s*)?(?:최대\s*)?(?P<after_months>[1-9]\d*)\s*개월(?:간)?\s*\))?'
    r'(?:\s*\(\s*(?P<reimbursement>실비\s*지급)\s*\))?\.?'
)


def _source_cap_amount(line, policy_name):
    match = _PUBLISHED_CAP.fullmatch(line)
    if not match or (match['months'] and match['after_months']):
        return None
    topic = match['label'] or match['suffix'] or policy_name
    if '이자' in topic:
        label = '이자'
    elif re.search(r'월\s*세|임대료|임차료', topic) and not re.search(r'대출|보증', topic):
        label = '월세'
    else:
        return None

    frequency = match['frequency']
    if not frequency and label == '월세' and (match['label'] or match['suffix']):
        frequency = '월'
    if not frequency:
        return None
    cadence = 'yearly' if frequency.startswith('연') else 'monthly'
    months = match['months'] or match['after_months']
    amount = parse_krw(match['amount'])
    if not amount:
        return None
    basis = 'expense_reimbursement_cap' if match['actual'] or match['reimbursement'] else 'published_cap'
    return (label, cadence, int(months) if months else None, basis), amount


def _source_payment_amount(line, policy_name):
    line = _PAYMENT_PREFIX.sub('', line).strip()
    matching = _MONTHLY_MATCH.fullmatch(line)
    if matching:
        contribution = parse_krw(matching['contribution'])
        amount = parse_krw(matching['amount'])
        if contribution and amount:
            return ('matching_contribution', 'KRW/month', None, contribution), amount
        return None

    match = _PUBLISHED_PAYMENT.fullmatch(line) or _CASH_PAYMENT.fullmatch(line)
    if not match:
        return _source_cap_amount(line, policy_name)
    fields = match.groupdict()
    if fields.get('prefix_months') and fields.get('months'):
        return None
    months = fields.get('prefix_months') or fields.get('months')
    cadence = 'once' if match['frequency'] == '일시금' else 'monthly'
    amount = parse_krw(match['amount'])
    if not amount or (cadence == 'once' and months):
        return None
    label = fields.get('label', '현금')
    label = '현금' if label.startswith('현금') else '이자' if label.startswith('이자') else '월세'
    return (label, cadence, int(months) if months else None, None), amount


def _published_metric(metric, refs):
    if not isinstance(metric, dict):
        return None
    value = metric.get('value')
    if (type(value) is int and value > 0 and metric.get('evidence_ref') in refs
            and metric.get('value_kind') == 'published_condition'):
        return value
    return None


def _policy_benefit_amount(benefit, refs, policy_name):
    """Return one published component and its comparison basis."""
    if not isinstance(benefit, dict):
        return None
    if benefit.get('benefit_type') == 'matching_contribution':
        support = benefit.get('support_amount_krw')
        contribution = benefit.get('required_contribution_krw')
        amount = _published_metric(support, refs)
        required = _published_metric(contribution, refs)
        unit = (support or {}).get('unit') if amount else None
        months = benefit.get('duration_months')
        if (benefit.get('amount_kind') == 'conditional' and amount and required
                and unit in {'KRW', 'KRW/month'} and unit == contribution.get('unit')
                and (months is None or (type(months) is int and months > 0))):
            return ('matching_contribution', unit, months, required), amount
        return None

    description = benefit.get('description') or benefit.get('text')
    if (not isinstance(description, str) or len(description) >= 2400
            or benefit.get('evidence_ref') not in refs):
        return None
    if re.search(r'차등|소득\s*(?:별|구간)|대상자?별\s*차이', description):
        return None
    measures = [measure for line in description.splitlines()
                if (measure := _source_payment_amount(line, policy_name)) is not None]
    return measures[0] if len(measures) == 1 else None


_POLICY_AMOUNT_ORDER = re.compile(
    r'(?:지원\s*(?:한도|금액|액|금)|혜택|이자\s*절감액)'
    r'(?:\s*(?:이|가|은|는|을|를|기준(?:으로)?))*\s*'
    r'(?:(?:큰|많은|높은)\s*순|순(?:위|으로)?|우선)'
)
_POLICY_RELEVANCE_ORDER = re.compile(r'(?:유사도|관련도|관련성)\s*(?:순|기준|우선)')


def policy_amount_order_requested(question):
    return bool(_POLICY_AMOUNT_ORDER.search(question) and not _POLICY_RELEVANCE_ORDER.search(question))


def policy_benefit_measure(hit):
    refs = set(hit.get('evidence_refs', ()))
    measures = [measure for benefit in hit['key_attributes'].get('benefits', [])
                if (measure := _policy_benefit_amount(benefit, refs, hit['name'])) is not None]
    return measures[0] if len(measures) == 1 else None


def use_policy_benefit_priority(spec):
    return spec.get('mode') in ('recommendations', 'mixed') and not spec.get('sort')


def order_policy_hits(hits, spec):
    if not use_policy_benefit_priority(spec):
        return sorted(hits, key=lambda hit: policy_priority(hit, spec))

    def applicability(hit):
        eligibility = (hit.get('eligibility') or {}).get('status')
        # 사는 곳을 모르면 지역 한정 정책은 '신청 중'이어도 해당 여부가 미확인이다.
        # 그때만 전국형을 신청 상태보다 먼저 본다(상시 사업이라 신청 상태가 미확인인 전국
        # 정책이 밀리지 않게). 사는 곳을 알면 대상 지역이 다른 정책을 뒤로 보낸다. 신청 상태를 먼저
        # 보면 검토 후보 10건이 다른 지역 정책으로 채워져 맞는 정책이 빠졌다. 제외하지는 않는다.
        attrs = hit['key_attributes']
        # 사용자가 지역을 직접 지정한 검색은 거주지와 비교하지 않는다.
        elsewhere = (not (spec.get('retrieval') or {}).get('target_regions')
                     and (attrs.get('region_match') or {}).get('status') == 'different_area')
        return (1 if elsewhere or _local_with_unknown_residence(attrs) else 0,
                0 if hit['availability'] == 'active' else 1,
                0 if eligibility == 'eligible' else 1)

    ordered = sorted(hits, key=lambda hit: (*applicability(hit), *policy_priority(hit, spec)))
    groups = defaultdict(list)
    for index, hit in enumerate(ordered):
        if measure := policy_benefit_measure(hit):
            basis, amount = measure
            priority = (*applicability(hit), *policy_priority(hit, spec)[:2])
            groups[priority, basis].append((index, amount))

    # Only exchange slots within the same eligibility, coverage and payment basis.
    for group in groups.values():
        ranked = sorted(group, key=lambda item: -item[1])
        matching = [ordered[index] for index, _ in ranked]
        for (index, _), hit in zip(group, matching):
            ordered[index] = hit
    return ordered


def load_region_codebook(path):
    """Opt-in verified source only. No implicit prefix, administrative-code or nationwide guess.

    JSON: {source: nonempty string, regions: {code: {sido, sigungu?}}, nationwide_codes: [...]}
    An operator must verify the code system against the actual YouthPolicy dataset.
    """
    if not path: return None
    p = Path(path).expanduser()
    if not p.is_file() or p.stat().st_size > 2_000_000: raise ValueError('invalid codebook file')
    return validate_region_codebook(json.loads(p.read_text(encoding='utf-8-sig')))


def validate_region_codebook(book):
    def text(v): return isinstance(v, str) and bool(v.strip()) and v == v.strip()
    if not isinstance(book, dict) or set(book)-{'source','regions','nationwide_codes'} or not text(book.get('source')):
        raise ValueError('invalid region codebook')
    regions=book.get('regions'); nationwide=book.get('nationwide_codes', [])
    if not isinstance(regions, dict) or not isinstance(nationwide, list) or not all(text(c) for c in nationwide):
        raise ValueError('invalid regions')
    if set(regions)&set(nationwide): raise ValueError('ambiguous nationwide code')
    for code, record in regions.items():
        if not text(code) or not isinstance(record, dict) or set(record)-{'sido','sigungu'} or not text(record.get('sido')) or ('sigungu' in record and not text(record['sigungu'])):
            raise ValueError('invalid region entry')
    if not regions and not nationwide: raise ValueError('empty codebook')
    return {'source':book['source'], 'regions':{k:dict(v) for k,v in regions.items()}, 'nationwide_codes':list(dict.fromkeys(nationwide))}


# These are label aliases only, not inferred numeric region codes.
_SIDO = {'서울':'서울특별시','부산':'부산광역시','대구':'대구광역시','인천':'인천광역시','광주':'광주광역시',
         '대전':'대전광역시','울산':'울산광역시','세종':'세종특별자치시','경기':'경기도','강원':'강원특별자치도',
         '강원도':'강원특별자치도','충북':'충청북도','충남':'충청남도','전북':'전북특별자치도','전라북도':'전북특별자치도',
         '전남':'전라남도','경북':'경상북도','경남':'경상남도','제주':'제주특별자치도','제주도':'제주특별자치도'}

# Official coverage can outlast the administrative codes in a catalog snapshot.
# Keep the catalog's original APPLIES_TO codes and record the separate source.
VERIFIED_NATIONWIDE_POLICIES = {
    '20250123005400110393': 'https://www.work24.go.kr/hr/h/a/1100/selectIssuGudn.do',
}


def region_sido(sido, district, requested):
    """Match legacy labels to the current integrated province and districts."""
    sido = _SIDO.get(sido, sido)
    if sido == '전남광주통합특별시':
        if requested == '광주광역시' and district in {'동구','서구','남구','북구','광산구'}:
            return requested
        if requested == '전라남도' and district not in {'동구','서구','남구','북구','광산구'}:
            return requested
    return sido


def parent_city(district):
    city, separator, borough = (district or '').partition(' ')
    if separator and city.endswith('시') and borough.endswith('구'):
        return city
    return None


def profile_sido(profile, book):
    """The profile's province, or the one province the verified codebook lists for a
    district stated alone ("영암군에 살아요"). A district name found in several
    provinces (중구, 동구) stays unresolved; nothing is guessed."""
    basic=profile.get('basic_profile', {}); sido=basic.get('region_sido'); district=basic.get('region_sigungu')
    if isinstance(sido,str) and sido.strip(): return sido
    if not book or not isinstance(district,str) or not district.strip(): return None
    district=district.strip()
    found={entry['sido'] for entry in book['regions'].values() if entry.get('sigungu')==district}
    return found.pop() if len(found)==1 else None


def region_info(codes, profile, book, *, policy_id=None):
    """Geographic coverage hint from graph relationships or an official source."""
    if not book: return None
    basic=profile.get('basic_profile', {}); sido=profile_sido(profile, book); district=basic.get('region_sigungu')
    if set(codes or []).intersection(book.get('nationwide_codes', [])) and not sido:
        return {'status': 'matched_area', 'region_labels': ['전국'], 'codebook_source': book['source'],
                'interpretation': 'coverage_only_not_eligibility'}
    if not isinstance(sido,str) or not sido.strip(): return None
    if source := VERIFIED_NATIONWIDE_POLICIES.get(policy_id):
        return {'status': 'matched_area', 'region_labels': ['전국'],
                'coverage_source_url': source, 'interpretation': 'official_coverage_only_not_eligibility'}
    sido=_SIDO.get(sido.strip(),sido.strip())
    district=district.strip() if isinstance(district,str) and district.strip() else None
    if district:
        prefix, _, rest = district.partition(' ')
        if rest.strip() and _SIDO.get(prefix, prefix) == sido:
            district = rest.strip()
    codes=list(dict.fromkeys(c for c in codes if isinstance(c,str) and c))
    labels=[]; matches=False; possible=False; unresolved=not codes
    covered_boroughs = set()
    for code in codes:
        if code in book.get('nationwide_codes', []):
            labels.append('전국'); matches=True; continue
        entry=book['regions'].get(code)
        if not entry:
            unresolved=True; continue
        sub=entry.get('sigungu'); city=region_sido(entry['sido'],sub,sido)
        labels.append(' '.join(v for v in (city,sub) if v))
        if city==sido:
            if not sub or (district and sub in (district, parent_city(district))): matches=True
            elif not district: possible=True
            elif parent_city(sub) == district: covered_boroughs.add(code)
    if covered_boroughs and not matches:
        city_boroughs = {
            code for code, entry in book['regions'].items()
            if parent_city(entry.get('sigungu')) == district
            and region_sido(entry['sido'], entry['sigungu'], sido) == sido
        }
        matches = covered_boroughs == city_boroughs
        possible = True
    status='matched_area' if matches else 'possible_area' if possible else 'unverified' if unresolved else 'different_area'
    return {'status':status,'region_labels':sorted(set(labels)),'codebook_source':book['source'],
            'interpretation':'graph_coverage_only_not_residence_eligibility'}
