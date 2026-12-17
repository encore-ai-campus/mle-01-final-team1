"""Independent catalog extraction and draft gold builder.
Only read queries. Never uses the production SearchAgent to decide a reference answer.
"""
from __future__ import annotations
import json
import os
from datetime import datetime, timezone, timedelta
from pathlib import Path
from .schema import ROOT, BACKEND, REPO, read, write, digest, append_case

QUERIES={
 'product': '''MATCH (p:FinancialProduct)-[:HAS_PRODUCT_TYPE]->(t:ProductType)
 MATCH (p)-[:OFFERED_BY]->(i:Institution)
 MATCH (p)-[:HAS_DISCLOSURE]->(d:ProductDisclosure)
 OPTIONAL MATCH (d)-[:HAS_RATE_OPTION]->(r:RateOption)
 RETURN p.product_id AS id, p.product_name AS name, t.product_type_code AS type,
 i.institution_name AS institution, properties(p) AS product, properties(d) AS disclosure,
 d.disclosure_id AS disclosure_id,
 collect(DISTINCT properties(r)) AS rate_options ORDER BY id, disclosure_id''',
 'policy': '''MATCH (p:YouthPolicy)
 OPTIONAL MATCH (p)-[:HAS_BENEFIT]->(b:Benefit)
 WITH p, collect(DISTINCT properties(b)) AS benefits
 OPTIONAL MATCH (p)-[:APPLIES_TO]->(region:Region)
 RETURN p.policy_id AS id,p.policy_name AS name,p.policy_description AS description,
 p.age_limit_flag AS age_limit_flag,p.min_age AS min_age,p.max_age AS max_age,
 p.application_start_date AS application_start_date,p.application_end_date AS application_end_date,
 p.application_period AS application_period,p.income_condition_note AS income_condition_note,
 p.application_period_code AS application_period_code,p.application_method AS application_method,
 p.business_start_date AS business_start_date,p.business_end_date AS business_end_date,
 p.business_period_note AS business_period_note,
 p.application_url AS application_url,benefits,collect(DISTINCT region.region_code) AS regions ORDER BY id'''
}
PRODUCT_SOURCE_FILES=('savings_products.json','deposit_products.json','loan_products.json',
                      'savings_rates.json','deposit_rates.json','loan_rates.json')

def plain(x):
    if isinstance(x,dict):return {k:plain(v) for k,v in x.items()}
    if isinstance(x,(list,tuple)):return [plain(v) for v in x]
    if x is None or isinstance(x,(str,int,float,bool)):return x
    return str(x)


def catalog_digest(domain, rows):
    """Stable content digest; graph collections have no meaningful ordering."""
    normalized = []
    for row in rows:
        item = plain(row)
        unordered=('regions','benefits') if domain=='policy' else ('rate_options',) if domain=='product' else ()
        for field in unordered:
            item[field]=sorted(item.get(field) or [],
                               key=lambda value: json.dumps(value, ensure_ascii=False, sort_keys=True, default=str))
        normalized.append(item)
    return digest(sorted(normalized,
                         key=lambda row: (str(row['id']),str((row.get('disclosure') or {}).get('disclosure_id','')))))


def policy_snapshot_digest(graph_rows, processed_source):
    """Bind the Neo4j graph to the local source used by policy review and search."""
    records = processed_source['records']
    if not isinstance(records, list) or not all(isinstance(r, dict) and isinstance(r.get('policy_id'), str) for r in records):
        raise ValueError('invalid processed policy source')
    source = sorted(records, key=lambda row: row['policy_id'])
    return digest({'graph': catalog_digest('policy', graph_rows), 'processed': digest(source)})


def product_snapshot_digest(graph_rows, processed_sources):
    """Bind product, disclosure and rate graph rows to the processed catalog."""
    sources={}
    for filename, source in processed_sources.items():
        records=source['records']
        if not isinstance(records,list) or not all(isinstance(row,dict) for row in records):
            raise ValueError(f'invalid processed product source: {filename}')
        sources[filename]=digest(sorted(records,key=lambda row: json.dumps(row,ensure_ascii=False,sort_keys=True,default=str)))
    return digest({'graph':catalog_digest('product',graph_rows),'processed':sources})


def processed_policy_source():
    return read(REPO/'data'/'processed'/'youth_policy.json')


def processed_product_sources():
    return {filename:read(REPO/'data'/'processed'/filename) for filename in PRODUCT_SOURCE_FILES}


def scan_catalog(domain):
    if domain not in QUERIES:raise ValueError('domain')
    from dotenv import load_dotenv
    from neo4j import GraphDatabase, READ_ACCESS, unit_of_work
    load_dotenv(BACKEND/'.env',override=False)
    uri=os.getenv('NEO4J_URI');user=os.getenv('NEO4J_USERNAME') or os.getenv('NEO4J_USER');pw=os.getenv('NEO4J_PASSWORD')
    if not all((uri,user,pw)):raise ValueError('Neo4j environment missing')
    with GraphDatabase.driver(uri,auth=(user,pw),connection_timeout=10,max_transaction_retry_time=5) as driver:
        options={'default_access_mode':READ_ACCESS}
        if os.getenv('NEO4J_DATABASE'):options['database']=os.environ['NEO4J_DATABASE']
        @unit_of_work(timeout=60)
        def scan(tx):return [plain(dict(r)) for r in tx.run(QUERIES[domain])]
        with driver.session(**options) as s:rows=s.execute_read(scan)
    return rows


