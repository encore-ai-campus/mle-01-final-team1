"""Check, inside the deployed image, that named policy lookups can tell records apart.

    docker exec finpath-api python scripts/check_deployed_catalog.py

Runs no LLM and writes nothing: it loads the packaged indexes, compares the
same-name policies with the connected Neo4j, and looks one name up for real.
Exit code 1 means a lookup would be wrong or unlabelled in this image.
"""
from collections import defaultdict
import logging
from pathlib import Path
import sys

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
NAMES = "MATCH (p:YouthPolicy) WHERE p.policy_name IS NOT NULL RETURN p.policy_id AS id, p.policy_name AS name"


def main(name='국민취업지원제도'):
    from agent.consultation.policy_identity import policy_label, public_matches, same_name_policies
    from agent.node_agents.fund_agent.inputs.search_adapter import _maturity_catalog
    from agent.node_agents.search.neo4j_searcher import Neo4jSearcher
    from agent.node_agents.search.retrieval import lookup_contract_reference

    logging.getLogger('neo4j').setLevel(logging.ERROR)  # hide query notices
    print('repository data folder present:', (BACKEND.parent / 'data' / 'processed').is_dir())
    packaged = same_name_policies()
    products = sum(len(_maturity_catalog(kind)[0]) for kind in ('savings', 'deposit'))
    print(f'packaged index: {len(packaged)} same-name policies, {products} deposit/savings products')
    problems = []
    searcher = Neo4jSearcher.from_env()
    groups = defaultdict(set)
    for row in searcher._run(NAMES):
        groups[row['name']].add(row['id'])
    stored = {pid for ids in groups.values() if len(ids) > 1 for pid in ids}
    missing, stale = stored - set(packaged), set(packaged) - stored
    print(f'database: {len(stored)} same-name policies, not in the index {len(missing)}, only in the index {len(stale)}')
    if missing or stale:
        problems.append('the index is older or newer than the database: rebuild with scripts/build_catalog_indexes.py')
    ids = public_matches(name)
    labels = [policy_label(pid, name) for pid in ids]
    print(f'"{name}":', *labels, sep='\n  - ')
    if len(ids) < 2 or len(set(labels)) != len(labels):
        problems.append(f'"{name}" cannot be told apart')
    for pid in ids:
        result = lookup_contract_reference('policy', {'kind': 'policy_id', 'id': pid},
                                           ['application_period', 'application_method'], searcher=searcher)
        fields = sorted(f['field'] for f in result['facts'] if f.get('institution_name'))
        print(f'  lookup {pid}: {result["status"]}, labelled fields {fields}')
        if result['status'] != 'matched' or not fields:
            problems.append(f'lookup of {pid} returned no labelled facts')
    print('PROBLEMS: ' + '; '.join(problems) if problems else 'OK')
    return 1 if problems else 0


if __name__ == '__main__':
    raise SystemExit(main(*sys.argv[1:2]))
