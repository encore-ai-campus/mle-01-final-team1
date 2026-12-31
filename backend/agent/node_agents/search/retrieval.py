"""Bounded public retrieval orchestration; the existing Neo4j mapper is authoritative.

No profile data is included in keyword/identity Cypher parameters. Legacy structured
and vector paths are retained. A request-scoped cache holds validated public facts
only; the SearchAgent still emits the current task/run/revision envelope.
"""
from __future__ import annotations
from contextvars import ContextVar
from copy import deepcopy
from functools import lru_cache
from itertools import zip_longest
import json
import re
from threading import Lock
from time import monotonic
from weakref import WeakKeyDictionary

from agent.contracts.retrieval import normal_name, institution_key, route_for, discovery_requested, name_matches, lexical_requested
from agent.contracts.search_spec import normalize_spec, RECORDS, number
import agent.node_agents.search.neo4j_searcher as base
from agent.node_agents.search.validation import filter_and_order, validate_facts, enrich_policy_benefits
from agent.node_agents.search.policy_keywords import policies_with
from agent.node_agents.search.retrieval_stability import (
    POLICY_NATIONWIDE_REGION_MIN, VERIFIED_NATIONWIDE_POLICIES, _SIDO, known_benefit_conflict, local_only_policy, parent_city, profile_sido,
    region_info, region_sido, residence_unknown,
)

SCAN_CAP=5001
KEYWORD_POOL=40
# 지역 정책 채널: 사용자 지역에 걸린 정책 중 전국형을 빼고 의미 순으로 뽑는 후보 수.
# 한 시군구의 지역 정책은 100~170개 정도라 20개로는 관련 정책이 자주 잘렸다.
LOCAL_VECTOR_POOL=50
TAG_VECTOR_POOL=30
# 공식 정책 키워드가 맞는 정책을 질의 임베딩 유사도 순으로 돌려준다. 지역 코드도 함께 돌려 지역 적합성을 가른다.
POLICY_TAG_VECTOR = '''
MATCH (p:YouthPolicy) WHERE p.policy_id IN $ids AND p.semantic_embedding IS NOT NULL
OPTIONAL MATCH (p)-[:APPLIES_TO]->(r:Region)
WITH p, collect(DISTINCT r.region_code) AS codes
WITH p, codes, vector.similarity.cosine(p.semantic_embedding, $vector) AS score
RETURN p.policy_id AS id, p.policy_name AS name, p.age_limit_flag AS age_limit_flag,
       p.min_age AS min_age, p.max_age AS max_age,
       p.application_start_date AS application_start_date, p.application_end_date AS application_end_date,
       p.application_period_code AS application_period_code,
       p.business_start_date AS business_start_date, p.business_end_date AS business_end_date,
       p.application_period AS application_period,p.application_method AS application_method,
       p.business_period_note AS business_period_note,
       codes, score ORDER BY score DESC, id LIMIT $pool
'''
# 필수 키워드 문구별 재검색은 문구 4개까지만 한다(비교 질문도 보통 2~3개).
REQUIRED_PHRASE_RETRY_MAX=4
DISCOVERY_LIMIT=3
CACHE_TTL=300
PRODUCT_IDS=ContextVar('phase2_product_ids', default=None)


def _compact(expr):
    # All expressions and punctuation are server literals, never user-generated Cypher.
    result=f'toLower(coalesce({expr}, ""))'
    for ch in (' ', '\\t', '\\n', '(', ')', '[', ']', '{', '}', '（', '）', '·', 'ㆍ', '-', '_'):
        result=f'replace({result}, "{ch}", "")'
    return result


def _without_note(expr):
    # 이름 끝이 ')'이면 마지막 '(' 앞까지(끝 괄호 표기 제거). name_matches의 규칙과 같다.
    t=f'trim(coalesce({expr}, ""))'
    return (f'CASE WHEN {t} ENDS WITH ")" AND {t} CONTAINS "(" '
            f'THEN left({t}, size({t})-size(last(split({t}, "(")))-1) ELSE {t} END')


# Label-bounded, read-only fallback: limit nodes BEFORE text/relationship work.
# Always expose limited coverage. No claim of exhaustive absence or auto-link if capped.
NAME_QUERIES={
    'product': f'''MATCH (p:FinancialProduct) WITH p LIMIT $scan_cap
WITH collect(p) AS pool
CALL {{ WITH pool UNWIND pool AS p
 MATCH (p)-[:OFFERED_BY]->(i:Institution)
 WITH p,i,{_compact('p.product_name')} AS n,{_compact(_without_note('p.product_name'))} AS b,{_compact('i.institution_name')} AS inst
 WHERE n<>'' AND (n CONTAINS $name OR $name CONTAINS n OR (b<>'' AND $name CONTAINS b))
 AND ($institution='' OR inst CONTAINS $institution OR $institution CONTAINS inst)
 RETURN collect(DISTINCT {{id:p.product_id,name:p.product_name,institution_name:i.institution_name}})[..4] AS rows }}
RETURN size(pool) AS scanned,rows''',
    'policy': f'''MATCH (p:YouthPolicy) WITH p LIMIT $scan_cap
WITH collect(p) AS pool
CALL {{ WITH pool UNWIND pool AS p
 WITH p,{_compact('p.policy_name')} AS n,{_compact(_without_note('p.policy_name'))} AS b
 WHERE n<>'' AND (n CONTAINS $name OR $name CONTAINS n OR (b<>'' AND $name CONTAINS b))
 AND (size($codes)=0 OR EXISTS {{ MATCH (p)-[:APPLIES_TO]->(r:Region) WHERE r.region_code IN $codes }})
 RETURN collect(DISTINCT {{id:p.policy_id,name:p.policy_name}})[..4] AS rows }}
RETURN size(pool) AS scanned,rows''',
}

