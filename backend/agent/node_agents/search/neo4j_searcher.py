"""Read-only Neo4j retriever. Compatible with the PR #43 SearchRequest/Response contract."""
from __future__ import annotations
from agent.consultation.policy_identity import _POLICY_METADATA_FIELDS, _policy_metadata_catalog, same_name_policies

import atexit
import json
import os
import re
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from threading import local, Lock
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

from agent.contracts.search_spec import compare, institution_group, number, RECORDS
from .contracts import rate_option_evidence_matches
from .display_details import HIT_KEY, POLICY_EXTRA_FIELDS, capture_product_display, capture_policy_display, optional_display
from .engine import _eligibility
from .amount_limits import explicit_limits
from .catalog_conditions import capture_catalog_conditions
from .validation import filter_and_order, enrich_policy_benefits
from .retrieval_stability import (
    POLICY_NATIONWIDE_REGION_MIN, VERIFIED_NATIONWIDE_POLICIES, balanced_pool, known_benefit_conflict, local_only_policy, order_policy_hits,
    profile_sido, region_info, required_benefits_confirmed, residence_unknown, use_policy_benefit_priority,
    validate_region_codebook,
)

EMBEDDING_MODEL = 'text-embedding-3-small'
VECTOR_INDEX = 'youth_policy_semantic_embedding'
DIMENSIONS = 1536
# A single embedding, at most two ANN queries, two bounded detail batches.
POLICY_DETAIL_BATCH = 20
POLICY_DETAIL_MAX = 40
PRODUCT_DETAIL_MAX = 20

PRODUCT_SCAN = '''
MATCH (p:FinancialProduct)-[:HAS_PRODUCT_TYPE]->(t:ProductType)
WHERE t.product_type_code IN $kinds
  AND ($target_id IS NULL OR p.product_id = $target_id)
  AND ($target_name IS NULL OR p.product_name = $target_name)
MATCH (p)-[:OFFERED_BY]->(i:Institution)
WHERE $institution IS NULL OR i.institution_name = $institution
MATCH (p)-[:HAS_DISCLOSURE]->(d:ProductDisclosure)
OPTIONAL MATCH (d)-[:HAS_RATE_OPTION]->(r:RateOption)
RETURN p.product_id AS id, p.product_name AS name, t.product_type_code AS kind,
       i.institution_id AS institution_id, i.institution_name AS institution_name,
       p.min_subscription_amount_krw AS min_subscription_amount_krw,
       p.join_method AS join_method, p.additional_note AS additional_note, properties(d) AS disclosure,
       collect(DISTINCT properties(r)) AS options
'''
PRODUCT_DETAILS = '''
UNWIND $ids AS id
MATCH (p:FinancialProduct {product_id:id})
OPTIONAL MATCH (p)-[:SUPPORTED_BY]->(e:Evidence)
WITH p,collect(DISTINCT e{.evidence_id,.supports_property,.source_field}) AS evidence
RETURN p.product_id AS id, properties(p) AS product, evidence
'''
RATE_DETAILS = '''
UNWIND $ids AS id
MATCH (r:RateOption {rate_option_id:id})
OPTIONAL MATCH (r)-[:SUPPORTED_BY]->(e:Evidence)
RETURN r.rate_option_id AS id, properties(r) AS option,
       collect(DISTINCT e{.evidence_id,.supports_property,.source_field,.source_record_key,.source_value}) AS evidence
'''
POLICY_MODEL = '''MATCH (p:YouthPolicy) WHERE p.semantic_embedding IS NOT NULL
 RETURN DISTINCT p.embedding_model AS model, size(p.semantic_embedding) AS dimensions LIMIT 3'''
POLICY_WINDOW_FIELDS = ('application_start_date', 'application_end_date', 'application_period_code',
                        'business_start_date', 'business_end_date')
POLICY_SCHEDULE_FIELDS = ('application_period', 'application_method', 'business_period_note')
POLICY_PREVIEW_FIELDS = ('name', 'age_limit_flag', 'min_age', 'max_age', *POLICY_WINDOW_FIELDS,
                         *POLICY_SCHEDULE_FIELDS)
_ROLLING_PERIODS = {'상시', '상시접수', '상시신청', '상시모집', '연중', '연중접수', '연중신청', '수시접수', '수시신청'}
_SCHEDULE_LINE = re.compile(r'(?:신청|모집|접수)\s*(?:기간|일정|일시)[ \t]*[:：]?[ \t]*([^\r\n]*)')
_PERIOD_YEAR = re.compile(r'(?<!\d)(20\d{2})(?!\d)')
# "2019년~계속", "2024. 11.~"처럼 끝이 열린 기간은 지난 연도가 적혀 있어도 마감이 아니다.
_OPEN_PERIOD = re.compile(r'계속|이후|부터|현재|지속|상시|연중|[~∼]\s*$')


def _period_text_ended(note, as_of):
    """사업 기간이 글로만 있을 때("2025. 1. ~ 12.") 가장 늦은 연도가 기준 연도보다 이전인지."""
    if not isinstance(note, str) or _OPEN_PERIOD.search(note.strip()):
        return False
    years = _PERIOD_YEAR.findall(note)
    return bool(years) and max(years) < str(as_of)[:4]

