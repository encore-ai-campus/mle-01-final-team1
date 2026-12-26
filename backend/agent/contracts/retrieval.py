"""Optional retrieval v2 contract. Public catalogue search only; no raw Cypher/Lucene."""
from __future__ import annotations
import re
import unicodedata

STRATEGIES = {'auto', 'exact', 'structured', 'keyword', 'semantic', 'hybrid', 'graph'}
PURPOSES = {'identify_reported_contract', 'identify', 'fact_lookup', 'regional_history', 'qualification', 'recommendation', 'history'}
TEMPORAL = {'current', 'include_expired'}
PUBLIC_KINDS = {'product_id', 'product_name', 'policy_id', 'policy_name'}


def normal_name(s):
    if not isinstance(s, str): return ''
    s = unicodedata.normalize('NFKC', s).casefold()
    return re.sub(r'[\s()\[\]{}（）［］·ㆍ\-–—_]+', '', s)


# Legal-form words are not part of how people name an institution
# ("주식회사 카카오뱅크" is "카카오뱅크").
_LEGAL_FORM = re.compile(r'주식회사|유한회사|\(\s*주\s*\)|㈜')


def institution_key(s):
    if not isinstance(s, str): return ''
    return normal_name(_LEGAL_FORM.sub('', unicodedata.normalize('NFKC', s)))


def _same_institution(a, b):
    return bool(a and b and (a == b or (min(len(a), len(b)) >= 2 and (a in b or b in a))))


def _core(name, institution):
    """A product name without its institution prefix ("카카오뱅크자유적금" -> "자유적금")."""
    return name[len(institution):] if institution and name.startswith(institution) and len(name) > len(institution) else name


# 카탈로그 이름 끝의 괄호 표기("처음만난예금(모바일전용)", "…(비대면)")는 판매 채널·
# 보증기관 같은 부가 표시다. 사람들은 보통 이 부분을 빼고 부른다.
_TRAILING_NOTE = re.compile(r'\s*[(（][^()（）]*[)）]\s*$')


def without_trailing_note(s):
    return _TRAILING_NOTE.sub('', s) if isinstance(s, str) else s


# 정책명 끝의 일반 사업 표기("청년내일카드 사업", "청년월세 지원")는 사람들이 보통 빼고 부른다.
_POLICY_GENERIC_SUFFIX = re.compile(r'\s*(?:지원\s*사업|사업|지원)\s*$')


def _without_policy_suffix(s):
    return _POLICY_GENERIC_SUFFIX.sub('', s) if isinstance(s, str) else s


def name_matches(target, fact, *, strict=False):
    """One name rule for validation, retrieval and completion.

    The product/policy name must be the same, compared without spacing and, when
    an institution is known, without the institution prefix the catalogue puts in
    product names. A named institution must be the same institution (legal-form
    words such as 주식회사 ignored). Partial words never match ("자유적금" at another
    bank, or "적금" for "자유적금"). Unless strict, a trailing parenthesised note in
    the catalogue name may be left out ("처음만난예금" = "처음만난예금(모바일전용)");
    callers that choose one record prefer strict matches first.
    """
    if _name_matches(target, fact.get('target_name'), fact.get('institution_name')): return True
    found = fact.get('target_name')
    base = without_trailing_note(found)
    if (not strict and base != found and not _TRAILING_NOTE.search(target.get('name') or '')
            and _name_matches(target, base, fact.get('institution_name'))):
        return True
    # Unless strict, a policy named without its generic ending is the same policy.
    # The rest must still be the whole name: "청년" never matches "청년월세 지원".
    plain = _without_policy_suffix(base)
    return (not strict and target.get('kind') == 'policy_name' and plain != base
            and not _POLICY_GENERIC_SUFFIX.search(target.get('name') or '')
            and _name_matches(target, plain, fact.get('institution_name')))


def _name_matches(target, found_name, institution_name):
    name, found = normal_name(target.get('name')), normal_name(found_name)
    wanted, actual = institution_key(target.get('institution_name')), institution_key(institution_name)
    if not name or not found: return False
    if wanted and not _same_institution(wanted, actual): return False
    if name == found: return True
    if any(_core(name, key) == _core(found, key) for key in {wanted, actual} if key): return True
    # 사람들은 기관을 줄여 부른다("애큐온 청년플랜적금" = 애큐온저축은행의 "청년플랜적금").
    # 앞부분이 실제 기관 이름에 포함된 2글자 이상의 줄임말이고 나머지가 상품명과 같을 때만 인정한다.
    core = _core(found, actual)
    prefix = name[:-len(core)] if core and name.endswith(core) else ''
    return len(prefix) >= 2 and bool(actual) and prefix in actual