_POLICY_TEXT="coalesce(p.policy_name,'')+' '+coalesce(p.policy_description,'')+' '+coalesce(p.income_condition_note,'')+' '+coalesce(p.application_period,'')"
_PRODUCT_TEXT="coalesce(p.product_name,'')+' '+coalesce(i.institution_name,'')+' '+coalesce(p.eligible_member,'')+' '+coalesce(p.special_condition,'')+' '+coalesce(p.additional_note,'')"
KEYWORD_QUERIES={
 'policy':f'''MATCH (p:YouthPolicy) WITH p LIMIT $scan_cap
WITH collect(p) AS pool
CALL {{ WITH pool UNWIND pool AS p
 OPTIONAL MATCH (p)-[:APPLIES_TO]->(r:Region)
 WITH p,collect(DISTINCT r.region_code) AS codes
 WITH p,codes,{_compact(_POLICY_TEXT)} AS txt,{_compact('p.policy_name')} AS title
 WITH p,codes,txt,title,
   CASE WHEN any(c IN codes WHERE c IN $local_codes) THEN 0
        WHEN p.policy_id IN $national_policy_ids THEN 2
        WHEN any(t IN $regions WHERE title CONTAINS t OR txt CONTAINS t) THEN 1
        WHEN any(c IN codes WHERE c IN $national_codes) THEN 2 ELSE 3 END AS area
 WHERE ($regions=[] OR area<3)
 AND all(k IN $required WHERE txt CONTAINS k)
 AND ($required<>[] OR $preferred=[] OR any(k IN $preferred WHERE txt CONTAINS k))
 WITH p,codes,area, size([k IN $preferred WHERE txt CONTAINS k])+2*size([k IN $required+$preferred WHERE title CONTAINS k])
   +4*size([k IN $boost WHERE title CONTAINS k OR txt CONTAINS k]) AS rank,
 size([k IN $excluded WHERE txt CONTAINS k]) AS excluded
 ORDER BY area,rank DESC,excluded,p.policy_id LIMIT $pool_limit
 RETURN collect({{id:p.policy_id,name:p.policy_name,age_limit_flag:p.age_limit_flag,min_age:p.min_age,max_age:p.max_age,
 application_start_date:p.application_start_date,application_end_date:p.application_end_date,
 application_period_code:p.application_period_code,
 business_start_date:p.business_start_date,business_end_date:p.business_end_date,
 application_period:p.application_period,application_method:p.application_method,
 business_period_note:p.business_period_note,area:area}}) AS rows }}
RETURN size(pool) AS scanned,rows''',
 'product':f'''MATCH (p:FinancialProduct) WITH p LIMIT $scan_cap
WITH collect(p) AS pool
CALL {{ WITH pool UNWIND pool AS p
 MATCH (p)-[:OFFERED_BY]->(i:Institution)
 MATCH (p)-[:HAS_PRODUCT_TYPE]->(t:ProductType)
 WHERE t.product_type_code IN $kinds
 WITH p,{_compact(_PRODUCT_TEXT)} AS txt,{_compact('p.product_name')} AS title
 WHERE all(k IN $required WHERE txt CONTAINS k)
 AND ($required<>[] OR $preferred=[] OR any(k IN $preferred WHERE txt CONTAINS k))
 WITH p,size([k IN $preferred WHERE txt CONTAINS k])+2*size([k IN $required+$preferred WHERE title CONTAINS k]) AS rank,
 size([k IN $excluded WHERE txt CONTAINS k]) AS excluded
 ORDER BY rank DESC,excluded,p.product_id LIMIT $pool_limit
 RETURN collect(DISTINCT {{id:p.product_id,name:p.product_name}}) AS rows }}
RETURN size(pool) AS scanned,rows''',
}

# One product scan restricted to IDs found by keyword; the existing option/rate
# selection and evidence checks still run inside _products, including hard filters.
RESTRICTED_PRODUCT_SCAN=base.PRODUCT_SCAN.replace('WHERE t.product_type_code IN $kinds',
    'WHERE t.product_type_code IN $kinds AND p.product_id IN $phase2_ids',1)
assert RESTRICTED_PRODUCT_SCAN!=base.PRODUCT_SCAN


def _budget():
    from agent.graph.execution_policy import current_budget
    return current_budget()


def _ensure_time():
    b=_budget()
    if b is not None:
        b.ensure_time()
        if not b.can_work(min_seconds=1,min_calls=0):raise base.LiveSearchError('SEARCH_WORK_BUDGET_EXHAUSTED')


def _note(code, **fields):
    b=_budget()
    if b is not None: b.note(code, **fields)


def _dedup(rows):
    good={};bad=set()
    for row in rows:
        if not isinstance(row,dict) or not isinstance(row.get('id'),str) or not row['id'] or not isinstance(row.get('name'),str) or not row['name']:
            continue
        pid=row['id']
        if pid in good and good[pid]!=row: bad.add(pid)
        else: good[pid]=row
    return [v for k,v in good.items() if k not in bad],bool(bad)


def fuse_rankings(*channels):
    """RRF on exact public IDs only. Never merge facts, rate options or disclosures."""
    scores={}
    for channel in channels:
        for rank, pid in enumerate(dict.fromkeys(channel),1): scores[pid]=scores.get(pid,0)+1/(60+rank)
    return sorted(scores,key=lambda x:(-scores[x],x))


_DISTRICT_SUFFIXES = ('시', '군', '구')


def _district_matches(terms, book):
    """terms가 가리키는 (코드, 시도, 시군구) 목록과 코드별 (시도, 시군구)."""
    name = normal_name(' '.join(terms))
    entries = {}
    matched = []
    for code,entry in (book or {}).get('regions',{}).items():
        sido=entry.get('sido','');district=entry.get('sigungu','')
        sido=region_sido(sido,district,terms[0])
        entries[code] = (sido, district)
        if name in (normal_name(sido+' '+district), normal_name(district)) or (len(terms)==1 and normal_name(sido)==name):
            matched.append((code, sido, district))
    return matched, entries


