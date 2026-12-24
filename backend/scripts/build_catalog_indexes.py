"""Build the small catalogue indexes the service reads at run time.

The Docker image contains only backend/, so a file under the repository's data/
folder is silently missing there. Two lookups need such a file:

* config/policy_identity.json   - tells policies with the same name apart
* config/maturity_interest.json - simple/compound interest of a named product

Run from the repository after data/processed changes:

    python scripts/build_catalog_indexes.py          # rewrite
    python scripts/build_catalog_indexes.py --check  # exit 1 when out of date
"""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import sys

BACKEND = Path(__file__).resolve().parents[1]
PROCESSED = BACKEND.parent / 'data' / 'processed'
REGIONS = BACKEND / 'config' / 'policy_regions_seoul_2026.json'


def records(name):
    return json.loads((PROCESSED / f'{name}.json').read_text(encoding='utf-8-sig'))['records']


def policy_identity():
    sys.path.insert(0, str(BACKEND))
    from agent.node_agents.search.retrieval_stability import load_region_codebook
    regions = load_region_codebook(REGIONS)['regions']
    groups = defaultdict(list)
    for row in records('youth_policy'):
        if row.get('policy_name'):
            groups[row['policy_name']].append(row)
    policies = {}
    for name, rows in groups.items():
        if len(rows) < 2:
            continue
        for row in rows:
            areas = {regions.get(code, {}).get('sido') for code in row.get('region_code') or []}
            policies[row['policy_id']] = {
                'policy_name': name,
                'supervising_institution': row.get('supervising_institution'),
                'operating_institution': row.get('operating_institution'),
                'area': areas.pop() if len(areas) == 1 else None,
                'updated_on': str(row.get('updated_at') or '')[:10] or None,
            }
    return {'schema_version': 1, 'policies': dict(sorted(policies.items()))}


def maturity_interest():
    from agent.node_agents.fund_agent.inputs.search_adapter import MATURITY_PRODUCT_FIELDS, MATURITY_RATE_FIELDS
    out = {'schema_version': 1}
    for kind in ('savings', 'deposit'):
        out[kind] = {
            'products': [[row.get(f) for f in MATURITY_PRODUCT_FIELDS] for row in records(f'{kind}_products')],
            'rates': [[row.get(f) for f in MATURITY_RATE_FIELDS] for row in records(f'{kind}_rates')],
        }
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--check', action='store_true')
    check = parser.parse_args().check
    outdated = []
    for name, value, layout in (('policy_identity.json', policy_identity(), {'indent': 1}),
                                ('maturity_interest.json', maturity_interest(), {'separators': (',', ':')})):
        target = BACKEND / 'config' / name
        text = json.dumps(value, ensure_ascii=False, **layout) + '\n'
        if not check:
            target.write_text(text, encoding='utf-8', newline='\n')
            print(f'{len(text.encode()) // 1024} KB -> {target}')
        elif not target.is_file() or target.read_text(encoding='utf-8') != text:
            outdated.append(name)
    if check:
        print('out of date, run scripts/build_catalog_indexes.py: ' + ', '.join(outdated) if outdated else 'up to date')
    return 1 if outdated else 0


if __name__ == '__main__':
    raise SystemExit(main())