POLICY_VECTOR = '''
CALL db.index.vector.queryNodes($index, $pool, $vector) YIELD node, score
RETURN node.policy_id AS id, node.policy_name AS name, node.age_limit_flag AS age_limit_flag,
       node.min_age AS min_age, node.max_age AS max_age,
       node.application_start_date AS application_start_date, node.application_end_date AS application_end_date,
       node.application_period_code AS application_period_code,
       node.business_start_date AS business_start_date, node.business_end_date AS business_end_date,
       node.application_period AS application_period,node.application_method AS application_method,
       node.business_period_note AS business_period_note,
       score ORDER BY score DESC, id
'''
# 사는 곳을 모를 때 쓰는 전국형 정책 채널. 지역 한정 정책은 어차피 추천에서 빠지므로(residence_unknown)
# ANN 상위 후보를 여러 지자체의 같은 이름 정책이 채워 상세 조회 뒤 몇 건만 남는 일을 막는다.
# 지역 코드가 없는 정책과 검증된 전국 정책, 전국 코드에 걸린 정책도 포함한다(local_only_policy와 같은 기준).
POLICY_NATIONWIDE_VECTOR = '''
MATCH (p:YouthPolicy)
WHERE p.semantic_embedding IS NOT NULL
  AND (COUNT { (p)-[:APPLIES_TO]->(:Region) } >= $nationwide_min
       OR NOT EXISTS { (p)-[:APPLIES_TO]->(:Region) }
       OR p.policy_id IN $verified_ids
       OR EXISTS { (p)-[:APPLIES_TO]->(r:Region) WHERE r.region_code IN $nationwide_codes })
WITH p, vector.similarity.cosine(p.semantic_embedding, $vector) AS score
RETURN p.policy_id AS id, p.policy_name AS name, p.age_limit_flag AS age_limit_flag,
       p.min_age AS min_age, p.max_age AS max_age,
       p.application_start_date AS application_start_date, p.application_end_date AS application_end_date,
       p.application_period_code AS application_period_code,
       p.business_start_date AS business_start_date, p.business_end_date AS business_end_date,
       p.application_period AS application_period,p.application_method AS application_method,
       p.business_period_note AS business_period_note,
       score ORDER BY score DESC, id LIMIT $pool
'''
# 사용자 지역에 걸린 정책 중 전국형(지역 코드가 매우 많은 정책)을 빼고 의미 유사도로 정렬한다.
# 전체 ANN 상위 후보는 전국 정책이 차지해, 지역 정책은 지역 확인 전에 이미 밀려난다.
# vector.similarity.cosine은 ANN 인덱스 score와 같은 0~1 값을 돌려준다.
POLICY_LOCAL_VECTOR = '''
MATCH (r:Region) WHERE r.region_code IN $codes
MATCH (p:YouthPolicy)-[:APPLIES_TO]->(r)
WITH DISTINCT p
WHERE p.semantic_embedding IS NOT NULL
  AND COUNT { (p)-[:APPLIES_TO]->(:Region) } < $nationwide_min
WITH p, vector.similarity.cosine(p.semantic_embedding, $vector) AS score
RETURN p.policy_id AS id, p.policy_name AS name, p.age_limit_flag AS age_limit_flag,
       p.min_age AS min_age, p.max_age AS max_age,
       p.application_start_date AS application_start_date, p.application_end_date AS application_end_date,
       p.application_period_code AS application_period_code,
       p.business_start_date AS business_start_date, p.business_end_date AS business_end_date,
       p.application_period AS application_period,p.application_method AS application_method,
       p.business_period_note AS business_period_note,
       score ORDER BY score DESC, id LIMIT $pool
'''
POLICY_TARGET = '''
MATCH (p:YouthPolicy)
WHERE ($target_id IS NOT NULL AND p.policy_id=$target_id)
   OR ($target_name IS NOT NULL AND p.policy_name=$target_name)
RETURN p.policy_id AS id, p.policy_name AS name, p.age_limit_flag AS age_limit_flag,
       p.min_age AS min_age, p.max_age AS max_age,
       p.application_start_date AS application_start_date, p.application_end_date AS application_end_date,
       p.application_period_code AS application_period_code,
       p.business_start_date AS business_start_date, p.business_end_date AS business_end_date,
       p.application_period AS application_period,p.application_method AS application_method,
       p.business_period_note AS business_period_note
ORDER BY id LIMIT 11
'''
POLICY_DETAILS = '''
UNWIND $ids AS id
MATCH (p:YouthPolicy {policy_id:id})
OPTIONAL MATCH (p)-[:SUPPORTED_BY]->(e:Evidence)
WITH p,collect(DISTINCT e{.evidence_id,.supports_property,.source_field}) AS evidence
OPTIONAL MATCH (p)-[:HAS_BENEFIT]->(b:Benefit)
OPTIONAL MATCH (b)-[:SUPPORTED_BY]->(be:Evidence)
WITH p,evidence,b,collect(DISTINCT be{.evidence_id,.supports_property,.source_field}) AS benefit_evidence
WITH p,evidence,collect(CASE WHEN b IS NULL THEN null ELSE {benefit:properties(b),evidence:benefit_evidence} END) AS benefits
OPTIONAL MATCH (p)-[:APPLIES_TO]->(region:Region)
WITH p,evidence,benefits,collect(DISTINCT region.region_code) AS regions
OPTIONAL MATCH (p)-[:OPERATED_BY]->(i:Institution)
RETURN p.policy_id AS id, p.policy_name AS name, p.policy_description AS policy_description,
       p.age_limit_flag AS age_limit_flag,p.min_age AS min_age,p.max_age AS max_age,
       p.application_start_date AS application_start_date,p.application_end_date AS application_end_date,
       p.application_period_code AS application_period_code,
       p.business_start_date AS business_start_date,p.business_end_date AS business_end_date,
       p.application_period AS application_period,p.application_method AS application_method,
       p.business_period_note AS business_period_note,
       p.application_url AS application_url,p.income_condition_note AS income_condition_note,
       p['updated_at'] AS updated_at,p['reference_url_1'] AS reference_url_1,p['reference_url_2'] AS reference_url_2,
       p{''' + ', '.join('.' + field for field in POLICY_EXTRA_FIELDS) + '''} AS display_properties,
       evidence,benefits,regions,collect(DISTINCT i.institution_name) AS institutions
'''
PRODUCT_CHECK = '''
MATCH (t:ProductType)
OPTIONAL MATCH (p:FinancialProduct)-[:HAS_PRODUCT_TYPE]->(t)
OPTIONAL MATCH (p)-[:HAS_DISCLOSURE]->(d:ProductDisclosure)
OPTIONAL MATCH (d)-[:HAS_RATE_OPTION]->(r:RateOption)
RETURN t.product_type_code AS product_type, count(DISTINCT p) AS products,
 count(DISTINCT d) AS disclosures, count(DISTINCT r) AS options,
 count(DISTINCT CASE WHEN r.min_rate IS NOT NULL THEN r END) AS min_rate_options,
 count(DISTINCT CASE WHEN r.base_rate IS NOT NULL THEN r END) AS base_rate_options,
 count(DISTINCT CASE WHEN r.max_rate IS NOT NULL THEN r END) AS max_rate_options
ORDER BY product_type
'''
POLICY_CHECK = '''MATCH (p:YouthPolicy)
 RETURN count(p) AS policies, count(p.semantic_embedding) AS embedded_policies'''
POLICY_INDEX_CHECK = '''SHOW VECTOR INDEXES YIELD name,state,labelsOrTypes,properties
 WHERE name=$index RETURN name,state,labelsOrTypes,properties'''


class LiveSearchError(RuntimeError):
    """Only sanitized diagnostic codes may escape the retriever."""


def _env():
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parents[3] / '.env', override=False)


def _date(value):
    try:
        return date.fromisoformat(str(value)).isoformat() if value is not None else None
    except (ValueError, TypeError):
        return None


def availability(start, end, as_of):
    raw_start, raw_end = start, end
    start, end = _date(start), _date(end)
    if (raw_start is not None and start is None) or (raw_end is not None and end is None) or (start and end and start > end):
        return 'unknown'
    if start and start > as_of: return 'upcoming'
    if end and end < as_of: return 'expired'
    if start and end and start <= as_of <= end: return 'active'
    return 'unknown'