def region_terms(regions,book):
    labels=set();local=set();national=set((book or {}).get('nationwide_codes',[])) if regions else set()
    for raw in regions:
        terms = raw.split()
        if not terms:
            continue
        terms[0] = _SIDO.get(terms[0], terms[0])
        labels.add(normal_name(' '.join(terms)))
        matched, entries = _district_matches(terms, book)
        last = terms[-1]
        if not matched and len(last) >= 2 and not last.endswith(_DISTRICT_SUFFIXES):
            # "용인"처럼 시·군·구를 뺀 이름. 붙여서 한 시도의 시군구로만 맞으면 그 지역으로 본다.
            # 여러 시도에 같은 이름이 있으면("고성" → 강원·경남 고성군) 어느 쪽인지 모르므로 맞추지 않는다.
            for suffix in _DISTRICT_SUFFIXES:
                found, found_entries = _district_matches([*terms[:-1], last + suffix], book)
                if found and len({sido for _, sido, _ in found}) == 1:
                    matched, entries, terms = found, found_entries, [*terms[:-1], last + suffix]
                    break
        if len(terms)>1 and terms[-1].endswith(_DISTRICT_SUFFIXES) and len(terms[-1])>=2: labels.add(normal_name(terms[-1]))
        if terms[-1] != last: labels.add(normal_name(terms[-1]))
        requested_districts = set()
        requested_parents = set()
        for code, sido, district in matched:
            local.add(code)
            requested_districts.add((sido, district))
            if city := parent_city(district):
                requested_parents.add((sido, city))
        # City searches include their boroughs. Borough searches include city-wide
        # policies without expanding through the parent to sibling boroughs.
        local.update(code for code, (sido, district) in entries.items()
                     if (sido, district) in requested_parents
                     or (sido, parent_city(district)) in requested_districts)
    return sorted(t for t in labels if t),sorted(local),sorted(national)


def region_prefix(name, book):
    """정책명 앞의 지역 단어("아산 청년내일카드", "충남 아산 …")를 (원문 지역, 지역 코드, 나머지 이름)으로 나눈다.

    지역 코드표로 시도·시군구가 확인되는 앞 단어(1~2개)만 인정한다. 나머지 이름이 없으면 나누지 않는다.
    """
    words = name.split() if isinstance(name, str) else []
    for size in (2, 1):
        if len(words) <= size:
            continue
        prefix = ' '.join(words[:size])
        _, local, _ = region_terms([prefix], book)
        if local:
            return prefix, local, ' '.join(words[size:])
    return None


def region_label(prefix, codes, book):
    """확인된 지역 코드의 이름("충청남도 아산시"). 사용자가 쓴 줄임말이 이름에 없으면 괄호로 덧붙인다."""
    entries = {(entry.get('sido', ''), entry.get('sigungu', ''))
               for code, entry in (book or {}).get('regions', {}).items() if code in set(codes)}
    sidos = {region_sido(sido, district, '') for sido, district in entries}
    label = ''
    if len(entries) == 1:
        label = ' '.join(x for x in next(iter(entries)) if x)
    elif len(sidos) == 1:
        label = next(iter(sidos))
    if not label:
        return prefix
    return label if normal_name(prefix) in institution_key(label) else f'{label} ({prefix})'


def with_region_label(current, label):
    if not isinstance(current, str) or not current.strip():
        return label
    return current if normal_name(label) in institution_key(current) else f'{current[:60]} · {label}'


def _keywords(spec, domain=None):
    r=spec.get('retrieval') or {}; groups=r.get('keywords') or {}
    result={k:list(dict.fromkeys(normal_name(t) for t in groups.get(k,[]) if normal_name(t))) for k in ('required','preferred','excluded')}
    if domain=='policy' and r.get('target_regions'):
        # The graph relation carries geography; policy prose need not repeat it.
        locations=set()
        for region in r['target_regions']:
            parts=region.split()
            locations.add(normal_name(region))
            locations.update(normal_name(part) for part in parts)
            if parts and parts[0] in {'서울','서울특별시'}:
                locations.update({'서울','서울특별시'})
                locations.add(normal_name('서울특별시 '+' '.join(parts[1:])))
        result['required']=[term for term in result['required'] if term not in locations]
        result['preferred']=[term for term in result['preferred'] if term not in locations]
    return result


def _required_phrase_words(spec):
    """필수 키워드 문구마다 띄어쓰기 단위 단어 목록을 돌려준다.

    키워드 검색은 공백을 지운 원문에 문구가 통째로 들어 있어야 맞는다. 사람이 쓰는
    "애큐온 처음만난예금"은 카탈로그에 "처음만난예금 / 애큐온저축은행" 순서로 있어
    붙인 문구로는 맞지 않는다. 단어 단위로 나눠야 순서·띄어쓰기 차이를 넘는다.
    """
    groups=((spec.get('retrieval') or {}).get('keywords') or {}).get('required',[])
    phrases=[]
    for term in groups:
        words=list(dict.fromkeys(w for w in (normal_name(x) for x in str(term).split()) if w))
        if words and words not in phrases:phrases.append(words)
    return phrases


def _interleave(*lists):
    """여러 결과 목록을 번갈아 합친다. 비교 대상마다 후보가 앞쪽에 오게 한다."""
    out=[]
    for row in (r for group in zip_longest(*lists) for r in group if r is not None):
        if row not in out:out.append(row)
    return out


def _policy_boost(spec):
    """Rank explicit housing intent without making it an eligibility filter."""
    query=normal_name(spec.get('semantic_query'))
    if '전월세' in query:return ['전월세']
    return [term for term in ('월세','전세','안심계약') if term in query]


def _fallback_words(query):
    # Semantic query is already a public search concept. Do not copy the full
    # user query or profile. Ignore numbers, short words and generic filler.
    stop={'정책','청년','지원','추천','대상','신청','가능','관련','찾아','알려','조건','혜택','대한','위한','받을','현재'}
    return list(dict.fromkeys(w for w in re.findall(r'[가-힣A-Za-z]{2,20}',query or '') if w not in stop))[:5]


def _request_key(request):
    spec=request['search_spec']; targets=spec.get('targets') or []
    if spec.get('mode')!='facts' or not targets or any(t.get('kind') in RECORDS for t in targets): return None
    if any(t.get('kind') not in {request['domain']+'_id',request['domain']+'_name'} for t in targets): return None
    # Exclude private profile entirely. Exact public fact semantics do not use it.
    semantic={'mode':'facts','targets':targets,'fact_fields':sorted(spec['fact_fields']),
              'temporal_scope':(spec.get('retrieval') or {}).get('temporal_scope','include_expired')}
    return json.dumps({'domain':request['domain'],'as_of':request['as_of'],'spec':semantic,
        'fact_limit':request.get('fact_limit')},sort_keys=True,ensure_ascii=False,separators=(',',':'))


_CACHES=WeakKeyDictionary();_CACHE_LOCK=Lock()