def fact_matches_target(target, fact):
    """Same exact domain/ID/name rule at validation, retrieval and completion."""
    if not isinstance(target,dict) or not isinstance(fact,dict): return False
    kind=target.get('kind'); entity=fact.get('entity_ref')
    if not isinstance(kind,str) or not isinstance(entity,dict): return False
    if kind.endswith('_name'):
        return entity.get('kind')==kind.removesuffix('_name')+'_id' and bool(entity.get('id')) and name_matches(target,fact)
    return entity.get('kind')==kind and bool(target.get('id')) and entity.get('id')==target['id']

# 상품 종류·적립 방식·기관 권역은 product_types/filters가 표현한다. 이름 키워드로
# 쓰면 "JB 다이렉트예금통장"처럼 이름에 '정기예금'이 없는 예금이 검색에서 빠진다.
PRODUCT_CATEGORY_TERMS = frozenset(normal_name(t) for t in (
    '예금', '정기예금', '예금상품', '적금', '정기적금', '자유적금', '적금상품', '예적금', '예·적금',
    '정액적립식', '자유적립식', '대출', '전세대출', '전세자금대출', '대출상품',
    '은행', '시중은행', '저축은행', '인터넷은행', '상품', '금융상품'))


def _terms(value, *, cap, size, error):
    if not isinstance(value, list) or len(value) > cap: raise error('SEARCH_RETRIEVAL_INVALID_LIST')
    out=[]
    for t in value:
        if (not isinstance(t, str) or not 2 <= len(t.strip()) <= size or not normal_name(t)
                or not any(c.isalpha() for c in t) or any(ord(c)<32 for c in t)
                or re.search(r'@|https?://|\d{5,}|\b(?:sk|ghp|gho)[-_]', t, re.I)):
            raise error('SEARCH_RETRIEVAL_INVALID_TEXT')
        t=t.strip()
        if t not in out: out.append(t)
    return out


