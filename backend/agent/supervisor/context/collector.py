"""Read-only, independently failing Profile/Memory preflight.

The caller owns authenticated ports; standalone preview uses explicit fixtures.
"""
from concurrent.futures import ThreadPoolExecutor, wait
from copy import deepcopy
from agent.supervisor.context.intake import fact


def fixture_ports(profile=None, memory=None):
    profile=deepcopy(profile or {});memory=deepcopy(memory or [])
    def read(fields):
        data={};statuses={}
        for path in fields:
            domain,key=path.split('.',1);fields_in=profile.get(domain,{})
            if key not in fields_in:statuses[path]='missing';continue
            v=fields_in[key];data.setdefault(domain,{})[key]=deepcopy(v);statuses[path]='available' if v is not None else 'missing'
        return {'profile':data,'field_status':statuses,'missing_info':[k for k,v in statuses.items() if v=='missing']}
    def recall(query):return {'retrieval_status':'found' if memory else 'no_match','retrieved':deepcopy(memory)}
    return read,recall


def normalize_profile(raw,fields):
    if not isinstance(raw,dict):raise ValueError('invalid profile response')
    statuses=raw.get('field_status') or {};profile=raw.get('profile',raw);fatal=raw.get('status')
    result={}
    for path in fields:
        d,k=path.split('.',1);record=profile.get(d,{}) if isinstance(profile,dict) else {};present=isinstance(record,dict) and k in record
        v=record.get(k) if present else None
        status=fatal if fatal in ('failed','access_denied','unavailable') else statuses.get(path) or ('available' if present and v is not None else 'missing' if present else 'not_loaded')
        if status in ('unknown','not_registered'):status='missing'
        if status not in ('available','missing','not_loaded','failed','access_denied','unavailable','invalid'):status='invalid'
        if status=='available' and (not present or v is None):status='invalid'
        result[path]={'status':status,'value':deepcopy(v) if status=='available' else None}
    return result


def collect(read_profile,read_memory,fields,query,timeout=12):
    # Both tasks are submitted before waiting; each error has its own outcome.
    results={'profile':{},'memory':{'retrieval_status':'not_requested','retrieved':[]},'calls':{'profile':0,'memory':0}}
    jobs={};pool=ThreadPoolExecutor(max_workers=2,thread_name_prefix='supervisor-preview-context')
    try:
        if fields:
            if read_profile:jobs[pool.submit(read_profile,list(fields))]='profile';results['calls']['profile']=1
            else:results['profile']={f:{'status':'unavailable','value':None} for f in fields}
        if query:
            if read_memory:jobs[pool.submit(read_memory,query)]='memory';results['calls']['memory']=1
            else:results['memory']={'retrieval_status':'unavailable','retrieved':[]}
        done,unfinished=wait(jobs,timeout=timeout)
        for job in jobs:
            kind=jobs[job]
            try:
                if job not in done:raise TimeoutError('read timeout')
                raw=job.result()
                if kind=='profile':results[kind]=normalize_profile(raw,fields)
                else:
                    if not isinstance(raw,dict) or raw.get('retrieval_status') not in ('found','no_match','failed','access_denied','not_requested','unavailable'):raise ValueError('invalid memory result')
                    status=raw['retrieval_status'];items=[]
                    if status=='found':
                        if not isinstance(raw.get('retrieved'),list):raise ValueError('invalid memory items')
                        seen=set()
                        for item in raw['retrieved']:
                            if not isinstance(item,dict):continue
                            if item.get('memory_type') not in ('consultation_summary','recommendation','user_decision','user_preference'):continue
                            if not all(isinstance(item.get(k),str) and item[k].strip() for k in ('memory_id','source_ref','content')):continue
                            metadata=item.get('metadata') or {}
                            if not isinstance(metadata,dict) or str(metadata.get('status','')).lower() in ('expired','superseded','deleted','inactive','revoked'):continue
                            if item['memory_id'] in seen:continue
                            seen.add(item['memory_id']);items.append(deepcopy(item))
                            if len(items)>=10:break
                        if not items:status='no_match'
                    results[kind]={'retrieval_status':status,'retrieved':items}
            except Exception:
                if kind=='profile':results[kind]={f:{'status':'failed','value':None} for f in fields}
                else:results[kind]={'retrieval_status':'failed','retrieved':[]}
        for job in unfinished:job.cancel()
    finally:
        # A timed-out running thread cannot be killed; the service must also own its I/O timeout.
        pool.shutdown(wait=False,cancel_futures=True)
    return results


def merge_context(user_facts,profile,memory):
    facts={k:fact(v['value'],k,'profile_snapshot') for k,v in profile.items() if v['status']=='available'}
    saved=profile.get('financial_profile.reported_monthly_savings_capacity_krw') or {}
    if saved.get('status')=='available' and type(saved.get('value')) is int and 0 <= saved['value'] <= 100_000_000:
        facts['monthly_contribution_krw']=fact(saved['value'], 'financial_profile.reported_monthly_savings_capacity_krw', 'profile_snapshot')
    # Memory items are references only; free-form memory is never a current balance or rate.
    conflicts=[]
    for k,v in user_facts.items():
        if k in facts and v.get('value') is not None and facts[k]['value']!=v['value']:
            conflicts.append({'field':k,'resolution':'current_user_report_for_consultation_only'})
        facts[k]=deepcopy(v)
    # Only use matching verified active holding fields, not an arbitrary first holding.
    records=(profile.get('financial_profile.holdings') or {}).get('value') or []
    name=(facts.get('contract_name') or {}).get('value')
    if isinstance(records,list) and name:
        matches=[r for r in records if isinstance(r,dict) and r.get('status')=='active' and r.get('product_name')==name]
        if len(matches)==1:
            r=matches[0]
            for dest,src in {'contract_principal_krw':'principal_krw','contract_monthly_krw':'monthly_contribution_krw','contract_rate_pct':'annual_rate_pct'}.items():
                if dest not in facts and r.get(src) is not None:facts[dest]=fact(r[src],src,'profile_snapshot')
    return facts,conflicts