def _cache_get(key):
    b=_budget()
    if b is None or key is None:return None
    with _CACHE_LOCK:
        try: entry=_CACHES.get(b,{}).get(key)
        except TypeError:return None
        if entry and monotonic()-entry[0]<CACHE_TTL:return deepcopy(entry[1])
    return None


def _cache_put(key, result):
    b=_budget()
    if b is None or key is None:return
    with _CACHE_LOCK:
        try: cache=_CACHES.setdefault(b,{})
        except TypeError:return
        if len(cache)>=24:cache.pop(next(iter(cache)))
        cache[key]=(monotonic(),deepcopy(result))


class Phase2Neo4jSearcher(base.Neo4jSearcher):
    """Same SearchRequest/Response as v1, including identical public evidence mapper."""
    def _run(self,query,**params):
        _ensure_time()
        ids=PRODUCT_IDS.get()
        if ids is not None and query==base.PRODUCT_SCAN and params.get('target_id') is None and params.get('target_name') is None:
            query=RESTRICTED_PRODUCT_SCAN;params['phase2_ids']=ids
        budget=_budget()
        if budget is None:return super()._run(query,**params)
        from neo4j import READ_ACCESS, unit_of_work
        timeout=min(25.0,max(1.0,budget.planning_capacity()['work_seconds']))
        options={'default_access_mode':READ_ACCESS}
        if self.database:options['database']=self.database
        @unit_of_work(timeout=timeout)
        def read(tx):
            _ensure_time()
            self.last_query_count+=1
            return [base._plain(dict(row)) for row in tx.run(query,params)]
        with self.driver.session(**options) as session:return session.execute_read(read)

    def _identify(self,domain,target):
        candidates,status=self._identify_name(domain,target)
        if domain!='policy' or status not in ('not_found','ambiguous'):return candidates,status
        # "아산 청년내일카드"처럼 정책명 앞에 지역을 붙여 부르면 카탈로그 이름("청년내일카드 사업")에
        # 들어 있지 않아 찾지 못한다. 앞 단어가 지역 코드표로 확인되면 그 지역에 적용되는 정책 중에서
        # 나머지 이름으로 다시 찾는다. 하나로 정해질 때만 인정한다.
        found=region_prefix(target.get('name'),self.region_codebook)
        if not found:return candidates,status
        prefix,codes,rest=found
        retry,retry_status=self._identify_name(domain,{**target,'name':rest},codes=codes)
        if retry_status!='matched':return candidates,status
        label=region_label(prefix,codes,self.region_codebook)
        return [{**retry[0],'region_label':label}],'matched'

    def _identify_name(self,domain,target,*,codes=()):
        if not normal_name(target.get('name')):return [],'unavailable'
        params={'codes':sorted(codes)} if domain=='policy' else {}
        rows=self._run(NAME_QUERIES[domain],scan_cap=SCAN_CAP,name=normal_name(target['name']),institution=institution_key(target.get('institution_name')),**params)
        if len(rows)!=1 or type(rows[0].get('scanned')) is not int or not isinstance(rows[0].get('rows'),list):
            return [],'unavailable'
        candidates=[r for r in rows[0]['rows'] if isinstance(r,dict) and isinstance(r.get('id'),str) and isinstance(r.get('name'),str)]
        # 이름이 그대로 같은 레코드를 먼저 고른다("3-UP정기예금"이 "…(모바일)"과 모호해지지 않게).
        # 없을 때만 끝의 괄호 표기를 뺀 이름으로 고른다("처음만난예금" → "처음만난예금(모바일전용)").
        found=lambda strict:[r for r in candidates if name_matches(target,{'target_name':r['name'],'institution_name':r.get('institution_name')},strict=strict)]
        exact=found(True) or found(False)
        if rows[0]['scanned']>=SCAN_CAP:return candidates[:3],'unavailable'
        if len(exact)==1 and len(candidates)<4:return exact,'matched'
        if candidates:return candidates[:3],'ambiguous'
        return [],'not_found'

    def _facts(self,request):
        spec=request['search_spec'];domain=request['domain'];facts=[];warnings=[];partial=False
        for target in spec.get('targets',[]):
            if target['kind'] in RECORDS:continue
            remaining=request['fact_limit']['max_records']-len(facts)
            if remaining<=0:return facts,True,[*warnings,'FACT_RECORD_LIMIT']
            one={**request,'search_spec':{**spec,'targets':[target]},'fact_limit':{**request['fact_limit'],'max_records':remaining}}
            f,p,w=super()._facts(one)
            # A name-only fallback is useful only when the direct lookup could
            # not identify a record. Exact IDs never trigger ANN/keyword.
            if not f and target['kind'].endswith('_name') and 'FACT_TARGET_MISSING_OR_AMBIGUOUS' in w:
                try:candidates,status=self._identify(domain,target)
                except Exception:candidates,status=[],'unavailable'
                self._stats.identification={'status':status,'candidates':deepcopy(candidates)}
                if status=='matched':
                    exact={'kind':domain+'_id','id':candidates[0]['id']}
                    f,p2,w2=super()._facts({**one,'search_spec':{**one['search_spec'],'targets':[exact]}})
                    if label:=candidates[0].get('region_label'):
                        # 지역 코드로 확인한 적용 지역을 기관 표기에 붙인다. 이후 검증·완료 판정도 같은
                        # 이름 규칙("지역 줄임말 + 정책명")으로 원래 이름과 맞춰 본다.
                        f=[{**x,'institution_name':with_region_label(x.get('institution_name'),label)} for x in f]
                    # Validate original name/institution and returned public ID.
                    if f and all(name_matches(target,x) and x.get('entity_ref',{}).get('id')==exact['id'] for x in f):
                        p=p2;w=[x for x in w if x!='FACT_TARGET_MISSING_OR_AMBIGUOUS']+w2+['FACT_TARGET_NORMALIZED_MATCH']
                    else:f=[];p=True;w+=w2+['FACT_TARGET_NORMALIZED_UNVERIFIED']
                else:p=True;w.append('FACT_TARGET_'+status.upper())
            for row in f:
                old=next((x for x in facts if x['fact_id']==row['fact_id']),None)
                if old is None:facts.append(row)
                elif old!=row:
                    old.update(status='conflicting',value=None);p=True;w.append('FACT_DUPLICATE_CONFLICT')
            partial|=p;warnings.extend(w)
        return facts,partial,warnings

    def _lexical_rows(self,request):
        spec=request['search_spec'];domain=request['domain'];r=spec.get('retrieval') or {}
        terms,local_codes,national_codes=region_terms(r.get('target_regions',[]),self.region_codebook)
        params={**_keywords(spec,domain),'scan_cap':SCAN_CAP,'pool_limit':KEYWORD_POOL+1,'regions':terms,
                'local_codes':local_codes,'national_codes':national_codes,'kinds':spec.get('product_types') or ['deposit','savings','loan']}
        if domain=='policy':
            params['boost']=_policy_boost(spec)
            params['national_policy_ids']=list(VERIFIED_NATIONWIDE_POLICIES) if local_codes else []
        result=self._run(KEYWORD_QUERIES[domain],**params)
        if len(result)!=1 or not isinstance(result[0].get('rows'),list) or type(result[0].get('scanned')) is not int:
            raise base.LiveSearchError('KEYWORD_RESPONSE_INVALID')
        rows,conflict=_dedup(result[0]['rows']);warnings=['KEYWORD_LABEL_SCAN_BOUNDED']
        # 정책의 지역명 제외 등 기존 키워드 정규화를 단어 목록에도 똑같이 적용한다.
        phrases=[]
        for words in _required_phrase_words(spec):
            kept=_keywords({**spec,'retrieval':{**r,'keywords':{'required':words}}},domain)['required']
            if kept and kept not in phrases:phrases.append(kept)
        if not rows and params['required'] and phrases and phrases!=[[w] for w in params['required']]:
            # 붙인 문구가 맞지 않으면 문구별로 "단어가 모두 들어 있는" 조건으로 다시 찾는다.
            # 문구가 여럿이면(비교 질문) 모두 만족(AND)이 아니라 어느 한 문구(OR)로 찾는다.
            found=[]
            for words in phrases[:REQUIRED_PHRASE_RETRY_MAX]:
                retry=self._run(KEYWORD_QUERIES[domain],**{**params,'required':words})
                if len(retry)==1 and isinstance(retry[0].get('rows'),list) and type(retry[0].get('scanned')) is int:
                    part,more_conflict=_dedup(retry[0]['rows']);conflict|=more_conflict;found.append(part)
            rows=_interleave(*found)[:KEYWORD_POOL+1]
            if rows:warnings.append('KEYWORD_REQUIRED_MATCHED_BY_WORDS' if len(phrases)==1 else 'KEYWORD_REQUIRED_ANY_PHRASE')
        if domain=='policy' and not rows and params['required']:
            # Discovery may recover from an overly literal planner phrase. The
            # recovered pool remains unverified until normal detail/review gates.
            relaxed={**params,'required':[],
                     'preferred':list(dict.fromkeys([*params['required'],*params['preferred'],*params['boost']]))}
            retry=self._run(KEYWORD_QUERIES[domain],**relaxed)
            if len(retry)==1 and isinstance(retry[0].get('rows'),list) and type(retry[0].get('scanned')) is int:
                rows,more_conflict=_dedup(retry[0]['rows'])
                conflict|=more_conflict
                warnings.append('POLICY_KEYWORD_RELAXED_FOR_REVIEW')
        partial=conflict or result[0]['scanned']>=SCAN_CAP or len(rows)>KEYWORD_POOL
        partial|='POLICY_KEYWORD_RELAXED_FOR_REVIEW' in warnings
        if partial:warnings.append('KEYWORD_POOL_LIMITED')
        if terms and not local_codes:warnings.append('REGION_TARGET_TEXT_ONLY_UNVERIFIED');partial=True
        if terms:warnings.append('REGION_TARGET_NOT_RESIDENCE_ELIGIBILITY')
        _note('SEARCH_KEYWORD',domain=domain,count=min(len(rows),KEYWORD_POOL),limited=partial)
        return rows[:KEYWORD_POOL],partial,warnings

    def _vector_rows(self,spec,unknown_residence=False):
        if not self._embedding_checked:
            with self._embedding_lock:
                if not self._embedding_checked:
                    if self._run(base.POLICY_MODEL)!=[{'model':base.EMBEDDING_MODEL,'dimensions':base.DIMENSIONS}]:raise base.LiveSearchError('POLICY_EMBEDDING_MODEL_OR_DIMENSION_MISMATCH')
                    self._embedding_checked=True
        _ensure_time();self.last_embedding_calls+=1;vector=self.embed(spec['semantic_query'])
        if not isinstance(vector,list) or len(vector)!=base.DIMENSIONS or not all(number(v) for v in vector) or not any(vector):raise base.LiveSearchError('INVALID_POLICY_QUERY_VECTOR')
        self._stats.query_vector=vector  # 지역 정책 채널이 같은 질의 임베딩을 다시 쓴다.
        if unknown_residence:
            # 사는 곳을 모르면 지역 한정 정책은 어차피 빠지므로, 전국형 정책만 읽어 후보가 비지 않게 한다.
            rows,conflict=_dedup(self._run(base.POLICY_NATIONWIDE_VECTOR,vector=vector,pool=50,
                                           nationwide_min=POLICY_NATIONWIDE_REGION_MIN,
                                           verified_ids=sorted(VERIFIED_NATIONWIDE_POLICIES),
                                           nationwide_codes=list((self.region_codebook or {}).get('nationwide_codes',[]))))
        else:
            rows,conflict=_dedup(self._run(base.POLICY_VECTOR,index=base.VECTOR_INDEX,pool=50,vector=vector))
        return [r for r in rows if number(r.get('score'))],conflict

    def _local_vector_rows(self,codes):
        """사용자 지역의 지역 정책(전국형 제외)을 질의 임베딩 유사도 순으로 돌려준다."""
        vector=getattr(self._stats,'query_vector',None)
        if not codes or not vector:return [],False
        rows,conflict=_dedup(self._run(base.POLICY_LOCAL_VECTOR,codes=list(codes),vector=vector,
                                       nationwide_min=POLICY_NATIONWIDE_REGION_MIN,pool=LOCAL_VECTOR_POOL))
        return [r for r in rows if number(r.get('score'))],conflict

    def _tag_vector_rows(self,ids,codes,unknown_residence):
        """공식 정책 키워드가 맞는 정책 채널. 사용자 지역 정책은 지역 일치(0), 전국형은 2로 두고,
        다른 지역 한정 정책은 넣지 않는다(사는 곳을 모르면 지역 한정 정책은 모두 뺀다)."""
        vector=getattr(self._stats,'query_vector',None)
        if not ids or not vector:return [],{},False
        # 지역으로 거른 뒤에 상위 TAG_VECTOR_POOL개를 남긴다. 먼저 자르면 지역 정책만 남아 채널이 빌 수 있다.
        rows,conflict=_dedup(self._run(POLICY_TAG_VECTOR,ids=list(ids),vector=vector,pool=len(ids)))
        national=set((self.region_codebook or {}).get('nationwide_codes',[]));out=[];area={}
        for row in rows:
            if not number(row.get('score')):continue
            row={**row};found=set(row.pop('codes',None) or [])
            nationwide=(not found or len(found)>=POLICY_NATIONWIDE_REGION_MIN
                        or row['id'] in VERIFIED_NATIONWIDE_POLICIES or bool(found&national))
            if codes and found&set(codes):area[row['id']]=0
            elif nationwide:area[row['id']]=2
            elif codes or unknown_residence:continue
            else:area[row['id']]=3
            out.append(row)
            if len(out)>=TAG_VECTOR_POOL:break
        return out,area,conflict

    def _residence_codes(self,request):
        """Region codes of the stated residence district for a recommendation search.

        Without a planner-written target region, a plain semantic search only sees the
        nationwide ANN top, where local policies of the user's own district never appear.
        The district must resolve through the verified codebook; nothing is guessed."""
        spec=request['search_spec'];profile=request.get('profile_view') or {}
        if spec.get('mode')!='recommendations' or spec.get('targets') or not self.region_codebook:return []
        district=(profile.get('basic_profile') or {}).get('region_sigungu')
        sido=profile_sido(profile,self.region_codebook)
        if not (isinstance(district,str) and district.strip() and isinstance(sido,str) and sido.strip()):return []
        return region_terms([f'{sido.strip()} {district.strip()}'],self.region_codebook)[1]

    def _policy_lexical(self,request,route,residence_codes=()):
        spec=request['search_spec'];limit=request['limit'];warnings=[];partial=False;kw=[];vector=[];errors=0
        terms=_keywords(spec,'policy')
        # 지역만 있고 검색어가 없는 키워드 조회는 지역에 걸리는 정책을 ID 순으로 돌려줄 뿐이라 순위 근거가 없다.
        # (전국 정책은 모든 시군구 코드를 가져 지역 일치 1순위가 된다.) hybrid에서는 의미 검색 순위만 쓰고,
        # 지역 적합성은 아래 상세 조회에서 벡터 후보의 실제 지역 코드로 검증한다.
        skip_keyword=route=='hybrid' and not (terms['required'] or terms['preferred'] or _policy_boost(spec))
        channels=(0 if skip_keyword else 1)+(route=='hybrid')
        if skip_keyword:
            warnings.append('POLICY_REGION_ONLY_KEYWORD_SKIPPED')
            if (spec.get('retrieval') or {}).get('target_regions'):warnings.append('REGION_TARGET_NOT_RESIDENCE_ELIGIBILITY')
        else:
            try:kw,partial,warnings=self._lexical_rows(request)
            except Exception:errors+=1;partial=True;warnings=['KEYWORD_CHANNEL_FAILED']
        self._stats.query_vector=None  # 이전 요청의 임베딩을 지역 채널이 쓰지 않게 비운다.
        if route=='hybrid':
            try:
                unknown=residence_unknown(request['profile_view'],spec)
                vector,conflict=self._vector_rows(spec,unknown);partial|=conflict
                if unknown:warnings.append('POLICY_NATIONWIDE_CHANNEL')
            except Exception:errors+=1;partial=True;warnings.append('POLICY_VECTOR_CHANNEL_FAILED')
        if errors==channels:raise base.LiveSearchError('ALL_REQUESTED_SEARCH_CHANNELS_FAILED')
        required_keywords = bool(_keywords(spec,'policy')['required'])
        target_regions = (spec.get('retrieval') or {}).get('target_regions') or []
        _, local_codes, national_codes = region_terms(target_regions, self.region_codebook)
        allowed_codes = set(local_codes) | set(national_codes)
        # 전체 ANN 상위 50개는 전국 정책이 차지해 지역 정책이 후보에 오르지 못한다.
        # 지역이 코드로 확인되면 그 지역의 지역 정책을 따로 의미 순으로 뽑아 합친다.
        local=[]
        # A residence district only adds its local candidates. It is not a target region:
        # no region-first sorting or exclusion; region_match still verifies each hit.
        channel_codes=local_codes or list(residence_codes)
        if route=='hybrid' and channel_codes:
            if not local_codes:warnings.append('POLICY_RESIDENCE_LOCAL_CHANNEL')
            try:
                local,conflict=self._local_vector_rows(channel_codes);partial|=conflict
            except Exception:partial=True;warnings.append('POLICY_LOCAL_VECTOR_CHANNEL_FAILED')

        # 검색 계획이 고른 공식 정책 키워드(출산·장기미취업청년 등)가 붙은 정책을 채널 하나로 더한다.
        # 의미 검색만으로는 이런 정책이 상위 후보에 들지 못한다. 순위는 같은 질의 임베딩 유사도다.
        tag=[];tag_area={}
        tag_ids=policies_with([*terms['required'],*terms['preferred']]) if route=='hybrid' else []
        if tag_ids:
            try:
                tag,tag_area,conflict=self._tag_vector_rows(tag_ids,channel_codes,residence_unknown(request['profile_view'],spec));partial|=conflict
                if tag:warnings.append('POLICY_KEYWORD_TAG_CHANNEL')
            except Exception:partial=True;warnings.append('POLICY_KEYWORD_TAG_CHANNEL_FAILED')
        ids = fuse_rankings(
            [r['id'] for r in kw],
            [r['id'] for r in vector],
            [r['id'] for r in local],
            [r['id'] for r in tag],
        )
        kwmap = {r['id']: r for r in kw}
        vecmap = {r['id']: r for r in vector}
        localmap = {r['id']: r for r in local}
        for pid, row in localmap.items():
            vecmap.setdefault(pid, row)
        for row in tag:
            vecmap.setdefault(row['id'], row)
        # 지역 정책 채널 후보는 그래프에서 지역 일치가 확인된 정책이라 지역 일치(area 0)로 본다.
        def area(pid, default):
            if pid in kwmap: return kwmap[pid].get('area', default)
            if pid in localmap: return 0
            return tag_area.get(pid, default)

        # 필수 키워드는 기존처럼 유지한다.
        # 지역 조건만으로 벡터 후보를 제거하지 않는다.
        # 지역 적합성은 아래 상세 조회 결과로 검증한다.
        if required_keywords:
            ids = [pid for pid in ids if pid in kwmap]
        if (spec.get('retrieval') or {}).get('target_regions'):
            ids.sort(key=lambda x:area(x,3))
        if not ids:return [],partial,False,warnings
        fields=base.POLICY_PREVIEW_FIELDS
        valid=[]
        for pid in ids:
            a=kwmap.get(pid);b=vecmap.get(pid)
            if a and b and any(a.get(k)!=b.get(k) for k in fields):partial=True;warnings.append('CATALOG_CHANGED_DURING_READ');continue
            valid.append(pid)
        # 지역 정책 채널 후보는 앞에 정렬되므로 공용 상세 조회 상한을 쓰지 않게 한다.
        # 그래야 키워드·전국 벡터 후보 자리가 지역 채널 크기와 관계없이 유지된다.
        ids=valid[:base.POLICY_DETAIL_MAX+len(localmap)+len(tag)]
        details=base._detail_map(self._run(base.POLICY_DETAILS,ids=ids),(('evidence',list),('benefits',list),('regions',list),('institutions',list))) if ids else {}
        hits=[]
        # 사는 곳을 모르면 지역 한정 정책은 신청할 수 있는지부터 알 수 없어 추천 후보에서 뺀다.
        unknown_residence=residence_unknown(request['profile_view'],spec)
        for rank,pid in enumerate(ids):
            detail=details.get(pid);row={**(kwmap.get(pid) or vecmap.get(pid))}
            if not detail or any(row.get(k)!=detail.get(k) for k in fields):partial=True;warnings.append('CATALOG_DETAIL_MISSING_OR_CHANGED');continue
            if pid in vecmap:row['score']=vecmap[pid]['score']
            hit=base.policy_hit(row,request['as_of'],detail);enrich_policy_benefits(hit)
            if unknown_residence and local_only_policy(hit['key_attributes'],pid,self.region_codebook):
                if 'POLICY_LOCAL_SKIPPED_RESIDENCE_UNKNOWN' not in warnings:warnings.append('POLICY_LOCAL_SKIPPED_RESIDENCE_UNKNOWN')
                continue
            verified_nationwide = bool(local_codes) and pid in VERIFIED_NATIONWIDE_POLICIES
            # 키워드에서 찾지 못한 벡터 후보는
            # Neo4j의 실제 지역 관계로 검증한다.
            if target_regions and pid not in kwmap and not verified_nationwide:
                policy_codes = set(
                    hit['key_attributes'].get('region_codes') or []
                )

                # 코드 매핑이 없으면 지역 적합성을 미확인으로 남긴다.
                # 검증된 코드가 양쪽에 있고 서로 다를 때만 제외한다.
                if not allowed_codes or not policy_codes:
                    partial=True
                    warnings.append('POLICY_REGION_CODE_MAPPING_UNVERIFIED')
                elif not (allowed_codes & policy_codes):
                    continue
            if known_benefit_conflict(hit,spec):continue
            info=region_info(hit['key_attributes'].get('region_codes',[]),request['profile_view'],self.region_codebook,policy_id=pid)
            if info:hit['key_attributes']['region_match']=info
            hit['key_attributes']['retrieval_rank']=rank
            if target_regions:
                target_area = area(pid, 2 if verified_nationwide else None)
                hit['key_attributes']['retrieval_target_area']={0:'graph_local',1:'text_hint',2:'graph_nationwide'}.get(target_area,'unverified')
            hit['eligibility']=base._eligibility(hit,request['profile_view']);hits.append(base._clean(hit))
        ordered,unknown,_=filter_and_order(hits,spec,'policy');partial|=bool(unknown)
        # 순위대로 자른 검토 예산은 기본 검색기와 같이 경고만 남긴다. 검토가 끝난 뒤 후보가 모자라는지는
        # 검색 엔진이 선택 결과로 판단한다(전부 잘려 하나도 못 고르면 그때 partial).
        if len(ordered)>limit or len(valid)>len(ids):
            warnings.append('POLICY_REVIEW_POOL_LIMITED')
            # 상세 조회 상한 밖 후보가 남았는데 통과한 후보가 없으면 '없음'으로 단정하지 않는다.
            if not ordered:partial=True
        return ordered[:limit],partial,False,[*warnings,'SEARCH_ROUTE_'+route.upper()]

    def _products(self,request):
        spec=request['search_spec']
        if route_for('product',spec)!='keyword':return super()._products(request)
        rows,partial,warnings=self._lexical_rows(request)
        if not rows:return [],partial,False,warnings
        token=PRODUCT_IDS.set([r['id'] for r in rows])
        try:h,p,u,w=super()._products(request)
        finally:PRODUCT_IDS.reset(token)
        return h,p or partial,u,[*w,*warnings,'SEARCH_ROUTE_KEYWORD']

    def _policies(self,request):
        route=route_for('policy',request['search_spec'])
        error=None
        try:
            if route in {'keyword','hybrid','graph'}:
                result=self._policy_lexical(request,route)
            elif route=='semantic' and (codes:=self._residence_codes(request)):
                result=self._policy_lexical(request,'hybrid',residence_codes=codes)
            else:
                result=super()._policies(request)
        except Exception as exc:
            if route in {'keyword','graph'}:raise
            error=exc;result=None
        if result is not None and result[0]:return result
        _ensure_time()
        # One bounded public-catalogue retry on an empty result or vector error.
        # Preserve region, temporal scope, and structured eligibility filters.
        spec=request['search_spec'];words=_fallback_words(spec.get('semantic_query'))
        if not words:
            if error is not None:raise error
            return result
        prior=spec.get('retrieval') or {}
        fallback={**spec,'retrieval':{**prior,'strategy':'keyword',
            'keywords':{'preferred':words}}}
        recovered=self._policy_lexical({**request,'search_spec':fallback},'keyword')
        if not recovered[0]:
            if error is not None:raise error
            return result
        h,p,u,w=recovered
        return h,True,u,[*w,'POLICY_EMPTY_SEARCH_FALLBACK_KEYWORD']

    def __call__(self,request):
        self.last_query_count=0;self.last_embedding_calls=0;self._stats.identification=None
        spec=request['search_spec'];domain=request['domain'];route=route_for(domain,spec);start=monotonic();key=_request_key(request)
        cached=_cache_get(key)
        if cached is not None:
            _note('PUBLIC_FACT_CACHE_HIT',domain=domain,count=len(cached['facts']));return cached
        try:
            if discovery_requested(domain,spec) and lexical_requested(spec):
                if domain=='policy':
                    hits,p,_,w=self._policies({**request,'limit':DISCOVERY_LIMIT});ids=[h['source_id'] for h in hits]
                else:
                    rows,p,w=self._lexical_rows(request);ids=[r['id'] for r in rows[:DISCOVERY_LIMIT]]
                    if len(rows)>DISCOVERY_LIMIT:p=True;w.append('FACT_DISCOVERY_POOL_LIMITED')
                targets=[{'kind':domain+'_id','id':pid} for pid in ids]
                facts=[]
                if targets:
                    exact={**spec,'targets':targets};exact.pop('retrieval',None);exact.pop('semantic_query',None)
                    facts,p2,w2=self._facts({**request,'search_spec':exact});p|=p2;w+=w2
                result=base.response([],facts,partial=p,warnings=[*w,'FACT_DISCOVERY_BOUNDED'])
            else:result=super().__call__(request)
            if key is not None and result['outcome']=='found' and result['facts'] and not result['hits']:
                clean=validate_facts(result['facts'],spec,{},domain)
                if all(f['status']=='verified' and f['source_kind'] in {'catalog','policy_record'} for f in clean) and set(spec['fact_fields'])=={f['field'] for f in clean} and len(spec.get('targets',[]))==1 and len({f['entity_ref']['id'] for f in clean})==1:
                    _cache_put(key,{**result,'facts':clean})
                    ids={f['entity_ref']['id'] for f in clean}
                    if len(spec.get('targets',[]))==1 and len(ids)==1 and set(spec['fact_fields'])=={f['field'] for f in clean}:
                        target={'kind':domain+'_id','id':next(iter(ids))}
                        # Equivalent exact-ID lookup, same field list/date/scope only.
                        _cache_put(_request_key({**request,'search_spec':{**spec,'targets':[target]}}),{**result,'facts':clean})
            from agent.nodes.presentation import attach_condition_source_refs
            return attach_condition_source_refs(result)
        finally:
            _note('SEARCH_ROUTE',domain=domain,route=route,queries=self.last_query_count,embeddings=self.last_embedding_calls,elapsed_ms=int((monotonic()-start)*1000))


