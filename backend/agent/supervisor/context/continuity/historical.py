"""Historical recommendation identities, never historical financial inputs.

Pure shared projection used by the authenticated Profile adapter and Supervisor.
Do not parse natural-language summaries, infer UI ordinals, or treat a past
candidate as an owned contract. The catalog is queried again by its stable ID.
"""
from datetime import datetime
import re
import unicodedata

from .history_reference import relative_lookup_category

CATEGORIES = {'적금': 'savings', '예금': 'deposit', '전세자금대출': 'loan',
              '전세대출': 'loan', '대출': 'loan', '청년정책': 'youth_policy', '정책': 'youth_policy'}
DOMAINS = {'savings': 'product', 'deposit': 'product', 'loan': 'product', 'youth_policy': 'policy'}
KEYS = {'candidate_id', 'name', 'institution_name', 'agent', 'category', 'source_ref'}
_NEGATIVE = re.compile(r'말고|아니라|제외|취소|정정|기억하지|기억쓰지|기억사용금지')
_ORDINAL = re.compile(r'(?:첫|두|세|네|[0-9]+)\s*(?:번\s*째|번째|번\b)')
_PAST = re.compile(r'지난번|저번|예전|이전(?:에|의)?|과거|전에|지난\s*(?:주|달|해)|최근에')


def compact(value):
    return ''.join(unicodedata.normalize('NFKC', value).split()).casefold() if isinstance(value, str) else ''


def has_historical_reference(text):
    return bool(_PAST.search(text or '') and re.search(r'추천|안내|알려|상담|적금|예금|대출|정책|상품', text or ''))


def latest_strategy(reference):
    """Recognize relative latest records, not unsupported calendar dates/ordinals."""
    q = compact(reference)
    if _NEGATIVE.search(q) or _ORDINAL.search(q):
        return {}
    m = re.fullmatch(r'(?:지난번|저번|이전에|전에|예전에|최근에|과거에)(?:추천해준|추천받은|추천했던|추천한|안내한|알려준)?'
                     r'(적금|예금|전세자금대출|전세대출|대출|청년정책|정책)'
                     r'(?:알려줘|다시알려줘|과비교|와비교|과비교해줘|와비교해줘)?', q.rstrip('?!.,'))
    category = m[1] if m else relative_lookup_category(q, CATEGORIES)
    if not category:
        return {}
    return {'kind': 'latest_recommendation', 'recommendation_category': CATEGORIES[category],
            'memory_types': ['recommendation'], 'latest': True}


def latest_lookup_strategy(reference):
    """Complete relative public lookup, not a partial span or new advice."""
    q = compact(reference)
    if not relative_lookup_category(q, CATEGORIES, lookup_only=True):
        return {}
    return latest_strategy(reference)


def _safe_text(value, maximum):
    return isinstance(value, str) and bool(value.strip()) and value == value.strip() and len(value) <= maximum and not any(ord(c) < 32 for c in value)


def valid_target(row):
    if not isinstance(row, dict) or set(row) != KEYS:
        return False
    agent = row['agent']
    if not isinstance(agent, str) or agent not in ('product', 'policy') or not isinstance(row['category'], str) or DOMAINS.get(row['category']) != agent:
        return False
    cid = row['candidate_id']
    if (not _safe_text(cid, 200) or not cid.startswith(agent + ':')
            or not _safe_text(cid.split(':', 1)[1], 190)):
        return False
    return (_safe_text(row['name'], 200) and compact(row['name']) not in {*CATEGORIES, '상품', '금융상품'}
            and _safe_text(row['source_ref'], 200)
            and (row['institution_name'] is None or _safe_text(row['institution_name'], 200)))


def _project(memory, item):
    if not isinstance(item, dict):
        return None
    row = {k: item.get(k) for k in KEYS - {'source_ref'}}
    row['source_ref'] = memory.get('source_ref')
    # A stored recommendation is not authorization. Old eligibility/availability
    # only prove it was a legitimate recommendation at the time of recording.
    if (not valid_target(row) or item.get('eligibility_status') not in {'eligible', 'needs_check'}
            or item.get('availability') not in {'active', 'unknown'}
            or not isinstance(item.get('evidence_refs'), list) or not item['evidence_refs']
            or not all(_safe_text(e, 500) for e in item['evidence_refs'])):
        return None
    return row


