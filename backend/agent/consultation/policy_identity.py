"""Public identifiers and labels only. Application facts still come from the graph."""
from collections import defaultdict
from functools import lru_cache
import json
from pathlib import Path
import re

_POLICY_METADATA_FIELDS = ('updated_at', 'reference_url_1', 'reference_url_2')
# Built by scripts/build_catalog_indexes.py. It ships inside the backend image,
# where the repository's data/ folder does not exist.
_IDENTITY_FILE = Path(__file__).resolve().parents[2] / 'config' / 'policy_identity.json'


@lru_cache(maxsize=1)
def _policy_metadata_catalog():
    """Repository-only source copy. The deployed service reads these from the graph."""
    path = Path(__file__).resolve().parents[3] / 'data' / 'processed' / 'youth_policy.json'
    try:
        source = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return {}
    if not isinstance(source, dict) or not isinstance(source.get('records'), list):
        return {}
    fields = ('policy_name', 'policy_description', 'support_content', *_POLICY_METADATA_FIELDS)
    return {row['policy_id']: {field: row.get(field) for field in fields}
            for row in source['records'] if isinstance(row, dict) and isinstance(row.get('policy_id'), str)}


@lru_cache(maxsize=1)
def same_name_policies():
    """Every policy that shares its name with another. A missing file is a build
    defect: failing here is safer than answering as if names were unique."""
    source = json.loads(_IDENTITY_FILE.read_text(encoding='utf-8'))
    if source.get('schema_version') != 1 or not source.get('policies'):
        raise ValueError('POLICY_IDENTITY_INDEX_INVALID')
    return source['policies']


@lru_cache(maxsize=1)
def _names():
    groups = defaultdict(list)
    for pid, row in same_name_policies().items():
        groups[row['policy_name']].append(pid)
    return {name:sorted(ids) for name,ids in groups.items()}


def public_matches(name, qualifier=''):
    """Never turn an arbitrary first match into the answer to a named lookup."""
    ids = _names().get(name, [])
    if not qualifier:
        return ids
    return [pid for pid in ids if qualifier in policy_label(pid,name)]


def policy_label(pid,name,updated_on=None):
    """The graph's own update date wins when the packaged one is older."""
    row = same_name_policies().get(pid,{})
    if name != row.get('policy_name'):
        return ''
    parts = []
    for key in ('supervising_institution','operating_institution'):
        value = row.get(key)
        if isinstance(value,str) and re.fullmatch(r'[가-힣A-Za-z0-9 ·()_-]{2,50}',value) and value not in parts:
            parts.append(value)
    area = row.get('area')
    if area and not any(area in part for part in parts):
        parts.append(area)
    date = str(updated_on or row.get('updated_on') or '')[:10]
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}',date):
        parts.append(date+' 갱신')
    return ' · '.join(parts)[:100]