def policy_availability(record, as_of):
    """Return the snapshot's application state and the field that supports it."""
    code = record.get('application_period_code')
    start_field, end_field = 'application_start_date', 'application_end_date'
    # 종료일이 하나도 없고 사업 기간이 글로만 지난 연도를 가리키면 마감으로 본다.
    # (2026년판이 따로 있는 2025년 정책이 '확인 불가'로 남아 추천되던 문제)
    if (record.get(end_field) is None and record.get('business_end_date') is None
            and _period_text_ended(record.get('business_period_note'), as_of)):
        return 'expired', 'business_period_note'
    if code != '0057002':
        # 신청 종료일이 없는 정책은 사업 종료일이 지났으면 마감으로 본다.
        # (지난 연도 정책이 '확인 불가'로 남아 추천 후보에 섞이던 문제)
        business_end = _date(record.get('business_end_date'))
        if record.get(end_field) is None and business_end and business_end < as_of:
            return 'expired', 'business_end_date'
        status = availability(record.get(start_field), record.get(end_field), as_of)
        return status, start_field if status == 'upcoming' else end_field

    # A rolling application can have open bounds. Explicit application and
    # business dates both constrain it when present.
    dates = {field: _date(record.get(field)) for field in POLICY_WINDOW_FIELDS if field.endswith('_date')}
    if any(record.get(field) is not None and not value for field, value in dates.items()):
        return 'unknown', None
    starts = [(dates[field], field) for field in (start_field, 'business_start_date') if dates[field]]
    ends = [(dates[field], field) for field in (end_field, 'business_end_date') if dates[field]]
    start, start_source = max(starts, default=('', None))
    end, end_source = min(ends, default=('', None))
    if start and end and start > end:
        return 'unknown', None
    if start and start > as_of:
        return 'upcoming', start_source
    if end and end < as_of:
        return 'expired', end_source
    if dates[start_field] and dates[end_field]:
        return 'active', end_field

    # The code identifies the catalog category, but some rolling records
    # describe a limited or conditional application window only in source text.
    def rolling_text(value):
        return isinstance(value, str) and re.sub(r'\s+', '', value).strip('()[] .') in _ROLLING_PERIODS

    method = record.get('application_method')
    schedule_lines = _SCHEDULE_LINE.findall(method) if isinstance(method, str) else []
    if any(not rolling_text(line) for line in schedule_lines):
        return 'unknown', None
    if rolling_text(record.get('application_period')):
        return 'active', 'application_period'
    if schedule_lines:
        return 'active', 'application_method'
    if rolling_text(record.get('business_period_note')):
        return 'active', 'business_period_note'
    return 'unknown', None


def _plain(value):
    if isinstance(value, dict): return {k:_plain(v) for k,v in value.items()}
    if isinstance(value, (list,tuple)): return [_plain(v) for v in value]
    if type(value) is date: return value.isoformat()
    if type(value).__module__.startswith('neo4j.time') and type(value).__name__ == 'Date': return str(value)
    return value


def _identity(value):
    return isinstance(value,str) and bool(value.strip())


def _catalog_rows(rows, as_of):
    groups={}; invalid=0; conflicts=set(); bad_products=set()
    for raw in rows:
        row=_plain(raw)
        if not isinstance(row,dict) or not all(_identity(row.get(k)) for k in ('id','name','kind','institution_id')):
            invalid+=1
            if isinstance(row,dict) and _identity(row.get('id')): bad_products.add(row['id'])
            continue
        d=row.get('disclosure'); opts=row.get('options')
        if not isinstance(d,dict) or not _identity(d.get('disclosure_id')) or not isinstance(opts,list):
            invalid+=1; bad_products.add(row['id']); continue
        if d.get('product_id') is not None and d['product_id']!=row['id']:
            invalid+=1; bad_products.add(row['id']); continue
        by_rate={}; bad=False
        for o in opts:
            if not isinstance(o,dict) or not _identity(o.get('rate_option_id')):
                bad=True; break
            rid=o['rate_option_id']
            if rid in by_rate and by_rate[rid]!=o:
                bad=True; break
            by_rate[rid]=o
        if bad:
            invalid+=1; bad_products.add(row['id']); continue
        row['options']=[by_rate[k] for k in sorted(by_rate)]
        key=(row['id'],d['disclosure_id'])
        if key in groups and groups[key]!=row: conflicts.add(key)
        groups[key]=row
    invalid+=len(conflicts)
    bad_products.update(key[0] for key in conflicts)
    products={}
    for key,row in groups.items():
        if key[0] not in bad_products: products.setdefault(key[0],[]).append(row)
    selected=[]
    for pid, items in products.items():
        if len({(r['kind'],r['institution_id']) for r in items})!=1:
            invalid+=len(items); continue
        def latest(r):
            d=r['disclosure']; m=d.get('disclosure_month')
            m=m if isinstance(m,str) and len(m)==6 and m.isdigit() else ''
            return (m,_date(d.get('disclosure_start_date')) or '',d['disclosure_id'])
        current=[r for r in items if not (_date(r['disclosure'].get('disclosure_start_date')) or '') > as_of]
        selected.append(max(current or items,key=latest))
    return selected,invalid


def _detail_map(rows, fields):
    result={}; conflicts=set()
    for row in rows:
        if not isinstance(row,dict) or not _identity(row.get('id')) or any(not isinstance(row.get(k),kind) for k,kind in fields):
            if isinstance(row,dict) and _identity(row.get('id')): conflicts.add(row['id'])
            continue
        rid=row['id']
        if rid in result and result[rid]!=row: conflicts.add(rid)
        result[rid]=row
    return {k:v for k,v in result.items() if k not in conflicts}


def _db_error_code(exc):
    code=getattr(exc,'code',None)
    if isinstance(code,str) and re.fullmatch(r'Neo\.[A-Za-z0-9_.]{1,110}',code): return code
    return type(exc).__name__


def property_ref(label, identifier, field):
    return f'neo4j:{label}:{quote(str(identifier), safe="")}#{field}'


def evidence_ref(label, identifier, field, evidence=()):
    ids = sorted({e['evidence_id'] for e in evidence or [] if isinstance(e, dict)
                  and _identity(e.get('evidence_id')) and (e.get('supports_property') == field or e.get('source_field') == field)})
    return ids[0] if ids else property_ref(label, identifier, field)


def _rate_evidence(option_id, field, value, linked):
    checked = [e for e in linked if isinstance(e, dict) and e.get('source_record_key') == option_id
               and e.get('supports_property') == e.get('source_field') == field
               and number(e.get('source_value')) and e['source_value'] == value
               and rate_option_evidence_matches(e.get('evidence_id'), option_id, field)]
    return evidence_ref('RateOption', option_id, field, checked)


def metric(value, unit, ref, as_of=None):
    return {'value': value, 'unit': unit, 'evidence_ref': ref, **({'as_of': as_of} if as_of else {})}


def _refs(hit):
    refs = set()
    def walk(obj):
        if isinstance(obj, dict):
            if isinstance(obj.get('evidence_ref'), str): refs.add(obj['evidence_ref'])
            for v in obj.values(): walk(v)
        elif isinstance(obj, list):
            for v in obj: walk(v)
    walk(hit)
    return sorted(refs)


def _review(hit, label, identifier, field, value, evidence=()):
    if isinstance(value, list): value = ', '.join(str(x) for x in value)
    if not isinstance(value, str) or not value.strip(): return
    if len(value) > 2400: hit['_clipped'] = True
    hit['review_text'].append({'field': field, 'text': value[:2400], 'evidence_ref': evidence_ref(label, identifier, field, evidence)})


