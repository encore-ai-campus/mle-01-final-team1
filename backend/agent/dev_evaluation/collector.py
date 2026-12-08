"""Build evaluation tables without re-running agents or treating candidates as gold."""
from __future__ import annotations
from collections import defaultdict
from datetime import datetime, timezone
from hashlib import sha256
import json
import logging
import re
from .neo4j_lookup import add_ref, lookup, parse_ref
from agent.consultation.recovery import execution_diagnostics, task_diagnostics

LOG=logging.getLogger(__name__)
YES='YES'; NO='NO'; UNKNOWN='UNKNOWN'; NA='N/A'
PUBLIC_FACTS={'catalog','policy_record'}


def obj(v): return v if isinstance(v,dict) else {}
def rows(v): return [x for x in v if isinstance(x,dict)] if isinstance(v,list) else []
def strings(v): return [x for x in v if isinstance(x,str) and x] if isinstance(v,list) else []


def clean_text(v):
    """Best effort only; not an anonymizer. Use synthetic questions in development."""
    if not isinstance(v,str): return v
    v=re.sub(r'(?i)\b(?:sk|ghp|gho|github_pat)[-_][A-Za-z0-9_-]{12,}\b','[REDACTED_TOKEN]',v)
    v=re.sub(r'(?i)\bbearer\s+[A-Za-z0-9._~-]{10,}','Bearer [REDACTED]',v)
    v=re.sub(r'[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}','[REDACTED_EMAIL]',v)
    v=re.sub(r'(?<!\d)\d{6}\s*[- ]?\s*[1-8]\d{6}(?!\d)','[REDACTED_ID]',v)
    v=re.sub(r'(?<!\d)(?:\+82[- ]?10|01[016789])[- ]?\d{3,4}[- ]?\d{4}(?!\d)','[REDACTED_PHONE]',v)
    v=re.sub(r'(?<!\d)\d{2,6}(?:[- ]\d{2,6}){2,5}(?!\d)','[REDACTED_NUMBER]',v)
    v=re.sub(r'(?<!\d)\d{10,}(?!\d)','[REDACTED_NUMBER]',v)
    return v


def safe(value):
    """No raw personal profile or vectors in exported objects; scrub sensitive key names."""
    if isinstance(value,dict):
        return {k:(clean_text(v) if isinstance(v,str) and k in ('question','final_answer','selection_reason','summary_reason','reason') else safe(v)) for k,v in value.items() if isinstance(k,str) and not (
            k.lower() in {'semantic_embedding','embedding','vector','profile_view','basic_profile','financial_profile','user_id','authenticated_user_id','messages','memory','inputs','input','prompt','profile','birth_date','account_number','phone','email'}
            or any(t in k.lower() for t in ('password','api_key','access_token','refresh_token','authorization')))}
    if isinstance(value,(list,tuple)): return [safe(v) for v in value]
    if isinstance(value,str): return value
    if value is None or isinstance(value,(int,float,bool)): return value
    return clean_text(str(value))


def last_question(state):
    for m in reversed(state.get('messages') or []):
        if isinstance(m,dict): kind=m.get('type') or m.get('role'); content=m.get('content')
        else: kind=getattr(m,'type',None); content=getattr(m,'content',None)
        if kind in ('human','user') and isinstance(content,str): return clean_text(content)
    return ''


def refs_from(v):
    """Collect reference fields only (do not scan arbitrary prose)."""
    out=set()
    if isinstance(v,dict):
        for k,x in v.items():
            if k=='evidence_ref' and isinstance(x,str): out.add(x)
            elif k=='evidence_refs': out.update(strings(x))
            elif k=='rate_evidence_refs': out.update(y for y in obj(x).values() if isinstance(y,str))
            elif isinstance(x,(dict,list)): out.update(refs_from(x))
    elif isinstance(v,list):
        for x in v: out.update(refs_from(x))
    return out