def _record_rows(memory):
    if not isinstance(memory, dict) or memory.get('memory_type') != 'recommendation':
        return []
    meta = memory.get('metadata')
    if not isinstance(meta, dict) or not isinstance(meta.get('recommendations'), list):
        return []
    rows = [_project(memory, item) for item in meta['recommendations']]
    return [r for r in rows if r is not None]


def _date(memory):
    d = datetime.fromisoformat(memory['metadata']['event_at'].replace('Z', '+00:00'))
    if d.tzinfo is None:
        raise ValueError('Missing event timezone')
    return d


def project_reference_targets(reference, strategy, memories):
    """Select from authenticated retrieved metadata; no retrieval, writes or LLM.

    Latest category references may return a bounded list. Named references must
    identify a single distinct catalog identity. No arbitrary truncation/ordinal.
    """
    q = compact(reference)
    if (not q or _NEGATIVE.search(q) or _ORDINAL.search(q) or not isinstance(memories, list)
            or re.search(r'지난(?:주|달|해)|\d+일전|\d+월', q)):
        return []
    if strategy:
        if strategy.get('kind') != 'latest_recommendation':
            return []
        category = strategy.get('recommendation_category')
        eligible = []
        for m in memories:
            if not isinstance(m, dict) or m.get('memory_type') != 'recommendation':
                continue
            meta = m.get('metadata')
            if not isinstance(meta, dict) or not isinstance(meta.get('recommendations'), list):
                continue
            selected = [r for r in meta['recommendations'] if isinstance(r, dict) and r.get('category') == category]
            if selected:
                eligible.append((m, selected))
        try:
            eligible.sort(key=lambda v: _date(v[0]), reverse=True)
            if not eligible or (len(eligible) > 1 and _date(eligible[0][0]) == _date(eligible[1][0])):
                return []
        except (KeyError, AttributeError, TypeError, ValueError):
            return []
        rows = [_project(eligible[0][0], r) for r in eligible[0][1]]
        if any(r is None for r in rows):
            return []
    else:
        rows = [r for m in memories for r in _record_rows(m)
                if len(compact(r['name'])) >= 4 and compact(r['name']) in q]
        identities = {(r['agent'], r['candidate_id']) for r in rows}
        if len(identities) != 1:
            return []
        # Same identity across records is safe only as an identity. Do not use
        # ranking, past dates or past rates. A single provenance receipt suffices.
        rows = rows[:1]
    if not 1 <= len(rows) <= 6 or len({(r['agent'], r['candidate_id']) for r in rows}) != len(rows):
        return []
    return rows


def validate_reference_targets(row, spec):
    """Strict extension of the existing Profile scope envelope."""
    from agent.supervisor.engine.semantic_contracts import ContractError
    targets = row.get('reference_targets', [])
    if not isinstance(targets, list) or len(targets) > 6:
        raise ContractError('HISTORICAL_TARGET_SCHEMA')
    if not targets:
        return
    if (spec['policy'] != 'required' or not spec.get('reference') or not spec['allow_long_term']
            or row['retrieval_status'] != 'found' or row['reference_status'] != 'resolved'):
        raise ContractError('HISTORICAL_TARGET_NOT_AUTHORIZED')
    refs = {i['source_ref'] for i in row['items'] if i['memory_type'] == 'recommendation'
            and i['origin'] == 'memory' and i['usage'] == 'reference_only'}
    if (any(not valid_target(t) or t['source_ref'] not in refs for t in targets)
            or len({(t['agent'], t['candidate_id']) for t in targets}) != len(targets)):
        raise ContractError('HISTORICAL_TARGET_PROVENANCE')

    reference = compact(spec['reference'])
    strategy = latest_strategy(spec['reference'])
    if (_NEGATIVE.search(reference) or _ORDINAL.search(reference)
            or re.search(r'지난(?:주|달|해)|\d+일전|\d+월', reference)):
        raise ContractError('HISTORICAL_REFERENCE_UNSUPPORTED')
    if strategy:
        if any(t['category'] != strategy['recommendation_category'] for t in targets):
            raise ContractError('HISTORICAL_TARGET_CATEGORY')
    elif len(targets) != 1 or len(compact(targets[0]['name'])) < 4 or compact(targets[0]['name']) not in reference:
        raise ContractError('HISTORICAL_TARGET_NAME')