def live_catalog_digest(domain):
    rows = scan_catalog(domain)
    if domain=='policy':return policy_snapshot_digest(rows,processed_policy_source())
    return product_snapshot_digest(rows,processed_product_sources())


def export_catalog(domain,path):
    rows=scan_catalog(domain)
    stamp=datetime.now(timezone(timedelta(hours=9))).date().isoformat()
    version=(policy_snapshot_digest(rows,processed_policy_source()) if domain=='policy'
             else product_snapshot_digest(rows,processed_product_sources()))
    obj={'domain':domain,'evaluation_as_of':stamp,'data_version':version,'rows':rows,'note':'Raw full scan, not relevance judgments. Eligibility/availability/options require independent review.'}
    if Path(path).exists():raise FileExistsError('export would overwrite an existing snapshot')
    write(path,obj);return {'rows':len(rows),'data_version':obj['data_version'],'path':str(path)}


def build_gold(path):
    """Build a draft from independently reviewed rows, never from tested agent outputs.
    An author explicitly labels relevance and comparable score for each unique entity.
    Exclude proven contradictions; missing user information is allowed as needs_check.
    """
    obj=read(path);domain=obj['domain'];agent={'product':'financial_product_agent','policy':'policy_agent'}[domain]
    q=obj['question'];inp=obj['input'];cid=obj['case_id'];rows=obj['judgments']
    if not isinstance(rows,list) or not rows:raise ValueError('judgments required')
    if not obj.get('data_version') or not obj.get('evaluation_as_of'):raise ValueError('snapshot identity required')
    ids=[r['id'] for r in rows]
    if len(ids)!=len(set(ids)):raise ValueError('unique entity IDs required; review rate options within each entity')
    valid={'eligible','needs_check','ineligible'}
    for r in rows:
        if r.get('eligibility') not in valid or type(r.get('relevant')) is not bool or not r.get('review_evidence'):raise ValueError('Each judgment needs eligibility, relevant and review_evidence')
        if r.get('relevant') and r['eligibility']=='ineligible':raise ValueError('contradictory judgment')
    relevant=[r for r in rows if r['relevant'] and r['eligibility']!='ineligible' and r.get('availability') not in {'expired','upcoming'}]
    excluded=[r['id'] for r in rows if r['eligibility']=='ineligible' or r.get('availability') in {'expired','upcoming'} or not r['relevant']]
    direction=obj.get('ranking_direction');comparable=direction in {'asc','desc'} and all(type(r.get('ranking_value')) in (int,float) for r in relevant)
    ranked=sorted(relevant,key=lambda r:((-1 if direction=='desc' else 1)*r['ranking_value'],r['id'])) if comparable else relevant
    optimal=[r['id'] for r in ranked if r['ranking_value']==ranked[0]['ranking_value']] if comparable and ranked else []
    distinct=list(dict.fromkeys(r['ranking_value'] for r in ranked)) if comparable else []
    # Stable graded relevance, bounded ordinal gains; ties receive the same grade.
    grades={r['id']:min(3,len(distinct)-distinct.index(r['ranking_value'])) for r in ranked} if comparable else {}
    # When there are >3 distinct levels, do not collapse the optimum into the same grade.
    if len(distinct)>3:grades={r['id']:3 if r['id'] in optimal else 2 if distinct.index(r['ranking_value'])==1 else 1 for r in ranked}
    exp={'relevant_ids':[r['id'] for r in relevant],'optimal_ids':optimal,'ranked_ids':[r['id'] for r in ranked] if comparable else [],'excluded_ids':excluded,'eligibility_status':{r['id']:r['eligibility'] for r in rows},'expected_facts':{r['id']:r.get('expected_facts',{}) for r in relevant},'expected_rate_option_ids':{r['id']:r['rate_option_ids'] for r in relevant if r.get('rate_option_ids')},'relevance_grades':grades,'expected_status':'completed'}
    if not relevant and obj.get('relevance_set_complete'):exp['expected_outcome']='no_match'
    question={'case_id':cid,'kind':'live_catalog','question':q,'modes':['live'],'input':inp}
    answer={'case_id':cid,'gold_status':'draft','expected':exp,'data_version':obj['data_version'],'evaluation_as_of':obj['evaluation_as_of'],'evaluation':{'top_k':obj.get('top_k',3),'ranking_objective':obj.get('ranking_objective'),'relevance_set_complete':bool(obj.get('relevance_set_complete')),'unknown_condition_policy':'include_with_assumption'},'provenance':{'judgment_hash':digest(rows),'review_evidence':{r['id']:r['review_evidence'] for r in rows}}}
    folder=ROOT/agent/'golden_set'
    append_case(folder, question, answer)
    return {'agent':agent,'case_id':cid,'relevant':len(relevant),'optimal_ids':optimal,'gold_status':'draft'}