def graph_ids(ids,v):
    # Only invoked with catalog snapshots/candidates/public facts.
    key_labels={'product_id':'FinancialProduct','policy_id':'YouthPolicy','disclosure_id':'ProductDisclosure',
        'rate_option_id':'RateOption','selected_rate_option_id':'RateOption','benefit_id':'Benefit','institution_id':'Institution'}
    if isinstance(v,dict):
        for key,label in key_labels.items():
            if isinstance(v.get(key),str) and v[key]: ids[label].add(v[key])
        entity=obj(v.get('entity_ref'))
        if entity.get('kind') in ('product_id','policy_id') and isinstance(entity.get('id'),str):
            ids[key_labels[entity['kind']]].add(entity['id'])
        for k,x in v.items():
            if k in ('eligibility','review_checks'): continue
            if isinstance(x,(dict,list)): graph_ids(ids,x)
    elif isinstance(v,list):
        for x in v: graph_ids(ids,x)


def candidate_key(ref):
    if isinstance(ref,str):
        parts=ref.split('/',2)
        return tuple(parts) if len(parts)==3 else None
    if isinstance(ref,dict):
        key=tuple(ref.get(k) for k in ('source_task_id','source_run_id','candidate_id'))
        return key if all(isinstance(x,str) and x for x in key) else None
    return None


def direct_keys(v):
    """Exact task/run/candidate and public fact IDs only; no substring heuristics."""
    cs=set(); fs=set()
    if isinstance(v,dict):
        k=candidate_key(v)
        if k: cs.add(k)
        f=tuple(v.get(k) for k in ('source_task_id','source_run_id','fact_id'))
        if all(isinstance(x,str) and x for x in f): fs.add(f)
        for k in ('candidate_ref','candidate_refs'):
            xs=v.get(k,[])
            if not isinstance(xs,list): xs=[xs]
            for x in xs:
                key=candidate_key(x)
                if key: cs.add(key)
        for x in v.values():
            if isinstance(x,(dict,list)):
                a,b=direct_keys(x); cs.update(a); fs.update(b)
    elif isinstance(v,list):
        for x in v:
            a,b=direct_keys(x); cs.update(a); fs.update(b)
    return cs,fs


def output_items(state):
    for archive,field in ((False,'agent_results'),(True,'superseded_results')):
        for key,out in obj(state.get(field)).items():
            if not isinstance(out,dict): continue
            # Archived results can be wrapped by review/metadata; do not guess arbitrary nested records.
            if not isinstance(out.get('data'),dict):
                out=next((out[k] for k in ('output','result','agent_result') if isinstance(out.get(k),dict) and isinstance(out[k].get('data'),dict)),{})
            if isinstance(out.get('task_id'),str) and isinstance(out.get('run_id'),str):
                yield archive,out


