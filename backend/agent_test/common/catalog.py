"""Independent catalog extraction and draft gold builder.
Only read queries. Never uses the production SearchAgent to decide a reference answer.
"""
from __future__ import annotations
import os
from datetime import datetime, timezone, timedelta
from pathlib import Path
from .schema import ROOT, BACKEND, read, write, digest, safe_json

QUERIES={
 'product': '''MATCH (p:FinancialProduct)-[:HAS_PRODUCT_TYPE]->(t:ProductType)
 MATCH (p)-[:OFFERED_BY]->(i:Institution)
 MATCH (p)-[:HAS_DISCLOSURE]->(d:ProductDisclosure)
 OPTIONAL MATCH (d)-[:HAS_RATE_OPTION]->(r:RateOption)
 RETURN p.product_id AS id, p.product_name AS name, t.product_type_code AS type,
 i.institution_name AS institution, properties(p) AS product, properties(d) AS disclosure,
 collect(DISTINCT properties(r)) AS rate_options ORDER BY id, d.disclosure_id''',
 'policy': '''MATCH (p:YouthPolicy)
 OPTIONAL MATCH (p)-[:HAS_BENEFIT]->(b:Benefit)
 WITH p, collect(DISTINCT properties(b)) AS benefits
 OPTIONAL MATCH (p)-[:APPLIES_TO]->(region:Region)
 RETURN p.policy_id AS id,p.policy_name AS name,p.policy_description AS description,
 p.age_limit_flag AS age_limit_flag,p.min_age AS min_age,p.max_age AS max_age,
 p.application_start_date AS application_start_date,p.application_end_date AS application_end_date,
 p.application_period AS application_period,p.income_condition_note AS income_condition_note,
 p.application_url AS application_url,benefits,collect(DISTINCT region.region_code) AS regions ORDER BY id'''
}

def plain(x):
    if isinstance(x,dict):return {k:plain(v) for k,v in x.items()}
    if isinstance(x,(list,tuple)):return [plain(v) for v in x]
    if x is None or isinstance(x,(str,int,float,bool)):return x
    return str(x)


def export_catalog(domain,path):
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
    stamp=datetime.now(timezone(timedelta(hours=9))).date().isoformat()
    obj={'domain':domain,'evaluation_as_of':stamp,'data_version':digest(rows),'rows':rows,'note':'Raw full scan, not relevance judgments. Eligibility/availability/options require independent review.'}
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
    folder=ROOT/agent/'golden_set'; qp=folder/'catalog_questions.json';ap=folder/'catalog_answers.json'
    if qp.exists()!=ap.exists():raise ValueError('incomplete catalog pair')
    qs=read(qp) if qp.exists() else [];ans=read(ap) if ap.exists() else []
    if cid in {r['case_id'] for r in qs}:raise ValueError('case_id exists; never overwrite approved gold')
    write(qp,[*qs,question]);write(ap,[*ans,answer]);return {'agent':agent,'case_id':cid,'relevant':len(relevant),'optimal_ids':optimal,'gold_status':'draft'}