def normalize_retrieval(agent, spec, error):
    if 'retrieval' not in spec: return None
    r=spec['retrieval']
    if not isinstance(r,dict) or set(r)-{'strategy','purpose','keywords','target_regions','temporal_scope'}:
        raise error('SEARCH_RETRIEVAL_INVALID_KEYS')
    strategy=r.get('strategy','auto'); mode=spec['mode']; targets=spec.get('targets') or []
    if not isinstance(strategy,str) or strategy not in STRATEGIES: raise error('SEARCH_RETRIEVAL_INVALID_STRATEGY')
    purpose=r.get('purpose'); temporal=r.get('temporal_scope','include_expired' if mode=='facts' else 'current')
    if purpose is not None and (not isinstance(purpose,str) or purpose not in PURPOSES): raise error('SEARCH_RETRIEVAL_INVALID_PURPOSE')
    if not isinstance(temporal,str) or temporal not in TEMPORAL or (mode!='facts' and temporal!='current'): raise error('SEARCH_RETRIEVAL_INVALID_TEMPORAL_SCOPE')
    if purpose in {'identify_reported_contract','identify','regional_history','history','fact_lookup'} and mode!='facts': raise error('SEARCH_RETRIEVAL_PURPOSE_MODE_CONFLICT')
    if purpose=='recommendation' and mode=='facts': raise error('SEARCH_RETRIEVAL_PURPOSE_MODE_CONFLICT')
    if agent=='product' and strategy in {'semantic','hybrid','graph'}: raise error('SEARCH_RETRIEVAL_WRONG_DOMAIN')
    groups=r.get('keywords',{})
    if not isinstance(groups,dict) or set(groups)-{'required','preferred','excluded'}: raise error('SEARCH_RETRIEVAL_INVALID_KEYWORDS')
    keywords={k:_terms(groups.get(k,[]),cap=6,size=60,error=error) for k in ('required','preferred','excluded')}
    if set(map(normal_name,keywords['required'])) & set(map(normal_name,keywords['excluded'])): raise error('SEARCH_RETRIEVAL_CONFLICT')
    if agent=='product':
        before=any(keywords.values())
        keywords={k:[t for t in v if normal_name(t) not in PRODUCT_CATEGORY_TERMS] for k,v in keywords.items()}
        # 종류 단어만 있던 키워드 검색은 조건 검색과 같다.
        if before and not any(keywords.values()) and strategy=='keyword': strategy='auto'
    regions=_terms(r.get('target_regions',[]),cap=3,size=60,error=error)
    if agent=='product' and regions: raise error('SEARCH_RETRIEVAL_WRONG_DOMAIN')
    lexical=bool(keywords['required'] or keywords['preferred'] or regions)
    if strategy in {'keyword','graph','hybrid'} and not lexical: raise error('SEARCH_RETRIEVAL_KEYWORDS_REQUIRED')
    if strategy=='graph' and not regions: raise error('SEARCH_RETRIEVAL_REGION_REQUIRED')
    if purpose in {'identify_reported_contract','identify'} and (not targets or any(t.get('kind') not in PUBLIC_KINDS for t in targets if isinstance(t,dict))): raise error('SEARCH_RETRIEVAL_EXACT_TARGET_REQUIRED')
    if strategy=='exact' and (mode!='facts' or not targets): raise error('SEARCH_RETRIEVAL_EXACT_TARGET_REQUIRED')
    if strategy=='structured' and (agent!='product' or mode=='facts' or lexical): raise error('SEARCH_RETRIEVAL_STRUCTURED_SCOPE')
    if strategy in {'semantic','hybrid'} and not spec.get('semantic_query'): raise error('SEARCH_RETRIEVAL_SEMANTIC_QUERY_REQUIRED')
    if strategy=='semantic' and lexical: raise error('SEARCH_RETRIEVAL_SEMANTIC_CONFLICT')
    # An exact identifier or name cannot silently become discovery. Region/keywords
    # with named targets are unsupported instead of silently ignored.
    if targets and (lexical or strategy in {'keyword','graph','hybrid','semantic'}): raise error('SEARCH_RETRIEVAL_TARGET_CONFLICT')
    if purpose=='regional_history' and not regions: raise error('SEARCH_RETRIEVAL_REGION_REQUIRED')
    if agent=='policy' and strategy in {'keyword','graph'} and spec.get('semantic_query'): raise error('SEARCH_RETRIEVAL_SEMANTIC_CONFLICT')
    if strategy=='auto' and lexical and mode=='mixed': raise error('SEARCH_RETRIEVAL_MIXED_SCOPE')
    if mode=='mixed' and strategy not in {'auto'}: raise error('SEARCH_RETRIEVAL_MIXED_SCOPE')
    out={'strategy':strategy,'temporal_scope':temporal}
    if purpose: out['purpose']=purpose
    if any(keywords.values()): out['keywords']=keywords
    if regions: out['target_regions']=regions
    return out


def lexical_requested(spec):
    r=spec.get('retrieval') or {}; k=r.get('keywords') or {}
    return bool(k.get('required') or k.get('preferred') or r.get('target_regions'))


def discovery_requested(agent,spec):
    return (spec.get('mode')=='facts' and not spec.get('targets') and
            (bool(agent=='policy' and spec.get('semantic_query')) or lexical_requested(spec)))


def route_for(agent,spec):
    r=spec.get('retrieval') or {}; strategy=r.get('strategy','auto')
    if spec.get('targets') and spec.get('mode')=='facts': return 'exact'
    if strategy!='auto': return strategy
    if lexical_requested(spec):
        if agent=='policy' and spec.get('semantic_query'): return 'hybrid'
        return 'keyword'
    return 'structured' if agent=='product' else 'semantic'


def retrieval_schema():
    def enum(v): return {'type':'string','enum':sorted(v)}
    def arr(n): return {'type':'array','maxItems':n,'items':{'type':'string','minLength':2,'maxLength':60}}
    def obj(p): return {'type':'object','properties':p,'additionalProperties':False}
    return obj({'strategy':enum(STRATEGIES),'purpose':enum(PURPOSES),'temporal_scope':enum(TEMPORAL),
                'keywords':obj({k:arr(6) for k in ('required','preferred','excluded')}),'target_regions':arr(3)})
