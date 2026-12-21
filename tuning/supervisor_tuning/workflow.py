"""Persistent, notebook-friendly stage orchestration; no production backend imports."""
from __future__ import annotations
import os
import re
from pathlib import Path
from primary_data import (load_catalog,read_json,write_json,hash_file,hash_value,validate_rows,
                          check_isolation,stratified_subset,stratified_smoke,output_prompt,equivalent,ids,compact,routing_schema,
                          LEARNED_PROMPT,coverage,match_expected,adapter_digest)

ROOT=Path(__file__).resolve().parent


def load_api_key(root=ROOT, environ=None):
    """Only read OPENAI_API_KEY from tuning/.env, with process env fallback.
    No load_dotenv on the repo root and no other environment values imported.
    """
    from dotenv import dotenv_values
    env=Path(root).parent/'.env'
    value=(dotenv_values(env,interpolate=False).get('OPENAI_API_KEY') if env.is_file() else None)
    key=(value or (os.environ if environ is None else environ).get('OPENAI_API_KEY','')).strip()
    if not key:
        raise ValueError('Set OPENAI_API_KEY in tuning/.env (copy tuning/.env.example).')
    return key


def rank_key(metrics):
    """Descending exact, macro-F1, validity, then lower latency; no test scores."""
    return (metrics['exact_match'],metrics.get('template_macro_f1_supported') or 0,
            metrics['valid_rate'],-(metrics.get('latency_mean_ms') if metrics.get('latency_mean_ms') is not None else float('inf')))


def _safe_name(value):
    if not isinstance(value,str) or not re.fullmatch(r'[a-zA-Z0-9_-]+',value):
        raise ValueError('Run/model/method key must use letters, digits, _ or -')
    return value


def _freeze(path,value):
    if path.exists():
        if read_json(path)!=value:raise ValueError(f'{path.name}: configuration changed. Use a new run_name.')
    else:write_json(path,value)


def validate_config(cfg,models,methods):
    _safe_name(cfg['run_name'])
    for table in (models,methods):
        keys=[_safe_name(x['key']) for x in table]
        if not keys or len(keys)!=len(set(keys)):raise ValueError('Duplicate/empty config keys')
    if not 1<=cfg['top_k']<=len(models):raise ValueError('top_k')
    if cfg['openai_reasoning_effort'] not in (None,'none','minimal','low','medium','high','xhigh'):
        raise ValueError('Invalid OpenAI reasoning effort; match the production Decision configuration')
    if cfg['max_length']<=cfg['max_new_tokens'] or cfg['max_new_tokens']<=0:raise ValueError('Token budget')
    if cfg['pilot_train_limit']<1 or cfg['batch_size']<1 or cfg['grad_accum']<1 or cfg.get('checkpoint_steps',50)<1:raise ValueError('Training config')
    if not cfg['smoke'] and (cfg['dev_limit'] is not None or cfg['pilot_max_steps']!=-1):
        raise ValueError('Full experiment requires all dev rows and no pilot step cap')
    if cfg['smoke'] and (cfg['dev_limit'] is None or cfg['dev_limit']<12 or cfg['pilot_max_steps']<1):
        raise ValueError('Smoke requires explicit dev limit and pilot step cap')
    if cfg['gpu_hourly_usd'] is not None and cfg['gpu_hourly_usd']<0:raise ValueError('GPU price')
    if not any(m['key']=='lora16' and m['quantization']=='bf16' for m in methods):raise ValueError('Missing common pilot method lora16')
    if any(m['family'] not in ('causal','gemma3') for m in models):raise ValueError('Unsupported model family')
    if any(m['quantization'] not in ('bf16','nf4') or m['rank']<1 or m['alpha']<1 for m in methods):raise ValueError('Unsupported method')


