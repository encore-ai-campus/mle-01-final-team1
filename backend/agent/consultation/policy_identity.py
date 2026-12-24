"""Public identifiers and labels only. Application facts still come from the graph."""
from collections import defaultdict
from functools import lru_cache
import json
from pathlib import Path
import re

_POLICY_METADATA_FIELDS = ('updated_at', 'reference_url_1', 'reference_url_2')


@lru_cache(maxsize=1)
def _policy_metadata_catalog():
    path = Path(__file__).resolve().parents[3] / 'data' / 'processed' / 'youth_policy.json'
    try:
        source = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return {}
    if not isinstance(source, dict) or not isinstance(source.get('records'), list):
        return {}
    fields = ('policy_name', 'policy_description', 'support_content', 'supervising_institution', 'operating_institution', 'region_code', *_POLICY_METADATA_FIELDS)
    return {row['policy_id']: {field: row.get(field) for field in fields}
            for row in source['records'] if isinstance(row, dict) and isinstance(row.get('policy_id'), str)}


@lru_cache(maxsize=1)
def _names():
    groups = defaultdict(list)
    for pid, row in _policy_metadata_catalog().items():
        if row.get('policy_name'):
            groups[row['policy_name']].append(pid)
    return {name:sorted(ids) for name,ids in groups.items() if len(ids)>1}


def public_matches(name, qualifier=''):
    """Never turn an arbitrary first match into the answer to a named lookup."""
    ids = _names().get(name, [])
    if not qualifier:
        return ids
    return [pid for pid in ids if qualifier in policy_label(pid,name)]


@lru_cache(maxsize=1)
def _region_book():
    from agent.node_agents.search.retrieval_stability import load_region_codebook
    return load_region_codebook(Path(__file__).resolve().parents[2] / 'config/policy_regions_seoul_2026.json')


@lru_cache(maxsize=2048)
def policy_label(pid,name):
    row = _policy_metadata_catalog().get(pid,{})
    if name != row.get('policy_name') or name not in _names():
        return ''
    parts = []
    for key in ('supervising_institution','operating_institution'):
        value = row.get(key)
        if isinstance(value,str) and re.fullmatch(r'[가-힣A-Za-z0-9 ·()_-]{2,50}',value) and value not in parts:
            parts.append(value)
    codes = row.get('region_code') or []
    if codes:
        try:
            book = _region_book()
            areas = {book['regions'].get(code,{}).get('sido') for code in codes}
            if len(areas)==1 and None not in areas:
                area=areas.pop()
                if not any(area in part for part in parts):
                    parts.append(area)
        except (OSError,ValueError):
            pass
    date = str(row.get('updated_at') or '')[:10]
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}',date):
        parts.append(date+' 갱신')
    return ' · '.join(parts)[:100]