@lru_cache(maxsize=1)
def default_searcher():
    return Phase2Neo4jSearcher.from_env()


def live_search(request):
    return default_searcher()(request)


def lookup_contract_reference(domain,target,fields,*,searcher=None,as_of=None):
    """Supervisor's bounded, public-only short lookup. No selector/LLM or writes."""
    from datetime import datetime, timezone, timedelta
    if domain not in {'product','policy'} or not isinstance(target,dict) or target.get('kind') not in {domain+'_id',domain+'_name'}:
        raise ValueError('PUBLIC_CONTRACT_TARGET_REQUIRED')
    public_fields={'product':{'product_name','institution_name','rate_options','eligible_member','join_method','special_condition','additional_note','min_subscription_amount_krw'},
                   'policy':{'policy_name','benefits','application_period','application_status','application_method','application_url','policy_description','income_condition_note','min_age','max_age','application_start_date','application_end_date'}}
    if not isinstance(fields,(list,tuple)) or any(not isinstance(f,str) or f not in public_fields[domain] for f in fields):raise ValueError('PUBLIC_CONTRACT_FIELDS_REQUIRED')
    if any(re.search(r'@|https?://|\d{7,}|[\r\n]',target.get(k,''),re.I) for k in ('name','institution_name') if isinstance(target.get(k),str)):raise ValueError('PUBLIC_CONTRACT_NAME_INVALID')
    name_field=domain+'_name';requested=list(dict.fromkeys([name_field,*fields]))
    spec=normalize_spec(domain,{'mode':'facts','targets':[target],'fact_fields':requested,
                               'retrieval':{'strategy':'auto','purpose':'identify_reported_contract'}})
    req={'domain':domain,'objective':'public contract identification','user_query':'','profile_view':{},
         'as_of':as_of or datetime.now(timezone(timedelta(hours=9))).date().isoformat(),'limit':0,'search_spec':spec,
         'search_criteria':{},'fact_limit':{'max_targets':10,'max_records':30}}
    try:
        searcher=searcher or default_searcher();result=searcher(req)
        facts=validate_facts(result['facts'],spec,{},domain)
        known=[f for f in facts if f['status']=='verified' and f['source_kind'] in {'catalog','policy_record'}]
        identities={f['entity_ref']['id'] for f in known if f['field']==name_field}
        detail=getattr(getattr(searcher,'_stats',None),'identification',None) or {}
        status='matched' if len(identities)==1 else 'ambiguous' if len(identities)>1 else detail.get('status','not_found' if result['outcome']=='no_match' else 'unavailable')
        if status=='matched' and (len(identities)!=1 or {f['entity_ref']['id'] for f in known}!=identities):status='unavailable'
        if status!='matched':known=[]
        return {'status':status,'outcome':result['outcome'],'source_kind':'public_catalog_only','as_of':req['as_of'],
                'entity_ref':{'kind':domain+'_id','id':next(iter(identities))} if status=='matched' else None,
                'facts':known if status=='matched' else [],'candidates':detail.get('candidates',[])[:3],
                'missing_fields':sorted(set(requested)-{f['field'] for f in known}), 'warnings':result['warnings']}
    except Exception:
        return {'status':'unavailable','outcome':'error','source_kind':'public_catalog_only','entity_ref':None,'facts':[],
                'candidates':[],'missing_fields':requested,'warnings':['PUBLIC_CONTRACT_LOOKUP_FAILED']}