def product_hit(row, as_of, detail=None, rate_details=None):
    pid, d = row['id'], row['disclosure']
    detail = detail or {}; p = detail.get('product', {}); ev = detail.get('evidence', [])
    status = availability(d.get('disclosure_start_date'), d.get('disclosure_end_date'), as_of)
    source_date = _date(d.get('disclosure_start_date'))
    attrs = {'institution_id': row['institution_id'], 'institution_name': row.get('institution_name'),
             'disclosure_status': status, 'disclosure_month': d.get('disclosure_month'),
             'disclosure_start_date': _date(d.get('disclosure_start_date')), 'disclosure_end_date': _date(d.get('disclosure_end_date')),
             'disclosure_end_date_status': d.get('disclosure_end_date_status'), 'rate_options': []}
    if institution_group(row.get('institution_name')): attrs['institution_group'] = institution_group(row['institution_name'])
    if row['kind'] == 'loan': attrs['loan_subtype'] = 'rent_loan'
    if row.get('join_method') is not None: attrs['join_method'] = row['join_method']
    if number(row.get('min_subscription_amount_krw')):
        attrs['min_subscription_amount_krw'] = metric(row['min_subscription_amount_krw'],'KRW',evidence_ref('FinancialProduct',pid,'min_subscription_amount_krw',ev),source_date)
    for field,value in explicit_limits(p.get('additional_note',row.get('additional_note')),row['kind']).items():
        attrs[field]=metric(value,'KRW/month' if field=='monthly_limit_krw' else 'KRW',evidence_ref('FinancialProduct',pid,'additional_note',ev),source_date)
    for r in row.get('options', []):
        rid = r.get('rate_option_id')
        if not rid: continue
        rev = (rate_details or {}).get(rid, {}).get('evidence', [])
        option = {'rate_option_id':rid, 'disclosure_id':d['disclosure_id']}
        for f in ('base_rate','max_rate','min_rate','average_rate','term_months'):
            if number(r.get(f)):
                option[f] = metric(r[f],'month' if f=='term_months' else '%/year',_rate_evidence(rid,f,r[f],rev),source_date)
        for f in ('base_rate_basis','max_rate_basis','min_rate_basis','average_rate_basis','rate_type','rate_type_code','saving_type','saving_type_code','repayment_type','repayment_type_code','average_rate_status'):
            if r.get(f) is not None: option[f] = r[f]
        attrs['rate_options'].append(option)
    hit = {'domain':'product','source_id':pid,'name':row['name'],'category':row['kind'],'key_attributes':attrs,
           'availability':status,'conditions_complete':False,'conditions':[],'review_text':[]}
    if source_date: hit['as_of'] = source_date
    for f in ('eligible_member','special_condition','additional_note','join_restriction_code','join_method'):
        if p.get(f) is not None:
            attrs[f] = p[f] if not isinstance(p[f], str) else p[f][:2400]
            _review(hit,'FinancialProduct',pid,f,p[f],ev)
    refs=_refs(hit)+[property_ref('FinancialProduct',pid,'product_name'),property_ref('ProductDisclosure',d['disclosure_id'],'disclosure_month')]
    if row.get('institution_name'): refs.append(property_ref('Institution',row['institution_id'],'institution_name'))
    refs.extend(property_ref('ProductDisclosure',d['disclosure_id'],f) for f in ('disclosure_start_date','disclosure_end_date') if d.get(f))
    hit['evidence_refs'] = sorted(set(refs))
    return capture_catalog_conditions(hit, p, detail_loaded=bool(detail and p),
                                      ref_for_field=lambda f: evidence_ref('FinancialProduct',pid,f,ev))


def _policy_source_metadata(hit, detail):
    attrs = hit['key_attributes']
    policy_id = hit['source_id']
    snapshot = {}
    if any(not detail.get(field) for field in _POLICY_METADATA_FIELDS):
        source = _policy_metadata_catalog().get(policy_id, {})
        benefits = [r['benefit'].get('description') for r in detail.get('benefits', [])
                    if isinstance(r, dict) and isinstance(r.get('benefit'), dict)]
        if (source.get('policy_name') == hit['name'] and source.get('policy_description') == detail.get('policy_description')
                and source.get('support_content') and benefits == [source['support_content']]):
            snapshot = source

    def value_and_ref(field):
        if detail.get(field):
            return detail[field], property_ref('YouthPolicy', policy_id, field)
        return snapshot.get(field), f'youth_policy|{policy_id}|{field}|processed'

    refs = []
    updated_at, ref = value_and_ref('updated_at')
    if isinstance(updated_at, str) and re.match(r'^\d{4}-\d{2}-\d{2}(?:$|T| )', updated_at):
        if updated_on := _date(updated_at[:10]):
            attrs['source_updated_on'] = updated_on
            refs.append(ref)

    urls = []
    for field in ('reference_url_1', 'reference_url_2'):
        url, ref = value_and_ref(field)
        if not isinstance(url, str) or len(url) > 2048 or any(c.isspace() or ord(c) < 32 for c in url):
            continue
        try:
            parsed = urlsplit(url)
            if parsed.scheme in {'http', 'https'} and parsed.hostname and not parsed.username and not parsed.password:
                urls.append(url)
                refs.append(ref)
        except ValueError:
            continue
    if urls:
        attrs['reference_urls'] = list(dict.fromkeys(urls))
    return refs


def policy_hit(row, as_of, detail=None):
    pid = row['id']; p = detail or row; ev = p.get('evidence',[])
    status, _ = policy_availability(p, as_of)
    attrs = {'application_status':status,'benefits':[], 'benefits_complete':False}
    for f in ('policy_description', 'application_start_date', 'application_end_date', 'application_period',
              'application_method', 'age_limit_flag', 'min_age', 'max_age', 'income_condition_note'):
        if p.get(f) is not None:
            attrs[f] = _date(p[f]) if f in ('application_start_date','application_end_date') else p[f][:2400] if isinstance(p[f],str) else p[f]
    if number(row.get('score')): attrs['semantic_score'] = row['score']
    hit={'domain':'policy','source_id':pid,'name':p.get('name') or row['name'],'category':'youth_policy','key_attributes':attrs,
         'availability':status,'conditions_complete':False,'conditions':[],'review_text':[]}
    lo, hi = p.get('min_age'), p.get('max_age')
    if p.get('age_limit_flag') == 'Y' and not (number(lo) and number(hi) and lo>hi and hi>0):
        for field, op, value in [('min_age','min',lo),('max_age','max',hi)]:
            if type(value) is int and 0 < value <= 120:
                hit['conditions'].append({'field':'basic_profile.age','op':op,'value':value,'label':('최소 만 ' if op=='min' else '최대 만 ')+str(value)+'세 (공시 기준)', 'evidence_ref':evidence_ref('YouthPolicy',pid,field,ev)})
    for f in ('policy_description','income_condition_note','application_period','application_method'):
        _review(hit,'YouthPolicy',pid,f,p.get(f),ev)
    for record in p.get('benefits',[]):
        if not isinstance(record,dict) or not isinstance(record.get('benefit'),dict): continue
        b=record['benefit']; bid=b.get('benefit_id'); desc=b.get('description')
        if not bid: continue
        if isinstance(desc,str) and desc.strip():
            ref=evidence_ref('Benefit',bid,'description',record.get('evidence',[]))
            attrs['benefits'].append({'benefit_id':bid,'description':desc[:2400],'delivery_method_code':b.get('delivery_method'),'evidence_ref':ref})
            _review(hit,'Benefit',bid,'description',desc,record.get('evidence',[]))
    if detail:
        attrs['region_codes']=p.get('regions',[])
        attrs['operating_institutions']=p.get('institutions',[])
        url=p.get('application_url')
        if isinstance(url,str):
            try:
                parsed=urlsplit(url)
                if parsed.scheme in ('https','http') and parsed.hostname and not parsed.username and not parsed.password: hit['application_url']=url
            except ValueError: pass
    refs=_refs(hit)+[property_ref('YouthPolicy',pid,'policy_name')]
    refs.extend(evidence_ref('YouthPolicy',pid,f,ev) for f in (
        *POLICY_WINDOW_FIELDS, *POLICY_SCHEDULE_FIELDS, 'application_url', 'income_condition_note',
    ) if p.get(f))
    if detail:
        refs.extend(_policy_source_metadata(hit, detail))
        if coverage_source := VERIFIED_NATIONWIDE_POLICIES.get(pid):
            attrs['reference_urls'] = list(dict.fromkeys([coverage_source, *attrs.get('reference_urls', [])]))
            refs.append(coverage_source)
    if detail and p.get('regions'):
        refs.extend(property_ref('Region', code, 'region_code') for code in p['regions'] if isinstance(code,str) and code)
    hit['evidence_refs']=sorted(set(refs))
    return capture_catalog_conditions(hit, p, detail_loaded=bool(detail),
                                      ref_for_field=lambda f: evidence_ref('YouthPolicy',pid,f,ev))


