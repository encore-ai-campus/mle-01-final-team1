"""Fixed, parameterized ID lookups. No semantic search, model or embeddings."""
from __future__ import annotations
from collections import defaultdict
import os
from datetime import datetime, timezone
from urllib.parse import unquote

LABELS = {'FinancialProduct':'product_id','YouthPolicy':'policy_id',
          'ProductDisclosure':'disclosure_id','RateOption':'rate_option_id',
          'Benefit':'benefit_id','Institution':'institution_id','Evidence':'evidence_id'}
REL = {
 'FinancialProduct': "{institutions:[(n)-[:OFFERED_BY]->(i:Institution) | i{.*}], product_types:[(n)-[:HAS_PRODUCT_TYPE]->(t:ProductType) | t{.*}]}",
 'YouthPolicy': "{benefits:[(n)-[:HAS_BENEFIT]->(b:Benefit) | b{.*}], regions:[(n)-[:APPLIES_TO]->(r:Region) | r{.*}], institutions:[(n)-[:OPERATED_BY]->(i:Institution) | i{.*}]}",
 'ProductDisclosure': "{product_ids:[(p:FinancialProduct)-[:HAS_DISCLOSURE]->(n) | p.product_id]}",
 'RateOption': "{disclosure_ids:[(d:ProductDisclosure)-[:HAS_RATE_OPTION]->(n) | d.disclosure_id]}",
 'Benefit': "{policy_ids:[(p:YouthPolicy)-[:HAS_BENEFIT]->(n) | p.policy_id]}",
 'Evidence': "{linked_sources:[(s)-[:SUPPORTED_BY]->(n) | {labels:labels(s), id:coalesce(s.product_id,s.policy_id,s.disclosure_id,s.rate_option_id,s.benefit_id,s.institution_id)}]}"
}
# Label/property identifiers are compile-time constants, never interpolated from user input.
QUERY = '\nUNION ALL\n'.join(
    f'UNWIND $ids_{label} AS id MATCH (n:{label} {{{key}:id}}) '
    f"RETURN '{label}' AS label, id, n{{.*, semantic_embedding:null, embedding:null}} AS record, "
    f'{REL.get(label, "{}")} AS related'
    for label,key in LABELS.items())


def parse_ref(ref):
    if not isinstance(ref,str) or not ref.startswith('neo4j:'):
        return None
    base,sep,field = ref.partition('#')
    parts = base.split(':',2)
    if len(parts)!=3 or parts[1] not in LABELS or not sep or not field:
        return None
    return parts[1], unquote(parts[2]), field


def add_ref(ids,ref):
    direct = parse_ref(ref)
    if direct:
        ids[direct[0]].add(direct[1])
    elif isinstance(ref,str) and ref and not ref.startswith('neo4j:'):
        # Called only with public catalog evidence refs, not Fund/user references.
        ids['Evidence'].add(ref)


def lookup(ids):
    """Return one result for every requested ID, including absent/ambiguous/error IDs."""
    timestamp=datetime.now(timezone.utc).isoformat()
    params={f'ids_{label}':sorted(set(ids.get(label,()))) for label in LABELS}
    if not any(params.values()): return []
    requested=[(label,i) for label in LABELS for i in params[f'ids_{label}']]
    found=defaultdict(list)
    error=None
    driver=None
    try:
        from neo4j import GraphDatabase, READ_ACCESS, Query
        uri=os.getenv('NEO4J_URI','').strip()
        user=(os.getenv('NEO4J_USERNAME') or os.getenv('NEO4J_USER') or '').strip()
        password=os.getenv('NEO4J_PASSWORD','')
        if not uri or not user or not password: raise RuntimeError('NEO4J_ENV_MISSING')
        driver=GraphDatabase.driver(uri,auth=(user,password),connection_timeout=3,
                                    connection_acquisition_timeout=4,max_transaction_retry_time=0)
        options={'default_access_mode':READ_ACCESS}
        if os.getenv('NEO4J_DATABASE'): options['database']=os.environ['NEO4J_DATABASE']
        with driver.session(**options) as session:
            for row in session.run(Query(QUERY,timeout=5),**params):
                found[(row['label'],row['id'])].append((dict(row['record']),dict(row['related'])))
    except Exception as exc:
        error=type(exc).__name__
        found.clear()
    finally:
        if driver is not None:
            try: driver.close()
            except Exception: pass
    output=[]
    for label,i in requested:
        entries=found.get((label,i),[])
        status='ERROR' if error else 'FOUND' if len(entries)==1 else 'DUPLICATE_ID' if entries else 'NOT_FOUND'
        record,related=entries[0] if len(entries)==1 else ({},{})
        output.append({'label':label,'node_id':i,'lookup_at':timestamp,'lookup_status':status,
                       'error_type':error,'record':record,'related':related})
    return output
