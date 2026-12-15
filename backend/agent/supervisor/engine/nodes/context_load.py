"""Authenticated read-only preflight. The two independent ports share no mutable State."""
from concurrent.futures import ThreadPoolExecutor, wait
from copy import deepcopy
from hashlib import sha256

from agent.graph.execution_policy import budget_scope, measured
from agent.supervisor.engine.state import create_working_state
from agent.supervisor.services.profile_inspection import inspect_fields
from agent.supervisor.services.ports import MEMORY_TYPES, normalize_memory_result, select_memory_items
from agent.supervisor.services.memory import call_memory
from agent.supervisor.services.advice import prior_advice_observation

TERMINAL = {'found','no_match','failed','access_denied'}

def load(supervisor, source, fields, query, *, timeout=12):
    work=create_working_state(source)
    fields=list(dict.fromkeys(fields)); query=(query or '')[:300]
    previous=deepcopy(source.get('memory') or {})
    same=(previous.get('retrieval_turn_id')==source.get('turn_id') and previous.get('retrieval_consultation_id')==source.get('consultation_id'))
    # Reuse only the authenticated snapshot from the same turn. A resumed HTTP
    # request may have a new turn ID; profile/memory freshness remains API-owned.
    digest=sha256(query.encode('utf-8')).hexdigest() if query else None
    resume_same=(source.get('phase')=='waiting_for_user' and query and
                 previous.get('retrieval_consultation_id')==source.get('consultation_id') and
                 previous.get('retrieval_context_digest')==digest and
                 previous.get('prefetch_status') in {'found','no_match','access_denied'})
    cached=(same and previous.get('prefetch_status') in TERMINAL) or resume_same
    args={'query':query,'limit':10,'memory_types':list(MEMORY_TYPES)}
    request={'operation':'inspect','instruction':'템플릿 관련 프로필 일괄 조회(필수 질문과 조회 범위는 별개)','is_temporary':True,'fields':fields}
    budget=supervisor.budget
    def profile():
        with budget_scope(budget),measured(budget,'context.profile'):
            return inspect_fields(supervisor,deepcopy(work),fields)
    def memory():
        with budget_scope(budget),measured(budget,'context.memory'):
            port=supervisor.ports.retrieve_memory or supervisor.ports.load_memory_context
            return call_memory(port,args) if port else {'retrieval_status':'not_requested','retrieved':[]}
    results={}
    pool=ThreadPoolExecutor(max_workers=2,thread_name_prefix='supervisor-context')
    jobs={}
    try:
        if fields:jobs['profile']=pool.submit(profile)
        if query and not cached:jobs['memory']=pool.submit(memory)
        done,unfinished=wait(jobs.values(),timeout=timeout)
        for key,future in jobs.items():
            try:
                if future not in done:raise TimeoutError()
                results[key]=future.result()
            except Exception:
                results[key]=({'profile':{},'field_status':dict.fromkeys(fields,'failed'),'missing_info':[]} if key=='profile' else {'retrieval_status':'failed','retrieved':[]})
        for future in unfinished:future.cancel()
    finally:
        # Port/database drivers must also have connection and statement timeouts.
        # A running Python thread cannot be forcibly cancelled.
        pool.shutdown(wait=False,cancel_futures=True)
    if fields:
        work['observations'].append({'name':'profile_agent','request':request,'result':results['profile']})
    if cached:
        try: m=normalize_memory_result(previous)
        except Exception: m={'retrieval_status':'failed','retrieved':[]}
    else:m=results.get('memory',{'retrieval_status':'not_requested','retrieved':[]})
    status=m['retrieval_status']
    mem={'retrieval_turn_id':source.get('turn_id'),'retrieval_consultation_id':source.get('consultation_id'),
         'prefetch_status':status,'retrieval_status':status,'retrieved':select_memory_items(m['retrieved'],10)}
    if digest:mem['retrieval_context_digest']=digest
    if previous.get('last_advice_ref'):mem['last_advice_ref']=previous['last_advice_ref']
    source['memory']=mem;work['source']=source
    if query and not cached:
        work['observations'].append({'name':'retrieve_memory','request':args,'result':m})
    # Preserve prior advice only if authorization permits access, via the existing port.
    if status!='access_denied':
        try:
            prior=prior_advice_observation(source,supervisor.ports.load_advice_snapshot)
            if prior is not None:work['observations'].append(prior)
        except Exception:supervisor._note('PRIOR_ADVICE_UNAVAILABLE')
    supervisor._emit('context_join',{'profile_requested':len(fields),'profile_status':(results.get('profile') or {}).get('field_status',{}),'memory_status':status,'memory_reused':cached,'parallel':len(jobs)==2},route='requirements')
    return work
