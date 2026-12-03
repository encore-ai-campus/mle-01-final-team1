"""Pure helpers shared by the live retriever and SearchAgent's second-pass validation.

No guessed region/benefit mappings, external calls or State mutation.
"""
from __future__ import annotations

from collections import deque
import math
import json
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


def policy_priority(hit, spec):
    attrs = hit['key_attributes']
    # Do not fabricate a new semantic score; use a separate stable ordering key.
    region = (attrs.get('region_match') or {}).get('status')
    area = {'matched_area': 0, 'possible_area': 1, 'unverified': 1, 'different_area': 2}.get(region, 1)
    rank=attrs.get('retrieval_rank')
    if type(rank) is int and rank>=0:
        target={'graph_local':0,'text_hint':1,'graph_nationwide':2,'unverified':3}.get(attrs.get('retrieval_target_area'))
        return (target if target is not None else area,0 if required_benefits_confirmed(hit,spec) else 1,0,rank,hit['source_id'])
    score=attrs.get('semantic_score')
    if isinstance(score,dict): score=score.get('value')
    valid=type(score) in (int,float) and math.isfinite(score)
    return (area, 0 if required_benefits_confirmed(hit, spec) else 1,
            0 if valid else 1, -score if valid else 0, hit['source_id'])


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


def region_info(codes, profile, book):
    """Geographic coverage hint, NEVER a verified residence/eligibility decision."""
    if not book: return None
    basic=profile.get('basic_profile', {}); sido=basic.get('region_sido'); district=basic.get('region_sigungu')
    if not isinstance(sido,str) or not sido.strip(): return None
    sido=_SIDO.get(sido.strip(),sido.strip())
    district=district.strip() if isinstance(district,str) and district.strip() else None
    codes=list(dict.fromkeys(c for c in codes if isinstance(c,str) and c))
    labels=[]; matches=False; possible=False; unresolved=not codes
    for code in codes:
        if code in book.get('nationwide_codes', []):
            labels.append('전국'); matches=True; continue
        entry=book['regions'].get(code)
        if not entry:
            unresolved=True; continue
        city=_SIDO.get(entry['sido'],entry['sido']); sub=entry.get('sigungu')
        labels.append(' '.join(v for v in (city,sub) if v))
        if city==sido:
            if not sub or (district and district==sub): matches=True
            elif not district: possible=True
    status='matched_area' if matches else 'possible_area' if possible else 'unverified' if unresolved else 'different_area'
    return {'status':status,'region_labels':sorted(set(labels)),'codebook_source':book['source'],
            'interpretation':'graph_coverage_only_not_residence_eligibility'}