def response(hits=(), facts=(), *, partial=False, unsupported=False, warnings=()):
    return {'hits':list(hits),'facts':list(facts),'outcome':'partial' if partial else 'unsupported_scope' if unsupported and not hits and not facts else 'found' if hits or facts else 'no_match','warnings':list(dict.fromkeys(warnings))}


def _target_params(target):
    return {'target_id':target.get('id'),'target_name':target.get('name'),'institution':target.get('institution_name')}


def _clean(hit):
    hit.pop('_clipped',None)
    return hit


class Neo4jSearcher:
    def __init__(self, driver, database=None, *, embed=None, region_codebook=None):
        self.driver=driver; self.database=database; self.embed=embed or self._embed
        self.region_codebook=validate_region_codebook(region_codebook) if region_codebook is not None else None
        self._embedding_checked=False
        self._embedding_lock=Lock()
        self._stats=local()

    @property
    def last_query_count(self): return getattr(self._stats,'queries',0)
    @last_query_count.setter
    def last_query_count(self,value): self._stats.queries=value
    @property
    def last_embedding_calls(self): return getattr(self._stats,'embeddings',0)
    @last_embedding_calls.setter
    def last_embedding_calls(self,value): self._stats.embeddings=value

    @classmethod
    def from_env(cls):
        _env()
        from neo4j import GraphDatabase
        from .retrieval_stability import load_region_codebook
        uri=os.getenv('NEO4J_URI','').strip(); user=(os.getenv('NEO4J_USERNAME') or os.getenv('NEO4J_USER') or '').strip(); password=os.getenv('NEO4J_PASSWORD','')
        if not uri or not user or not password: raise LiveSearchError('NEO4J_ENV_MISSING: NEO4J_URI, NEO4J_USERNAME, NEO4J_PASSWORD 필요')
        try:
            codebook_path = os.getenv('POLICY_REGION_CODEBOOK') or (
                Path(__file__).resolve().parents[3]
                / 'config/policy_regions_seoul_2026.json'
            )
            codebook=load_region_codebook(codebook_path)
        except (OSError,ValueError,TypeError):
            raise LiveSearchError('POLICY_REGION_CODEBOOK_INVALID') from None
        try:
            driver=GraphDatabase.driver(uri,auth=(user,password),connection_timeout=10,max_transaction_retry_time=5)
        except Exception as exc:
            raise LiveSearchError('NEO4J_DRIVER_CONFIG_INVALID:'+type(exc).__name__) from None
        atexit.register(driver.close)
        return cls(driver,os.getenv('NEO4J_DATABASE') or None,region_codebook=codebook)

    @staticmethod
    def _embed(text):
        _env(); key=os.getenv('OPENAI_API_KEY','').strip()
        if not key: raise LiveSearchError('OPENAI_API_KEY_MISSING')
        req=Request('https://api.openai.com/v1/embeddings', data=json.dumps({'model':EMBEDDING_MODEL,'input':text,'dimensions':DIMENSIONS},ensure_ascii=False).encode(),headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'},method='POST')
        from http.client import HTTPException
        from agent.graph.execution_policy import BudgetExceeded, current_budget, measured
        from agent.graph.transport_retry import run_transport
        budget = current_budget()
        def read():
            timeout = 45
            if budget is not None:
                remaining = budget.planning_capacity()['work_seconds']
                if remaining < 1:
                    raise BudgetExceeded('WORK_BUDGET_RESERVED')
                timeout = min(timeout, remaining)
            with measured(budget, 'embedding.policy'):
                with urlopen(req,timeout=timeout) as r:
                    return json.load(r)
        try:
            raw = run_transport(read, role='policy_embedding', budget=budget, counts_llm=False)
        except BudgetExceeded: raise LiveSearchError('EMBEDDING_BUDGET_UNAVAILABLE') from None
        except HTTPError as exc: raise LiveSearchError('EMBEDDING_HTTP_'+str(exc.code)) from None
        except (OSError,TimeoutError,HTTPException): raise LiveSearchError('EMBEDDING_CONNECTION_FAILED') from None
        except (ValueError,TypeError): raise LiveSearchError('EMBEDDING_RESPONSE_INVALID') from None
        if not isinstance(raw,dict): raise LiveSearchError('EMBEDDING_RESPONSE_INVALID')
        if raw.get('model')!=EMBEDDING_MODEL: raise LiveSearchError('EMBEDDING_MODEL_MISMATCH')
        try: return raw['data'][0]['embedding']
        except (KeyError,IndexError,TypeError): raise LiveSearchError('EMBEDDING_RESPONSE_INVALID') from None

    def _run(self, query, **params):
        from neo4j import READ_ACCESS, unit_of_work
        self.last_query_count+=1
        options={'default_access_mode':READ_ACCESS}
        if self.database: options['database']=self.database
        @unit_of_work(timeout=25)
        def read(tx): return [_plain(dict(r)) for r in tx.run(query, params)]
        with self.driver.session(**options) as session:
            return session.execute_read(read)

    def check(self, domain):
        self.last_query_count=0; self.last_embedding_calls=0
        try:
            if domain=='product':
                return {'catalog':self._run(PRODUCT_CHECK),'as_of':datetime.now(timezone(timedelta(hours=9))).date().isoformat()}
            result={'catalog':self._run(POLICY_CHECK),'embedding_metadata':self._run(POLICY_MODEL)}
            try: result['vector_index']=self._run(POLICY_INDEX_CHECK,index=VECTOR_INDEX)
            except Exception as exc: result['vector_index_check_error']=type(exc).__name__
            return result
        except Exception as exc:
            raise LiveSearchError('CATALOG_CHECK_FAILED:'+_db_error_code(exc)) from None

    def _products(self, request):
        spec=request['search_spec']; kinds=spec.get('product_types',[]); as_of=request['as_of']; limit=request['limit']
        warnings=[]
        if 'loan' in kinds:
            warnings.append('LOAN_CATALOG_RENT_LOAN_ONLY')
            fs=[f for f in spec.get('filters',[]) if f['field']=='loan_subtype']
            if fs and not all(compare('rent_loan',f['op'],f['value']) for f in fs):
                return [],False,True,warnings
        raw_rows=self._run(PRODUCT_SCAN,kinds=kinds,target_id=None,target_name=None,institution=None)
        rows,invalid=_catalog_rows(raw_rows,as_of)
        if invalid: warnings.append(f'PRODUCT_INVALID_CATALOG_ROWS:{invalid}')
        preview=[]; row_by_id={}
        for row in rows:
            h=product_hit(row,as_of); h['eligibility']=_eligibility(h,request['profile_view']); preview.append(h); row_by_id[row['id']]=row
        scan_counts = {}
        ordered,unknown,excluded=filter_and_order(
            preview, spec, 'product',
            monthly_contribution=request.get('search_criteria', {}).get('monthly_contribution_krw'),
            diagnostics=scan_counts,
        )
        from agent.graph.execution_policy import current_budget
        budget = current_budget()
        if budget is not None:
            budget.note('PRODUCT_SCAN_STAGES', raw_rows=len(raw_rows), catalog_rows=len(rows),
                        invalid=invalid, with_options=sum(bool(h['key_attributes'].get('rate_options')) for h in preview),
                        matched=len(ordered), unknown=unknown, excluded=excluded, reasons=scan_counts,
                        filter_fields=[f['field'] for f in spec.get('filters', [])],
                        filter_ops=[f['op'] for f in spec.get('filters', [])])
        # Without a cross-type sort, reserve a fair share for each requested category.
        ordered=balanced_pool(ordered,spec,'product')
        if unknown: warnings.append('PRODUCT_FILTER_OR_SORT_UNVERIFIED')
        if not ordered:
            expired=sum(h['availability']=='expired' for h in preview); upcoming=sum(h['availability']=='upcoming' for h in preview)
            if not raw_rows: warnings.append('PRODUCT_SCAN_EMPTY')
            elif not rows: warnings.append('PRODUCT_SCAN_INVALID_CATALOG')
            elif expired+upcoming==len(preview): warnings.append('PRODUCT_SCAN_ALL_EXPIRED_OR_UPCOMING')
            elif unknown: warnings.append('PRODUCT_SCAN_FILTER_OR_RATE_UNVERIFIED')
            else: warnings.append('PRODUCT_SCAN_NO_MATCHING_OPTION')
            warnings.append(f'PRODUCT_SCAN_COUNTS:scanned={len(rows)},expired={expired},upcoming={upcoming},unknown={unknown}')
            return [],bool(unknown or invalid),False,warnings
        hits=[]; partial=bool(unknown or invalid)
        # One normal batch, one refill batch only if a snapshot/detail was invalid.
        inspected=0
        for start in (0,limit):
            if len(hits)>=limit or start>=len(ordered): break
            selected=ordered[start:min(start+limit,PRODUCT_DETAIL_MAX)]
            if not selected: break
            inspected+=len(selected)
            details=_detail_map(self._run(PRODUCT_DETAILS,ids=[h['source_id'] for h in selected]), (('product',dict),('evidence',list)))
            rates=_detail_map(self._run(RATE_DETAILS,ids=[h['selected_rate_option_id'] for h in selected]), (('option',dict),('evidence',list)))
            for h in selected:
                pid=h['source_id']; rid=h['selected_rate_option_id']; row=row_by_id[pid]
                if pid not in details or rid not in rates:
                    partial=True; warnings.append('CATALOG_DETAIL_MISSING'); continue
                old=next(r for r in row['options'] if r.get('rate_option_id')==rid)
                if old!=rates[rid]['option']:
                    partial=True; warnings.append('CATALOG_CHANGED_DURING_READ'); continue
                detail=details[pid]; p=detail['product']
                if any(row.get(f)!=p.get(f) for f in ('join_method','min_subscription_amount_krw','additional_note')) or row['name']!=p.get('product_name'):
                    partial=True; warnings.append('CATALOG_CHANGED_DURING_READ'); continue
                full=product_hit({**row,'options':[old]},as_of,detail,rates)
                # Reuse all options from the same disclosure; do not expand the core option.
                snapshot = optional_display(capture_product_display, row, detail, rid)
                if snapshot is not None: full[HIT_KEY] = snapshot
                partial |= bool(full.get('_clipped')); hits.append(_clean(full))
        if len(ordered)>limit: warnings.append('REVIEW_POOL_LIMITED_TO_TOP_10' if limit==10 else 'REVIEW_POOL_LIMITED')
        if len(hits)<min(limit,len(ordered)) and inspected<len(ordered):
            partial=True; warnings.append('PRODUCT_DETAIL_REFILL_LIMIT')
        if len(kinds)>1 and not spec.get('sort'):
            hits=balanced_pool(hits,spec,'product')
            if set(kinds)-{h['category'] for h in hits}: warnings.append('PRODUCT_TYPE_COVERAGE_INCOMPLETE'); partial=True
        if budget is not None:
            budget.note('PRODUCT_DETAIL_STAGES', matched=len(ordered), inspected=inspected,
                        hits=len(hits[:limit]), missing_or_changed=max(0, inspected-len(hits)))
        return hits[:limit],partial,False,warnings

    def _policies(self, request):
        spec=request['search_spec']; as_of=request['as_of']; limit=request['limit']; profile=request['profile_view']
        warnings=['POLICY_VECTOR_SEARCH_APPROXIMATE']
        if self.region_codebook is None: warnings.insert(0,'POLICY_REGION_CODE_MAPPING_UNVERIFIED')
        if not self._embedding_checked:
            with self._embedding_lock:
                if not self._embedding_checked:
                    metadata=self._run(POLICY_MODEL)
                    if not metadata: raise LiveSearchError('POLICY_EMBEDDING_METADATA_EMPTY')
                    if metadata != [{'model':EMBEDDING_MODEL,'dimensions':DIMENSIONS}]: raise LiveSearchError('POLICY_EMBEDDING_MODEL_OR_DIMENSION_MISMATCH')
                    self._embedding_checked=True
        self.last_embedding_calls+=1; vector=self.embed(spec['semantic_query'])
        if not isinstance(vector,list) or len(vector)!=DIMENSIONS or not all(number(v) for v in vector) or not any(vector): raise LiveSearchError('INVALID_POLICY_QUERY_VECTOR')
        seen=set(); hits=[]; partial=False; invalid=0; inspected=0
        # Compare a bounded batch of relevant recommendations before applying the result limit.
        has_region=bool(self.region_codebook and profile_sido(profile,self.region_codebook))
        has_constraints=bool(spec.get('review_constraints'))
        unknown_residence=residence_unknown(profile,spec)
        # 지역 한정 정책을 빼면 같은 수의 상세 조회로 채워지는 후보가 줄어 더 읽는다.
        deeper=has_region or has_constraints or unknown_residence
        compare_benefits=use_policy_benefit_priority(spec)
        if unknown_residence:
            # 전국형 채널은 지역 한정 정책을 아예 읽지 않으므로, 후보가 없을 때 '없음'으로 단정하지 않도록 기존 경고를 남긴다.
            warnings += ['POLICY_NATIONWIDE_CHANNEL', 'POLICY_LOCAL_SKIPPED_RESIDENCE_UNKNOWN']
        for pool in (50,100):
            if unknown_residence:
                rows=self._run(POLICY_NATIONWIDE_VECTOR,vector=vector,pool=pool,nationwide_min=POLICY_NATIONWIDE_REGION_MIN,
                               verified_ids=sorted(VERIFIED_NATIONWIDE_POLICIES),
                               nationwide_codes=list((self.region_codebook or {}).get('nationwide_codes',[])))
            else:
                rows=self._run(POLICY_VECTOR,index=VECTOR_INDEX,pool=pool,vector=vector)
            row_by_id={}; duplicates=set()
            for row in rows:
                if not isinstance(row,dict) or not _identity(row.get('id')) or not _identity(row.get('name')) or not number(row.get('score')):
                    invalid+=1; continue
                if row['id'] in row_by_id:
                    if row_by_id[row['id']]!=row: duplicates.add(row['id'])
                    continue
                row_by_id[row['id']]=row
            invalid+=len(duplicates)
            if duplicates:
                for pid in duplicates: row_by_id.pop(pid,None)
                hits=[h for h in hits if h['source_id'] not in duplicates]
            previews=[]
            for row in row_by_id.values():
                h=policy_hit(row,as_of); h['eligibility']=_eligibility(h,profile)
                previews.append(h)
            ordered,unknown,_=filter_and_order(previews,spec,'policy')
            if unknown: partial=True
            remaining=[h for h in ordered if h['source_id'] not in seen]
            # Expand detail reads before the LLM, never repeat embeddings or send >10 hits.
            budget=min(POLICY_DETAIL_MAX-inspected, POLICY_DETAIL_BATCH if deeper or compare_benefits else max(limit-len(hits),0))
            # Simple search may refill a bad snapshot on the second ANN pass.
            selected=remaining[:budget]
            if selected:
                ids=[h['source_id'] for h in selected]; seen.update(ids); inspected+=len(ids)
                details=_detail_map(self._run(POLICY_DETAILS,ids=ids), (('evidence',list),('benefits',list),('regions',list),('institutions',list)))
                for h in selected:
                    pid=h['source_id']; row=row_by_id[pid]; p=details.get(pid)
                    if not p:
                        partial=True; warnings.append('CATALOG_DETAIL_MISSING'); continue
                    if any(row.get(f)!=p.get(f) for f in POLICY_PREVIEW_FIELDS):
                        partial=True; warnings.append('CATALOG_CHANGED_DURING_READ'); continue
                    full=policy_hit(row,as_of,p); partial |= bool(full.get('_clipped')); full=_clean(full)
                    snapshot = optional_display(capture_policy_display, p)
                    if snapshot is not None: full[HIT_KEY] = snapshot
                    enrich_policy_benefits(full)
                    if known_benefit_conflict(full,spec): continue
                    # 사는 곳을 모르면 지역 한정 정책은 신청할 수 있는지부터 알 수 없어 추천 후보에서 뺀다.
                    if unknown_residence and local_only_policy(full['key_attributes'],pid,self.region_codebook):
                        if 'POLICY_LOCAL_SKIPPED_RESIDENCE_UNKNOWN' not in warnings: warnings.append('POLICY_LOCAL_SKIPPED_RESIDENCE_UNKNOWN')
                        continue
                    info=region_info(full['key_attributes'].get('region_codes',[]),profile,self.region_codebook,policy_id=pid)
                    if info:
                        full['key_attributes']['region_match']=info
                        if info['status']=='different_area':
                            # Coverage is not proof of ineligibility. Personal recommendation scope is checked in filter_and_order.
                            warnings.append('POLICY_REGION_APPLICABILITY_REQUIRES_REVIEW')
                    if compare_benefits:
                        full['eligibility'] = _eligibility(full, profile)
                    hits.append(full)
            preferred = [h for h in hits
                         if (not has_region or h['key_attributes'].get('region_match', {}).get('status') == 'matched_area')
                         and required_benefits_confirmed(h, spec)]
            open_count = sum(h['availability'] == 'active' for h in preferred)
            requested = min(limit, spec.get('requested_limit', 3))
            enough = (len(hits) >= limit and (not deeper or len(preferred) >= limit)
                      and (not compare_benefits or open_count >= requested))
            if enough or (len(rows)<pool and not any(h['source_id'] not in seen for h in ordered)) or inspected>=POLICY_DETAIL_MAX:
                break
        if invalid: warnings.append(f'POLICY_INVALID_VECTOR_ROWS:{invalid}'); partial=True
        # Prefer known graph region / safely extracted requested matching benefits before taking a review pool.
        # Explicit semantic sort is authoritative; relevance is not a factual eligibility decision.
        if compare_benefits or (deeper and not spec.get('sort')):
            hits = order_policy_hits(hits, spec)
        else:
            reverse=not spec.get('sort') or spec['sort'][0]['direction']=='desc'
            hits.sort(key=lambda h:((-1 if reverse else 1)*h['key_attributes']['semantic_score'],h['source_id']))
        if deeper and len(preferred) < limit and inspected >= POLICY_DETAIL_MAX:
            partial=True; warnings.append('POLICY_DETAIL_BUDGET_EXHAUSTED')
        if len(hits)>limit or any(h['source_id'] not in seen for h in ordered) or len(rows)>=pool:
            warnings.append('POLICY_REVIEW_POOL_LIMITED')
        if not hits:
            warnings.append(f'POLICY_SCAN_COUNTS:scanned={len(rows)},unknown={unknown},invalid={invalid}')
        return hits[:limit],partial,False,warnings

    def _facts(self, request):
        spec=request['search_spec']; domain=request['domain']; facts=[]; partial=False; warnings=[]
        for target in spec.get('targets',[]):
            if target['kind'] in RECORDS: continue
            params=_target_params(target); as_of=request['as_of']
            if domain=='product':
                rows,invalid=_catalog_rows(self._run(PRODUCT_SCAN,kinds=['deposit','savings','loan'],**params),as_of)
                if invalid: partial=True; warnings.append(f'PRODUCT_INVALID_CATALOG_ROWS:{invalid}')
                if len(rows)!=1 or invalid: partial=True; warnings.append('FACT_TARGET_MISSING_OR_AMBIGUOUS'); continue
                row=rows[0]; pid=row['id']
                details=_detail_map(self._run(PRODUCT_DETAILS,ids=[pid]),(('product',dict),('evidence',list)))
                opts=_detail_map(self._run(RATE_DETAILS,ids=[r['rate_option_id'] for r in row['options']]),(('option',dict),('evidence',list))) if row['options'] else {}
                if pid not in details: partial=True; warnings.append('CATALOG_DETAIL_MISSING'); continue
                detail=details[pid]; p=detail['product']
                if any(o.get('rate_option_id') not in opts or o!=opts[o['rate_option_id']]['option'] for o in row['options']):
                    partial=True; warnings.append('CATALOG_CHANGED_DURING_READ'); continue
                if any(row.get(f)!=p.get(f) for f in ('join_method','min_subscription_amount_krw','additional_note')) or row['name']!=p.get('product_name'):
                    partial=True; warnings.append('CATALOG_CHANGED_DURING_READ'); continue
                h=product_hit(row,as_of,detail,opts)
                values={**{f:p.get(f) for f in ('eligible_member','join_method','special_condition','additional_note','min_subscription_amount_krw')},'product_name':row['name'],'institution_name':row.get('institution_name'),'rate_options':h['key_attributes']['rate_options']}
                label,ev,kind,source='FinancialProduct',detail['evidence'],'product_id','catalog'
            else:
                rows=self._run(POLICY_TARGET,target_id=params['target_id'],target_name=params['target_name'])
                if len(rows)!=1: partial=True; warnings.append('FACT_TARGET_MISSING_OR_AMBIGUOUS'); continue
                row=rows[0]; pid=row['id']
                if target['kind']=='policy_id' and 'policy_name' in spec['fact_fields']:
                    snapshot = same_name_policies().get(pid, {})
                    if snapshot and snapshot.get('policy_name') != row['name']:
                        partial=True; warnings.append('CATALOG_CHANGED_DURING_READ'); continue
                details=_detail_map(self._run(POLICY_DETAILS,ids=[pid]),(('evidence',list),('benefits',list),('regions',list),('institutions',list)))
                if pid not in details: partial=True; warnings.append('CATALOG_DETAIL_MISSING'); continue
                p=details[pid]
                if any(row.get(f)!=p.get(f) for f in POLICY_PREVIEW_FIELDS):
                    partial=True; warnings.append('CATALOG_CHANGED_DURING_READ'); continue
                h=policy_hit(row,as_of,p); enrich_policy_benefits(h)
                values={'policy_name':row['name'],'benefits':h['key_attributes']['benefits'],'application_period':p.get('application_period'),'application_status':h['availability'] if h['availability']!='unknown' else None,'application_method':p.get('application_method'),'application_url':h.get('application_url')}
                for f in ('policy_description','income_condition_note','application_start_date','application_end_date'):
                    values[f]=_date(p.get(f)) if f.endswith('_date') else p.get(f)
                if p.get('age_limit_flag')=='Y':
                    for f in ('min_age','max_age'):
                        v=p.get(f)
                        if type(v) is int and 0<v<=120: values[f]=v
                # Only an explicitly rolling classification with a matching live
                # source note may support an open period. Active alone is insufficient.
                period_source='application_period'
                if not values['application_period'] and policy_availability(p,as_of)==('active','business_period_note'):
                    values['application_period']=p['business_period_note']
                    period_source='business_period_note'
                label,ev,kind,source='YouthPolicy',p['evidence'],'policy_id','policy_record'
            for field in spec['fact_fields']:
                if len(facts)>=request['fact_limit']['max_records']: return facts,True,[*warnings,'FACT_RECORD_LIMIT']
                v=values.get(field)
                if v is None or v==[] or (isinstance(v,str) and not v.strip()): partial=True; continue
                ref=evidence_ref(label,pid,field,ev)
                if field=='rate_options': ref=property_ref('ProductDisclosure',row['disclosure']['disclosure_id'],'disclosure_id')
                if field=='benefits': ref=v[0]['evidence_ref']
                if field=='application_period':
                    ref=evidence_ref(label,pid,period_source,ev)
                if field=='application_status':
                    _, status_field = policy_availability(p, as_of)
                    ref=evidence_ref(label,pid,status_field,ev)
                if field=='institution_name': ref=property_ref('Institution',row['institution_id'],'institution_name')
                if field in ('product_name','policy_name'): ref=property_ref(label,pid,field)
                f={'fact_id':f'{kind}:{pid}:{field}','entity_ref':{'kind':kind,'id':pid},'field':field,'status':'verified','value':v,'source_kind':source,'evidence_ref':ref,'target_name':row['name']}
                if domain=='product' and row.get('institution_name'): f['institution_name']=row['institution_name']
                if domain=='policy' and target['kind']=='policy_id':
                    from agent.consultation.policy_identity import policy_label
                    if label_text:=policy_label(pid,row['name'],p.get('updated_at')):
                        f['institution_name']=label_text
                if h.get('as_of'): f['as_of']=h['as_of']
                if number(v): f['unit']='KRW' if field.endswith('_krw') else 'number'
                if not any(old['fact_id']==f['fact_id'] for old in facts): facts.append(f)
        return facts,partial,warnings

    def __call__(self, request):
        self.last_query_count=0; self.last_embedding_calls=0
        mode=request['search_spec']['mode']; hits=[]; facts=[]; partial=False; unsupported=False; warnings=[]
        try:
            if mode!='facts':
                limit=request['limit']
                if type(limit) is not int or not 1<=limit<=10: raise LiveSearchError('SEARCH_POOL_LIMIT_INVALID')
                if request['domain'] not in ('product','policy'): raise LiveSearchError('SEARCH_DOMAIN_INVALID')
                hits,partial,unsupported,warnings=(self._products(request) if request['domain']=='product' else self._policies(request))
            if mode=='facts' and request['domain']=='policy' and request['search_spec'].get('semantic_query') and not request['search_spec'].get('targets'):
                # Discovery is a fact investigation, never a recommendation. Even ended
                # records can be the relevant answer. Retrieve at most 3 exact policy IDs.
                discovered,p,_,w=self._policies({**request,'limit':3}); partial|=p; warnings+=w
                targets=[{'kind':'policy_id','id':h['source_id']} for h in discovered]
                if targets:
                    spec={k:v for k,v in request['search_spec'].items() if k!='semantic_query'};spec['targets']=targets
                    facts,p,w=self._facts({**request,'search_spec':spec});partial|=p;warnings+=w
                warnings.append('POLICY_FACT_DISCOVERY_APPROXIMATE')
            elif mode!='recommendations':
                facts,p,w=self._facts(request); partial|=p; warnings+=w
            if partial and mode!='facts' and hits: warnings.append('RETRIEVAL_PARTIAL')
            if any(r.startswith('neo4j:') for h in hits for r in h['evidence_refs']) or any(f.get('evidence_ref','').startswith('neo4j:') for f in facts): warnings.append('DIRECT_GRAPH_PROPERTY_EVIDENCE_REFS')
            return response(hits,facts,partial=partial or (unsupported and bool(facts)),unsupported=unsupported,warnings=warnings)
        except LiveSearchError: raise
        except Exception as exc:
            raise LiveSearchError('NEO4J_READ_FAILED:'+_db_error_code(exc)) from None


@lru_cache(maxsize=1)
def default_searcher():
    return Neo4jSearcher.from_env()


def live_search(request):
    return default_searcher()(request)