def build_tables(initial,state,traces,lookup_fn=lookup):
    report=obj(state.get('workflow_report')); response=obj(report.get('response')); advice=obj(state.get('final_advice'))
    plan=obj(state.get('execution_plan')); task_index={t.get('task_id'):t for t in rows(plan.get('tasks'))}
    reviews=obj(state.get('review_results')); now=datetime.now(timezone.utc).isoformat()
    cid=state.get('consultation_id') or initial.get('consultation_id'); turn=state.get('turn_id') or initial.get('turn_id')
    valid=advice.get('validation')=='passed' and report.get('status') in ('completed','partial')
    tables={'01_상담기록':[], '02_검색근거추적':[], '03_중간최종근거':[], '04_금융상품원본':[],
            '05_정책원본':[], '06_근거원본':[], '07_골드셋평가':[], '08_노드상태추적':[]}
    common={'consultation_id':cid,'turn_id':turn}
    tasks=[]
    results=obj(state.get('agent_results')); task_report=obj(report.get('tasks'))
    for t in task_index.values():
        tid=t.get('task_id'); out=obj(results.get(tid)); record=obj(task_report.get(tid))
        # Do not label a previous run as a diagnostic for the current task.
        if (not t.get('run_id') or out.get('task_id')!=tid or out.get('run_id')!=t.get('run_id')
                or out.get('scenario_id')!=t.get('scenario_id') or out.get('plan_revision')!=plan.get('revision')):
            out={}
        row={k:t.get(k) for k in ('task_id','run_id','agent','scenario_id','status','depends_on')}
        row.update(task_diagnostics(out,record))
        if t.get('status')=='skipped':
            row['blocked_by']=[d for d in t.get('depends_on',[]) if obj(task_index.get(d)).get('status') in ('failed','skipped')]
        tasks.append(row)
    execution=obj(report.get('execution'))
    diagnostics=execution_diagnostics(state)
    from .node_flow import node_rows
    tables['08_노드상태추적']=[{**common,**row} for row in node_rows(diagnostics)]
    tables['01_상담기록'].append({**common,'recorded_at':now,'status':report.get('status') or state.get('phase') or 'failed',
        'question':last_question(initial),'final_answer':clean_text(response.get('answer')),'validation':advice.get('validation'),
        'tasks':tasks,'api_events':safe(rows(report.get('api_events'))),'execution_diagnostics':diagnostics,'route':execution.get('route'),'llm_calls':execution.get('llm_calls'),'elapsed_ms':execution.get('elapsed_ms'),
        'notice':'Development/synthetic tests only. Text redaction is best effort; not anonymized.'})
    audit={}; ids=defaultdict(set); by_candidate={}; by_fact={}; by_entity=defaultdict(set); ref_index=defaultdict(set)
    current_runs=set(); fund_items=[]
    for archived,out in output_items(state):
        tid,rid=out['task_id'],out['run_id']; key=(tid,rid); data=obj(out.get('data')); t=task_index.get(tid,{})
        if not archived: current_runs.add(key)
        domain=t.get('agent') if t.get('run_id')==rid else None
        if domain not in ('product','policy','fund'):
            domain=obj(traces.get(key)).get('domain')
        if domain not in ('product','policy','fund'):
            if 'calculations' in data: domain='fund'
            elif rows(data.get('candidates')):
                c=rows(data.get('candidates'))[0]; domain='product' if c.get('product_id') else 'policy' if c.get('policy_id') else None
            elif rows(data.get('facts')):
                kinds={obj(f.get('entity_ref')).get('kind') for f in rows(data.get('facts'))}
                domain='product' if kinds=={'product_id'} else 'policy' if kinds=={'policy_id'} else None
        if domain=='fund':
            if not archived: fund_items.append(out)
            continue
        if domain not in ('product','policy'): continue
        audit[key]={'out':out,'domain':domain,'archived':archived,'meta':obj(data.get('search_meta'))}
    # Trace captures actual retrieval even if selector/collector failed or result was replaced.
    for key,event in traces.items():
        if key not in audit:
            audit[key]={'out':obj(event.get('identity')),'domain':event['domain'],'archived':key not in current_runs,'meta':{}}
    def make_row(tid,rid,domain,sid,info):
        key=(tid,rid,domain,sid)
        if key not in result_rows:
            out=info['out']; review=obj(reviews.get(tid));
            if review.get('target_run_id')!=rid: review={}
            result_rows[key]={**common,'task_id':tid,'run_id':rid,'scenario_id':out.get('scenario_id'),'agent':domain,
              'source_type':'FinancialProduct' if domain=='product' else 'YouthPolicy','source_id':sid,'source_name':None,
              'run_state':'SUPERSEDED_OR_UNACCEPTED' if info['archived'] else 'CURRENT',
              'retrieved':UNKNOWN,'retrieved_rank':None,'reviewed':UNKNOWN,'reviewed_rank':None,'selected':UNKNOWN,
              'selected_rank':None,'selection_reason':None,'fact_returned':NO,'fund_used':UNKNOWN,
              'evidence_task_review':obj(review.get('evidence')).get('status') or UNKNOWN,
              'reflection_task_review':obj(review.get('reflection')).get('status') or UNKNOWN,
              'final_used':UNKNOWN,'search_evidence_refs':[],'intermediate_refs':[],'final_refs':[],'final_evidence_refs':[],
              'rate_option_ids':[],'disclosure_ids':[],'search_snapshot':{},'search_conditions':None,'lookup_status':None}
        return key,result_rows[key]
    result_rows={}
    def public_data(row,record):
        if record.get('name') or record.get('target_name'): row['source_name']=record.get('name') or record.get('target_name')
        rs=refs_from(record); row['search_evidence_refs']=sorted(set(row['search_evidence_refs'])|rs)
        for ref in rs: add_ref(ids,ref)
        local=defaultdict(set); graph_ids(local,record)
        for label,values in local.items(): ids[label].update(values)
        for ref in rs:
            p=parse_ref(ref)
            if p: local[p[0]].add(p[1])
        for field,label in (('rate_option_ids','RateOption'),('disclosure_ids','ProductDisclosure')):
            row[field]=sorted(set(row[field])|local[label])
    for (tid,rid),info in audit.items():
        out=info['out']; domain=info['domain']; data=obj(out.get('data')); ev=obj(traces.get((tid,rid)))
        for stage in ('retrieved','reviewed'):
            for hit in rows(ev.get(stage)):
                sid=hit.get('source_id')
                if not isinstance(sid,str) or not sid: continue
                k,row=make_row(tid,rid,domain,sid,info); row[stage]=YES; row[stage+'_rank']=hit.get('rank')
                row['search_snapshot'][stage]=hit; public_data(row,hit)
        for c in rows(data.get('candidates')):
            sid=c.get('product_id' if domain=='product' else 'policy_id')
            if not isinstance(sid,str) or not sid: continue
            k,row=make_row(tid,rid,domain,sid,info); row.update(selected=YES,selected_rank=c.get('rank'),selection_reason=clean_text(c.get('summary_reason')))
            # Keep public actual values; not eligibility or profile-derived text.
            snapshot={x:c[x] for x in ('name','key_attributes','evidence_refs','selected_rate_option_id','disclosure_id','as_of') if x in c}
            row['search_snapshot']['selected']=snapshot; public_data(row,snapshot)
            if isinstance(c.get('candidate_id'),str): by_candidate[(tid,rid,c['candidate_id'])]=k
        for f in rows(data.get('facts')):
            ent=obj(f.get('entity_ref')); expected='product_id' if domain=='product' else 'policy_id'
            if f.get('source_kind') not in PUBLIC_FACTS or ent.get('kind')!=expected or not isinstance(ent.get('id'),str): continue
            k,row=make_row(tid,rid,domain,ent['id'],info); row['fact_returned']=YES
            row['search_snapshot'].setdefault('facts',[]).append(f); public_data(row,f)
            if isinstance(f.get('fact_id'),str): by_fact[(tid,rid,f['fact_id'])]=k
            if f.get('status')=='verified': by_entity[(tid,rid,expected,ent['id'])].add(k)
        for key,row in list(result_rows.items()):
            if key[:2]!=(tid,rid): continue
            # NO requires an observed complete stage; facts-only query is not recommendation retrieval.
            for stage in ('retrieved','reviewed'):
                if stage in ev and row[stage]!=YES: row[stage]=NO
            if out.get('status')=='completed' and row['selected']!=YES: row['selected']=NO
            if data.get('mode')=='facts': row['retrieved']=NA; row['reviewed']=NA; row['selected']=NA
            row['search_conditions']=[{k:v for k,v in f.items() if k!='value' or 'value_ref' not in f} for f in rows(info['meta'].get('resolved_filters'))]
            if not info['archived'] and (row['selected']==YES or row['fact_returned']==YES):
                for ref in row['search_evidence_refs']: ref_index[ref].add(key)
            ids[row['source_type']].add(row['source_id'])
    def walk(v):
        if isinstance(v,dict):
            yield v
            for x in v.values(): yield from walk(x)
        elif isinstance(v,list):
            for x in v: yield from walk(x)
    def match(v, *, use_evidence=True):
        cs,fs=direct_keys(v); found={by_candidate[x] for x in cs if x in by_candidate}|{by_fact[x] for x in fs if x in by_fact}
        for entry in walk(v):
            ent=obj(entry.get('entity_ref'))
            key=(entry.get('source_task_id'),entry.get('source_run_id'),ent.get('kind'),ent.get('id'))
            if all(isinstance(x,str) for x in key) and entry.get('fact_status')=='verified': found.update(by_entity.get(key,set()))
        # Unambiguous public refs only; shared institution/property refs never imply multiple candidates.
        if use_evidence:
            for ref in refs_from(v):
                matches=ref_index.get(ref,set())
                if len(matches)==1: found.update(matches)
        return {k for k in found if k[:2] in current_runs}
    def evidence_row(stage,v,source,matched,*,status=None,field=None):
        tables['03_중간최종근거'].append({**common,'stage':stage,'task_id':source.get('task_id'),'run_id':source.get('run_id'),
            'scenario_id':source.get('scenario_id'),'status':status,'field':field,'source_ids':[{'task_id':k[0],'run_id':k[1],'source_type':'FinancialProduct' if k[2]=='product' else 'YouthPolicy','source_id':k[3]} for k in sorted(matched)],
            'evidence_refs':sorted(refs_from(v)),'details':v})
    fund_ref_sources=defaultdict(set)
    for out in fund_items:
        data=obj(out.get('data'))
        for ref,e in obj(data.get('calculation_evidence')).items():
            if not isinstance(e,dict): continue
            # Only structured provenance, no raw calculation inputs (may contain private data).
            provenance=rows(e.get('provenance')); matched=match(provenance)
            for p in provenance:
                prior=p.get('calculation_evidence_ref')
                if isinstance(prior,str): matched.update(fund_ref_sources.get((out['task_id'],out['run_id'],prior),set()))
            for k in matched: result_rows[k]['fund_used']=YES; result_rows[k]['intermediate_refs'].append(ref)
            if isinstance(ref,str): fund_ref_sources[(out['task_id'],out['run_id'],ref)].update(matched)
            evidence_row('FUND',{'evidence_ref':ref,'tool':e.get('tool'),'result_alias':e.get('result_alias'),'provenance':[{k:p[k] for k in ('candidate_ref','candidate_refs','source_task_id','source_run_id','fact_status','entity_ref','evidence_refs','calculation_evidence_ref') if k in p and (k!='entity_ref' or obj(p[k]).get('kind') in ('product_id','policy_id'))} for p in provenance]},out,matched,status=out.get('status'))
        for metric in rows(data.get('metrics')):
            # Metric references only; amounts may reflect user's actual financial situation.
            v={k:metric[k] for k in ('metric_id','name','unit','evidence_ref','candidate_ref','candidate_refs','calculation_alias') if k in metric}
            matched=match(v)|fund_ref_sources.get((out['task_id'],out['run_id'],metric.get('evidence_ref')),set())
            for k in matched: result_rows[k]['fund_used']=YES; result_rows[k]['intermediate_refs'].append(metric.get('evidence_ref'))
            evidence_row('FUND_METRIC',v,out,matched,status=out.get('status'))
    for tid,review in reviews.items():
        if not isinstance(review,dict): continue
        source={'task_id':tid,'run_id':review.get('target_run_id'),'scenario_id':task_index.get(tid,{}).get('scenario_id')}
        for stage in ('evidence','reflection'):
            r=obj(review.get(stage))
            if not r: continue
            # A review is a task-level decision, NOT proof each candidate was used.
            v={k:r[k] for k in ('status','evidence_refs','issues','codes','reason_codes') if k in r}
            evidence_row(stage.upper(),v,source,set(),status=r.get('status'))
    if valid:
        for i,sec in enumerate(rows(advice.get('sections')),1):
            v={k:x for k,x in sec.items() if k not in ('title','body')}
            matched=match(v)
            for metric in walk(v):
                ev=metric.get('evidence_ref')
                if isinstance(ev,str): matched.update(fund_ref_sources.get((metric.get('source_task_id'),metric.get('source_run_id'),ev),set()))
            for k in matched:
                result_rows[k]['final_used']=YES; result_rows[k]['final_refs'].append(f'section:{i}')
                result_rows[k]['final_evidence_refs'].extend(sorted(refs_from(v)&set(result_rows[k]['search_evidence_refs'])))
            evidence_row('FINAL',v,{},matched,status='VERIFIED',field=f'section:{i}')
        # Explicit structured cards actually displayed by renderer (when IDs carry source task/run).
        for i,card in enumerate(rows(response.get('candidate_cards')),1):
            matched=match(card, use_evidence=False)
            for k in matched:
                result_rows[k]['final_used']=YES; result_rows[k]['final_refs'].append(f'card:{i}')
            if matched: evidence_row('FINAL_CARD',{k:card[k] for k in ('ref','candidate_id','source_task_id','source_run_id','candidate_ref','evidence_refs') if k in card},{},matched,status='VERIFIED',field=f'card:{i}')
    # Never fabricate NO when no explicit provenance was found; distinguish known stage absence.
    originals=lookup_fn(ids)
    lookup_index={(r['label'],r['node_id']):r for r in originals}
    for row in result_rows.values():
        row['lookup_status']=lookup_index.get((row['source_type'],row['source_id']),{}).get('lookup_status','NOT_REQUESTED')
        row['intermediate_refs']=sorted({x for x in row['intermediate_refs'] if isinstance(x,str)})
        row['final_refs']=sorted(set(row['final_refs']))
        row['final_evidence_refs']=sorted(set(row['final_evidence_refs']))
        tables['02_검색근거추적'].append(row)
    for original in originals:
        label=original['label']; record=obj(original.get('record')); related=obj(original.get('related'))
        sheet='04_금융상품원본' if label in ('FinancialProduct','ProductDisclosure','RateOption','Institution') else '05_정책원본' if label in ('YouthPolicy','Benefit') else '06_근거원본'
        version=sha256(json.dumps(safe({'record':record,'related':related}),ensure_ascii=False,sort_keys=True,default=str).encode()).hexdigest() if original.get('lookup_status')=='FOUND' else None
        flat={k:record.get(k) for k in ('product_name','policy_name','institution_name','disclosure_month','term_months','base_rate','max_rate','min_rate','average_rate','policy_description','application_start_date','application_end_date','application_url','supports_property','source_field','source_value','source_record_key') if k in record}
        tables[sheet].append({**common,**original,'data_hash':version,**flat})
    # Property references are not Evidence nodes: show the original property value separately.
    for ref in sorted({r for row in result_rows.values() for r in row['search_evidence_refs']}):
        direct=parse_ref(ref)
        if not direct: continue
        label,node_id,field=direct; original=lookup_index.get((label,node_id),{}); record=obj(original.get('record'))
        status=original.get('lookup_status','NOT_REQUESTED')
        if status=='FOUND' and field not in record: status='FIELD_NOT_FOUND'
        tables['06_근거원본'].append({**common,'label':'PROPERTY_REF','node_id':ref,'lookup_status':status,'lookup_at':original.get('lookup_at'),'source_label':label,'source_node_id':node_id,'source_field':field,'source_value':record.get(field)})
    # Goldset remains editable and independent; one row per unique candidate, no invented labels.
    unique={(r['source_type'],r['source_id']) for r in result_rows.values()}
    for typ,sid in sorted(unique):
        tables['07_골드셋평가'].append({**common,'source_type':typ,'source_id':sid,'gold_label':None,'retrieval_eval':None,'selection_eval':None,'final_eval':None,'note':None})
    return tables


def export_turn(initial,result,traces):
    from .excel_exporter import write_report
    tables=build_tables(initial,result,traces)
    history=None
    try:
        from .summary_sheet import build_history
        history=build_history(initial,result)
    except Exception as exc:
        LOG.warning("Development evaluation history failed: %s",type(exc).__name__)
    return write_report(tables, history=history)
