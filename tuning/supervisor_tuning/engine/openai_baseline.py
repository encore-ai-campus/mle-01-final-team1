"""Paid Responses API baseline. Resume completed rows, never retry silently."""
from __future__ import annotations
import json
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from .primary_data import record_fields, primary_input, routing_schema, interpret, evaluate_records, hash_value, read_json, write_json


def predict_openai(inp, cat, prompt, *, model, api_key, strict=True, max_tokens=2400,
                   temperature=None, reasoning_effort=None, timeout=120, opener=urlopen, include_catalog=True):
    if not model.strip() or not api_key.strip(): raise ValueError('OPENAI_MODEL_AND_KEY_REQUIRED')
    body={'model':model,'instructions':prompt,'input':json.dumps(primary_input(inp,cat,include_catalog=include_catalog),ensure_ascii=False),
          'max_output_tokens':max_tokens,'store':False,'truncation':'disabled'}
    if strict: body['text']={'format':{'type':'json_schema','name':'supervisor_primary','strict':True,'schema':routing_schema(cat)}}
    if temperature is not None: body['temperature']=temperature
    if reasoning_effort is not None: body['reasoning']={'effort':reasoning_effort}
    req=Request('https://api.openai.com/v1/responses',data=json.dumps(body,ensure_ascii=False).encode(),
                headers={'Authorization':'Bearer '+api_key,'Content-Type':'application/json'},method='POST')
    start=time.perf_counter()
    try:
        with opener(req,timeout=timeout) as response: raw=json.load(response)
    except HTTPError as exc: raise RuntimeError(f'OpenAI HTTP {exc.code}: check model, quota, rate limit, request options.') from None
    except (URLError,TimeoutError,OSError,ValueError) as exc: raise RuntimeError(f'OpenAI transport: {type(exc).__name__}') from None
    elapsed=(time.perf_counter()-start)*1000
    if raw.get('status') not in ('completed','incomplete') or not isinstance(raw.get('output'),list) or not raw.get('model'):
        raise RuntimeError('OPENAI_RESPONSE_ENVELOPE')
    parts=[c for i in raw['output'] if isinstance(i,dict) for c in i.get('content',[]) if isinstance(c,dict)]
    text=''.join(c['text'] for c in parts if c.get('type')=='output_text' and isinstance(c.get('text'),str))
    result=interpret(text,cat)
    if raw['status']!='completed': result.update(predicted=None,error='OPENAI_INCOMPLETE')
    if any(c.get('type')=='refusal' for c in parts): result.update(predicted=None,error='OPENAI_REFUSAL')
    usage=raw.get('usage') or {}; detail=usage.get('input_tokens_details') or {}; detail2=usage.get('output_tokens_details') or {}
    tokens={k:usage.get(k) for k in ('input_tokens','output_tokens','total_tokens')}
    tokens.update(cached_input_tokens=detail.get('cached_tokens'),reasoning_tokens=detail2.get('reasoning_tokens'))
    tokens={k:v if type(v) is int and v>=0 else None for k,v in tokens.items()}
    return {'raw':text,**result,'latency_ms':elapsed,'generated_tokens':tokens['output_tokens'],'usage':tokens,'resolved_model':raw['model'],'response_status':raw['status']}


def run_openai_eval(rows, cat, prompt, out, tag, *, model, api_key, strict=True,
                    max_tokens=2400, temperature=None, reasoning_effort=None,timeout=120,
                    progress=lambda x:x,opener=urlopen,include_catalog=True,expected_resolved_model=None):
    """Incrementally persist completed calls. Reject cache under changed inputs/settings."""
    if not rows:raise ValueError('Empty API evaluation')
    out.mkdir(parents=True,exist_ok=True)
    cfg={'requested_model':model,'strict_schema':strict,'max_tokens':max_tokens,'temperature':temperature,
         'reasoning_effort':reasoning_effort,'store':False,'include_catalog':include_catalog,'input_hash':hash_value([r['input'] for r in rows]),
         'row_ids':[r['id'] for r in rows],'gold_hash':hash_value([r['output'] for r in rows]),'accepted_hash':hash_value([r.get('accepted_outputs',[r['output']]) for r in rows]),
         'catalog_hash':hash_value(cat),'prompt_hash':hash_value(prompt),'expected_resolved_model':expected_resolved_model}
    state_path=out/f'{tag}_journal.json'
    if (out/f'{tag}_revision_conflict.json').exists():raise RuntimeError('API_MODEL_REVISION_CONFLICT: prior mismatch recorded; use a new run or review the pinned model')
    if state_path.exists():
        state=read_json(state_path)
        if state['config']!=cfg: raise ValueError('API_CACHE_CONFIG_MISMATCH: use another RUN_NAME')
    else:
        state={'config':cfg,'records':[]};write_json(state_path,state)
    records=state['records'];n=len(records)
    if n>len(rows) or [r['id'] for r in records]!=cfg['row_ids'][:n]: raise ValueError('API_CACHE_ROW_ORDER')
    revisions={r['resolved_model'] for r in records}
    if len(revisions)>1 or (expected_resolved_model and revisions and revisions!={expected_resolved_model}):
        raise RuntimeError('MIXED_API_MODEL_REVISIONS: previous results retained; use a new run with a pinned model')
    expected=expected_resolved_model or (next(iter(revisions)) if revisions else None)
    for row in progress(rows[n:]):
        result=predict_openai(row['input'],cat,prompt,model=model,api_key=api_key,strict=strict,max_tokens=max_tokens,
                    temperature=temperature,reasoning_effort=reasoning_effort,timeout=timeout,opener=opener,include_catalog=include_catalog)
        if expected and result['resolved_model']!=expected:
            write_json(out/f'{tag}_revision_conflict.json',{'id':row['id'],'expected_model':expected,'actual_model':result['resolved_model'],'usage':result['usage']})
            raise RuntimeError('MIXED_API_MODEL_REVISIONS: stopped after first mismatch; no mixed scores. Use a new run or pinned API model.')
        expected=result['resolved_model']
        records.append({**record_fields(row),**result})
        write_json(state_path,state)
    if len(records)!=len(rows) or len({r['resolved_model'] for r in records})!=1: raise RuntimeError('INCOMPLETE_OR_MIXED_API_EVAL')
    metrics=evaluate_records(records,cat)
    usage={k:sum(r['usage'][k] for r in records) if all(r['usage'][k] is not None for r in records) else None for k in records[0]['usage']}
    meta={**cfg,'resolved_model':records[0]['resolved_model'],'n':len(records),'usage':usage,
          'latency_scope':'API round trip; no paid warmup'}
    write_json(out/f'{tag}_predictions.json',records);write_json(out/f'{tag}_metrics.json',metrics);write_json(out/f'{tag}_metadata.json',meta)
    return records,metrics,meta