class Workflow:
    def __init__(self, root=ROOT, *, freeze=True):
        self.root=Path(root).resolve();self.data=self.root/'data'
        self.cfg=read_json(self.root/'configs/run.json')
        self.models=read_json(self.root/'configs/models.json');self.methods=read_json(self.root/'configs/training.json')
        validate_config(self.cfg,self.models,self.methods)
        self.model_map={m['key']:m for m in self.models};self.method_map={m['key']:m for m in self.methods}
        self.cat,self.production_prompt=load_catalog(self.data/'catalog.json',self.data/'selection_instructions.txt')
        self.baseline_prompt=output_prompt(self.production_prompt,self.cat)
        self.prompt=LEARNED_PROMPT
        self.splits={s:validate_rows(read_json(self.data/(s+'.json')),self.cat) for s in ('train','dev','test')}
        self.hashes={s:hash_file(self.data/(s+'.json')) for s in self.splits}
        manifest=read_json(self.data/'dataset_manifest.json')
        for s,h in self.hashes.items():
            if h!=manifest['splits'][s]['sha256']:raise ValueError(f'{s}: manifest hash mismatch')
        extra=read_json(self.data/'composition_manifest.json')
        self.extension_hashes={}
        for split in self.splits:
            path=self.data/f'composition_{split}.json';h=hash_file(path);item=extra['splits'][split]
            if h!=item['sha256'] or self.hashes[split]!=item['source_sha256']:raise ValueError('Composition manifest mismatch: '+split)
            additions=validate_rows(read_json(path),self.cat)
            source_ids={r['id'] for r in self.splits[split]}
            if set(extra['provenance'][split])!={r['id'] for r in additions} or any(not set(v)<=source_ids for v in extra['provenance'][split].values()):raise ValueError('Cross-split composition source')
            self.splits[split]+=additions;self.extension_hashes[split]=h
        self.audit=check_isolation(self.splits,set(read_json(self.data/'protected_fingerprints.json')['hashes']))
        self.coverage={s:coverage(rows,self.cat) for s,rows in self.splits.items()}
        if routing_schema(self.cat)!=read_json(self.data/'routing_schema.json'):raise ValueError('Routing schema mismatch')
        self.dev=stratified_smoke(self.splits['dev'],self.cfg['dev_limit'],self.cfg['seed']) if self.cfg['smoke'] else list(self.splits['dev'])
        self.pilot=(stratified_smoke if self.cfg['smoke'] else stratified_subset)(self.splits['train'],self.cfg['pilot_train_limit'],self.cfg['seed'])
        self.out=self.root/'runs'/self.cfg['run_name']
        self.experiment={'config':self.cfg,'models':self.models,'methods':self.methods,'data_sha256':self.hashes,
            'catalog_hash':hash_value(self.cat),'prompt_hash':hash_value(self.prompt),'baseline_prompt_hash':hash_value(self.baseline_prompt),
            'protocol':'learned_no_catalog_v2','extension_sha256':self.extension_hashes,
            'code_sha256':{name:hash_file(ROOT/name) for name in ('primary_data.py','local_model.py','openai_baseline.py','workflow.py','official_eval.py')},
            'official_sha256':hash_file(self.data/'official_primary_source.json'),
            'dev_ids':[r['id'] for r in self.dev],'pilot_ids':[r['id'] for r in self.pilot]}
        if freeze:
            if not self.cfg['openai_model'].strip():raise ValueError('Set openai_model before starting the experiment')
            missing=[m['key'] for m in self.models if m.get('license_review') and m['key'] not in self.cfg['license_reviewed']]
            if missing:raise ValueError('Review license/access terms before starting: '+', '.join(missing))
            self.out.mkdir(parents=True,exist_ok=True)
            _freeze(self.out/'experiment.json',self.experiment)
        os.environ.setdefault('HF_HOME',str(self.root.parent/'hf_cache'))

    def _model_revision(self,key):
        from huggingface_hub import model_info
        spec=self.model_map[key];path=self.out/'model_revisions.json'
        revisions=read_json(path) if path.exists() else {}
        if key in revisions:return revisions[key]
        if spec.get('license_review') and key not in self.cfg['license_reviewed']:
            raise RuntimeError(f'{key}: review model license/access terms and add key to license_reviewed before starting a new run')
        sha=model_info(spec['id'],revision=spec['revision']).sha
        if not sha:raise RuntimeError('Unable to resolve model revision')
        revisions[key]=sha;write_json(path,revisions);return sha

    def preflight(self,keys=None):
        from local_model import gpu_preflight,tokenizer_preflight
        result={'gpu':gpu_preflight(),'models':{}}
        for key in (keys if keys is not None else self.model_map):
            try:
                result['models'][key]={'ok':True,'tokens':tokenizer_preflight(self.model_map[key],self._model_revision(key),self.cat,self.baseline_prompt,self.prompt,self.cfg,self.dev,self.pilot if self.cfg['smoke'] else self.splits['train'])}
            except (RuntimeError,ValueError,OSError,ImportError) as exc:
                result['models'][key]={'ok':False,'error_type':type(exc).__name__}
                self.record_failure('base',key,exc)
                print('Preflight failed:',key,type(exc).__name__,str(exc)[:500])
        write_json(self.out/'preflight.json',result)
        return result

    def api(self,split='dev',strict=False):
        from openai_baseline import run_openai_eval
        from tqdm.auto import tqdm
        if not self.cfg['openai_model'].strip():raise ValueError('Set actual openai_model in configs/run.json')
        rows=self._rows(split);tag=f'openai_{"strict" if strict else "free"}_{split}'
        _,metrics,meta=run_openai_eval(rows,self.cat,self.production_prompt if strict else self.baseline_prompt,self.out/'api',tag,
            model=self.cfg['openai_model'],api_key=load_api_key(self.root),strict=strict,max_tokens=self.cfg['openai_max_tokens'],
            temperature=self.cfg['openai_temperature'],reasoning_effort=self.cfg['openai_reasoning_effort'],progress=lambda rows:tqdm(rows,desc=tag))
        if split!='dev':
            prior=read_json(self.out/'api'/f'openai_{"strict" if strict else "free"}_dev_metadata.json')
            if prior['resolved_model']!=meta['resolved_model']:raise RuntimeError('OpenAI revision differs from dev; do not compare as same model')
        return metrics

    def _rows(self,split):
        if split=='dev':return self.dev
        self._final_ready()
        if split=='test':return self.splits['test']
        if split=='official':
            from official_eval import load_official
            rows,meta=load_official(self.data,self.cat)
            write_json(self.out/'official_projection.json',meta)
            if not rows:raise ValueError('No valid official cases')
            return rows
        raise ValueError('split')

    def base(self,key,split='dev'):
        from local_model import evaluate_local
        rows=self._rows(split)
        return evaluate_local(self.model_map[key],self._model_revision(key),'bf16',None,rows,self.cat,self.baseline_prompt,self.cfg,
                              self.out/'base'/key,split,include_catalog=True)

    def _read_base(self,key,split='dev'):
        result=read_json(self.out/'base'/key/f'{split}_result.json')
        self._check_result(result,self._rows(split),include_catalog=True);return result

    def _check_result(self,result,rows,*,include_catalog=False):
        if result['signature']['rows_hash']!=hash_value(rows) or [r['id'] for r in result['records']]!=[r['id'] for r in rows]:
            raise ValueError('Comparison rows differ')
        if result['signature']['catalog_hash']!=hash_value(self.cat) or result['signature']['prompt_hash']!=hash_value(self.baseline_prompt if include_catalog else self.prompt) or result['signature'].get('include_catalog') is not include_catalog:
            raise ValueError('Comparison prompt/catalog mode differs')

    def api_metrics(self,split='dev',strict=False):
        prefix=self.out/'api'/f'openai_{"strict" if strict else "free"}_{split}'
        metrics=read_json(str(prefix)+'_metrics.json');meta=read_json(str(prefix)+'_metadata.json')
        rows=self._rows(split)
        if meta['row_ids']!=[r['id'] for r in rows] or meta['gold_hash']!=hash_value([r['output'] for r in rows]) or meta.get('accepted_hash')!=hash_value([r.get('accepted_outputs',[r['output']]) for r in rows]):raise ValueError('API rows differ')
        if meta['catalog_hash']!=hash_value(self.cat) or meta['prompt_hash']!=hash_value(self.production_prompt if strict else self.baseline_prompt):raise ValueError('API prompt differs')
        if split!='dev':
            prior=read_json(self.out/'api'/f'openai_{"strict" if strict else "free"}_dev_metadata.json')
            if meta['resolved_model']!=prior['resolved_model']:raise ValueError('API resolved model changed')
        return metrics,meta

    def _failure_path(self,stage,key):
        parts=key.split('/')
        if stage=='base' and len(parts)==1 and parts[0] in self.model_map:
            return self.out/'base'/parts[0]/'dev_result.json',self.out/'shortlist.json'
        if stage=='pilot' and len(parts)==2 and parts[0] in self.model_map and parts[1] in self.method_map:
            return self.out/'pilots'/parts[0]/parts[1]/'dev_result.json',self.out/('pilot_model.json' if parts[1]=='lora16' else 'final_choice.json')
        raise ValueError('Unknown stage/key')

    def excluded(self,stage,key):
        path=self.out/'exclusions.json'
        return f'{stage}/{key}' in (read_json(path) if path.is_file() else {})

    def record_failure(self,stage,key,exc):
        result,lock=self._failure_path(stage,key)
        if result.exists() or lock.exists():return
        path=self.out/'failures.json';data=read_json(path) if path.exists() else {}
        # Avoid persisting raw exception text (provider tokens, paths, etc.).
        tag=f'{stage}/{key}';data.setdefault(tag,[]).append({'type':type(exc).__name__})
        write_json(path,data)

    def exclude_failed(self,stage,key,reason):
        result,lock=self._failure_path(stage,key)
        if result.exists() or lock.exists():raise ValueError('Cannot exclude completed or frozen candidate')
        path=self.out/'failures.json';tag=f'{stage}/{key}'
        if not path.exists() or tag not in read_json(path):raise ValueError('Record actual failure before excluding')
        if not isinstance(reason,str) or not reason.strip():raise ValueError('Explicit exclusion reason required')
        path=self.out/'exclusions.json';data=read_json(path) if path.exists() else {}
        data[tag]={'reason':reason.strip()};write_json(path,data)
        return data[tag]

    def try_candidate(self,stage,key,fn):
        if self.excluded(stage,key):
            print('Explicitly excluded:',stage,key);return None
        try:return fn()
        except (RuntimeError,ValueError,OSError,ImportError) as exc:
            self.record_failure(stage,key,exc)
            print('FAILED:',stage,key,type(exc).__name__,str(exc)[:500]);return None

    def benchmark_table(self,require_all=False):
        rows=[]
        for m in self.models:
            if self.excluded('base',m['key']):continue
            try:r=self._read_base(m['key']);rows.append(self._summary(m['key']+' (catalog)',r['metrics'],r['meta']))
            except FileNotFoundError:
                if require_all:raise
        for strict in (False,True):
            if strict and not self.cfg['openai_strict_additional']:continue
            try:m,meta=self.api_metrics(strict=strict);rows.append(self._summary('openai_strict' if strict else 'openai_free',m,{}))
            except FileNotFoundError:
                if require_all:raise
        return rows

    def shortlist(self,confirm=False):
        self.benchmark_table(require_all=True)
        ranked=sorted((key for key in self.model_map if not self.excluded('base',key)),key=lambda key:rank_key(self._read_base(key)['metrics']),reverse=True)
        if not ranked:raise RuntimeError('No successful local baseline')
        result={'candidates':ranked[:self.cfg['top_k']],'ranking':ranked,'basis':'catalog-aware zero-shot dev ranking; final choice uses no-catalog SFT dev results; OpenAI reference not trainable'}
        if confirm:_freeze(self.out/'shortlist.json',result)
        return result

    def pilot_train(self,key,method_key,resume=False):
        from local_model import train_adapter,evaluate_local
        shortlist=read_json(self.out/'shortlist.json')['candidates']
        if key not in shortlist or self.excluded('pilot',key+'/'+method_key):raise ValueError('Model is not eligible for this pilot')
        if method_key!='lora16' and key!=self.pilot_model(confirm=False):raise ValueError('Method comparison only on winning common pilot model')
        method=self.method_map[method_key];spec=self.model_map[key];revision=self._model_revision(key)
        out=self.out/'pilots'/key/method_key
        t=train_adapter(spec,revision,method,self.pilot,self.dev,self.cat,self.prompt,self.cfg,out,resume=resume)
        e=evaluate_local(spec,revision,method['quantization'],out/'adapter',self.dev,self.cat,self.prompt,self.cfg,out,'dev',include_catalog=False)
        return self._summary(key+'/'+method_key,e['metrics'],e['meta'],t)

    def _pilot(self,key,method):
        p=self.out/'pilots'/key/method
        r=read_json(p/'dev_result.json');t=read_json(p/'training_result.json');self._check_result(r,self.dev)
        return r,t

    def pilot_model(self,confirm=False):
        shortlist=read_json(self.out/'shortlist.json')['candidates']
        eligible=[k for k in shortlist if not self.excluded('pilot',k+'/lora16')]
        if not eligible:raise RuntimeError('No successful common pilot')
        winner=max(eligible,key=lambda k:rank_key(self._pilot(k,'lora16')[0]['metrics']))
        if confirm:_freeze(self.out/'pilot_model.json',{'model_key':winner,'basis':'common BF16 LoRA16 pilot dev result'})
        return winner

    def pilot_table(self):
        shortlist=read_json(self.out/'shortlist.json')['candidates'];rows=[]
        for key in shortlist:
            for method in self.methods:
                try:r,t=self._pilot(key,method['key']);rows.append(self._summary(key+'/'+method['key'],r['metrics'],r['meta'],t))
                except FileNotFoundError:continue
        return rows

    def freeze_final(self,confirm=False):
        winner=self.pilot_model(confirm=False)
        if read_json(self.out/'pilot_model.json')['model_key']!=winner:raise ValueError('Pilot selection changed')
        eligible=[k for k in self.method_map if not self.excluded('pilot',winner+'/'+k)]
        method=max(eligible,key=lambda k:rank_key(self._pilot(winner,k)[0]['metrics']))
        decision={'model_key':winner,'model_revision':self._model_revision(winner),'method_key':method,'smoke':self.cfg['smoke'],'inference_protocol':'learned_no_catalog_v2',
                  'basis':'same dev, chosen model pilot with LoRA16/LoRA32/QLoRA16; best raw exact then macro-F1/validity/latency'}
        if confirm:_freeze(self.out/'final_choice.json',decision)
        return decision

    def final_train(self,resume=False):
        from local_model import train_adapter,evaluate_local
        if self.cfg['smoke']:raise ValueError('Smoke run cannot perform final training or held-out test; create full run')
        choice=read_json(self.out/'final_choice.json');key=choice['model_key'];method=self.method_map[choice['method_key']];spec=self.model_map[key]
        out=self.out/'final';revision=choice['model_revision']
        t=train_adapter(spec,revision,method,self.splits['train'],self.dev,self.cat,self.prompt,self.cfg,out,final=True,resume=resume)
        e=evaluate_local(spec,revision,method['quantization'],out/'adapter',self.dev,self.cat,self.prompt,self.cfg,out,'dev',include_catalog=False)
        return self._summary(key+'/'+method['key'],e['metrics'],e['meta'],t)

    def _final_ready(self):
        if self.cfg['smoke']:raise ValueError('Held-out test forbidden in smoke mode')
        choice=read_json(self.out/'final_choice.json');t=read_json(self.out/'final/training_result.json')
        if not t['signature']['final'] or t['signature'].get('include_catalog') is not False or t['signature']['train_hash']!=hash_value(self.splits['train']):raise ValueError('Final full training incomplete')
        if t['signature']['model']['key']!=choice['model_key'] or t['signature']['method']['key']!=choice['method_key']:raise ValueError('Final training selection mismatch')
        result=read_json(self.out/'final/dev_result.json');self._check_result(result,self.dev)
        sig=t['signature'];esig=result['signature']
        if sig['revision']!=choice['model_revision'] or sig['prompt_hash']!=hash_value(self.prompt) or esig['revision']!=choice['model_revision'] or esig['quantization']!=self.method_map[choice['method_key']]['quantization']:
            raise ValueError('Final revision, prompt or precision mismatch')
        # Hash the tested adapter once per workflow instance (and explicitly again on export).
        if not hasattr(self,'_verified_adapter_hash'):
            self._verified_adapter_hash=adapter_digest(self.out/'final/adapter')
        if esig.get('adapter_hash')!=self._verified_adapter_hash:raise ValueError('Final adapter differs from evaluated dev adapter')
        return choice

    def matched_base(self,split='test'):
        choice=self._final_ready();rows=self._rows(split)
        result=read_json(self.out/'final'/f'{split}_base_matched_result.json')
        self._check_result(result,rows,include_catalog=False)
        if result['signature']['quantization']!=self.method_map[choice['method_key']]['quantization'] or result['signature'].get('adapter_hash') is not None:
            raise ValueError('Matched base precision/adapter mismatch')
        return result

    def final_test(self,split='test'):
        from local_model import evaluate_local
        if split not in ('test','official'):raise ValueError('Held-out split')
        choice=self._final_ready();key=choice['model_key'];revision=choice['model_revision'];spec=self.model_map[key];method=self.method_map[choice['method_key']]
        rows=self._rows(split)
        # Same input/precision for the training-effect comparison; production baseline is separate.
        if split=='test':self.api(split,False)
        if self.cfg['openai_strict_additional']:self.api(split,True)
        elif split=='official':self.api(split,False)
        self.base(key,split)
        evaluate_local(spec,revision,method['quantization'],None,rows,self.cat,self.prompt,self.cfg,self.out/'final',split+'_base_matched',include_catalog=False)
        evaluate_local(spec,revision,method['quantization'],self.out/'final/adapter',rows,self.cat,self.prompt,self.cfg,self.out/'final',split,include_catalog=False)
        return self.final_table(split)

    def final_table(self,split='test'):
        choice=self._final_ready();rows=self._rows(split);key=choice['model_key']
        result=read_json(self.out/'final'/f'{split}_result.json');self._check_result(result,rows)
        if result['signature'].get('adapter_hash')!=self._verified_adapter_hash:raise ValueError('Tested adapter hash differs')
        base=self._read_base(key,split)
        table=[self._summary('Base BF16 + catalog',base['metrics'],base['meta']),self._summary('Tuned (no catalog)',result['metrics'],result['meta'])]
        if split!='dev':
            matched=self.matched_base(split);table.append(self._summary('Base matched (no catalog)',matched['metrics'],matched['meta']))
        for strict in (False,True):
            if strict and not self.cfg['openai_strict_additional']:continue
            if split=='official' and not strict and self.cfg['openai_strict_additional']:continue
            m,meta=self.api_metrics(split,strict);table.append(self._summary('OpenAI strict (production + catalog)' if strict else 'OpenAI free + catalog',m,{}))
        return table

    def error_rows(self,split='test'):
        key=self._final_ready()['model_key'];base=self.matched_base(split)['records'];tuned=read_json(self.out/'final'/f'{split}_result.json')['records']
        api_mode='strict' if self.cfg['openai_strict_additional'] else 'free'
        api=read_json(self.out/'api'/f'openai_{api_mode}_{split}_predictions.json')
        before={r['id']:r for r in base};api_by={r['id']:r for r in api}
        return [{'id':r['id'],'kind':r['kind'],'question':r['question'],'gold':compact(match_expected(r,self.cat)),
                 'Base':compact(before[r['id']]['predicted']),'Tuned':compact(r['predicted']),
                 'OpenAI':compact(api_by[r['id']]['predicted']),'raw':r['raw'],'error':r['error'],
                 'regression':equivalent(before[r['id']]['predicted'],match_expected(before[r['id']],self.cat)),
                 'missed':','.join(sorted(ids(match_expected(r,self.cat))-ids(r['predicted']))),'extra':','.join(sorted(ids(r['predicted'])-ids(match_expected(r,self.cat))))}
                for r in tuned if not equivalent(r['predicted'],match_expected(r,self.cat))]

    def _summary(self,name,m,meta,training=None):
        keys=('n','exact_match','route_accuracy','template_exact','template_micro_precision','template_micro_recall','template_micro_f1',
            'template_macro_f1_supported','strategy_positive_exact','strategy_false_positive_rate','multi_template_exact','active_context_exact',
            'valid_rate','json_valid_rate','latency_mean_ms','latency_p95_ms','missed_ids','extra_ids','template_supported_labels')
        row={'name':name,**{k:m.get(k) for k in keys},'infer_peak_allocated_gib':meta.get('peak_allocated_gib'),'infer_peak_reserved_gib':meta.get('peak_reserved_gib'),
             'infer_stage_seconds':meta.get('stage_seconds'),'mean_input_tokens':meta.get('mean_input_tokens'),'max_input_tokens':meta.get('max_input_tokens'),'include_catalog':meta.get('include_catalog'),'train_seconds':None,'train_peak_allocated_gib':None,'train_peak_reserved_gib':None}
        if training:
            row.update(train_seconds=training['train_seconds'],train_peak_allocated_gib=training['peak_allocated_gib'],train_peak_reserved_gib=training['peak_reserved_gib'])
        if self.cfg['gpu_hourly_usd'] is not None and meta.get('stage_seconds') is not None:
            row['estimated_stage_gpu_usd']=self.cfg['gpu_hourly_usd']*(meta['stage_seconds']+(row['train_seconds'] or 0))/3600
        return row
