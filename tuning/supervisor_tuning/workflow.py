"""Persistent, notebook-friendly stage orchestration; no production backend imports."""
from __future__ import annotations
import os
import re
from pathlib import Path
from primary_data import (load_catalog,read_json,write_json,hash_file,hash_value,validate_rows,
                          check_isolation,stratified_subset,output_prompt,equivalent,ids,compact,routing_schema)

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
    if cfg['pilot_train_limit']<1 or cfg['batch_size']<1 or cfg['grad_accum']<1:raise ValueError('Training config')
    if not cfg['smoke'] and (cfg['dev_limit'] is not None or cfg['pilot_max_steps']!=-1):
        raise ValueError('Full experiment requires all dev rows and no pilot step cap')
    if cfg['smoke'] and (cfg['dev_limit'] is None or cfg['pilot_max_steps']<1):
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
        self.prompt=output_prompt(self.production_prompt,self.cat)
        self.splits={s:validate_rows(read_json(self.data/(s+'.json')),self.cat) for s in ('train','dev','test')}
        self.audit=check_isolation(self.splits,set(read_json(self.data/'protected_fingerprints.json')['hashes']))
        self.hashes={s:hash_file(self.data/(s+'.json')) for s in self.splits}
        manifest=read_json(self.data/'dataset_manifest.json')
        for s,h in self.hashes.items():
            if h!=manifest['splits'][s]['sha256']:raise ValueError(f'{s}: manifest hash mismatch')
        if routing_schema(self.cat)!=read_json(self.data/'routing_schema.json'):raise ValueError('Routing schema mismatch')
        self.dev=stratified_subset(self.splits['dev'],self.cfg['dev_limit'],self.cfg['seed'])
        self.pilot=stratified_subset(self.splits['train'],self.cfg['pilot_train_limit'],self.cfg['seed'])
        self.out=self.root/'runs'/self.cfg['run_name']
        self.experiment={'config':self.cfg,'models':self.models,'methods':self.methods,'data_sha256':self.hashes,
            'catalog_hash':hash_value(self.cat),'prompt_hash':hash_value(self.prompt),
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

    def api(self,split='dev',strict=False):
        from openai_baseline import run_openai_eval
        from tqdm.auto import tqdm
        if not self.cfg['openai_model'].strip():raise ValueError('Set actual openai_model in configs/run.json')
        if split=='test':self._final_ready()
        if split not in ('dev','test'):raise ValueError('split')
        rows=self.dev if split=='dev' else self.splits['test'];tag=f'openai_{"strict" if strict else "free"}_{split}'
        _,metrics,meta=run_openai_eval(rows,self.cat,self.production_prompt if strict else self.prompt,self.out/'api',tag,
            model=self.cfg['openai_model'],api_key=load_api_key(self.root),strict=strict,max_tokens=self.cfg['openai_max_tokens'],
            temperature=self.cfg['openai_temperature'],reasoning_effort=self.cfg['openai_reasoning_effort'],progress=lambda rows:tqdm(rows,desc=tag))
        if split=='test':
            prior=read_json(self.out/'api'/f'openai_{"strict" if strict else "free"}_dev_metadata.json')
            if prior['resolved_model']!=meta['resolved_model']:raise RuntimeError('OpenAI revision differs from dev; do not compare as same model')
        return metrics

    def base(self,key,split='dev'):
        from local_model import evaluate_local
        if split=='test':self._final_ready()
        if split not in ('dev','test'):raise ValueError('split')
        rows=self.dev if split=='dev' else self.splits['test']
        return evaluate_local(self.model_map[key],self._model_revision(key),'bf16',None,rows,self.cat,self.prompt,self.cfg,
                              self.out/'base'/key,split)

    def _read_base(self,key,split='dev'):
        result=read_json(self.out/'base'/key/f'{split}_result.json')
        expected=self.dev if split=='dev' else self.splits['test']
        self._check_result(result,expected);return result

    def _check_result(self,result,rows):
        if result['signature']['rows_hash']!=hash_value(rows) or [r['id'] for r in result['records']]!=[r['id'] for r in rows]:
            raise ValueError('Comparison rows differ')
        if result['signature']['catalog_hash']!=hash_value(self.cat) or result['signature']['prompt_hash']!=hash_value(self.prompt):
            raise ValueError('Comparison prompt/catalog differs')

    def api_metrics(self,split='dev',strict=False):
        prefix=self.out/'api'/f'openai_{"strict" if strict else "free"}_{split}'
        metrics=read_json(str(prefix)+'_metrics.json');meta=read_json(str(prefix)+'_metadata.json')
        rows=self.dev if split=='dev' else self.splits['test']
        if meta['row_ids']!=[r['id'] for r in rows] or meta['gold_hash']!=hash_value([r['output'] for r in rows]):raise ValueError('API rows differ')
        if meta['catalog_hash']!=hash_value(self.cat) or meta['prompt_hash']!=hash_value(self.production_prompt if strict else self.prompt):raise ValueError('API prompt differs')
        if split=='test':
            prior=read_json(self.out/'api'/f'openai_{"strict" if strict else "free"}_dev_metadata.json')
            if meta['resolved_model']!=prior['resolved_model']:raise ValueError('API resolved model changed')
        return metrics,meta

    def benchmark_table(self,require_all=False):
        rows=[]
        for m in self.models:
            try:r=self._read_base(m['key']);rows.append(self._summary(m['key'],r['metrics'],r['meta']))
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
        ranked=sorted(self.model_map,key=lambda key:rank_key(self._read_base(key)['metrics']),reverse=True)
        result={'candidates':ranked[:self.cfg['top_k']],'ranking':ranked,'basis':'dev raw exact, macro F1, validity, latency; OpenAI reference not trainable'}
        if confirm:_freeze(self.out/'shortlist.json',result)
        return result

    def pilot_train(self,key,method_key,resume=False):
        from local_model import train_adapter,evaluate_local
        shortlist=read_json(self.out/'shortlist.json')['candidates']
        if key not in shortlist:raise ValueError('Model is not shortlisted')
        if method_key!='lora16' and key!=self.pilot_model(confirm=False):raise ValueError('Method comparison only on winning common pilot model')
        method=self.method_map[method_key];spec=self.model_map[key];revision=self._model_revision(key)
        out=self.out/'pilots'/key/method_key
        t=train_adapter(spec,revision,method,self.pilot,self.dev,self.cat,self.prompt,self.cfg,out,resume=resume)
        e=evaluate_local(spec,revision,method['quantization'],out/'adapter',self.dev,self.cat,self.prompt,self.cfg,out,'dev')
        return self._summary(key+'/'+method_key,e['metrics'],e['meta'],t)

    def _pilot(self,key,method):
        p=self.out/'pilots'/key/method
        r=read_json(p/'dev_result.json');t=read_json(p/'training_result.json');self._check_result(r,self.dev)
        return r,t

    def pilot_model(self,confirm=False):
        shortlist=read_json(self.out/'shortlist.json')['candidates']
        winner=max(shortlist,key=lambda k:rank_key(self._pilot(k,'lora16')[0]['metrics']))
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
        method=max(self.method_map,key=lambda k:rank_key(self._pilot(winner,k)[0]['metrics']))
        decision={'model_key':winner,'model_revision':self._model_revision(winner),'method_key':method,'smoke':self.cfg['smoke'],
                  'basis':'same dev, chosen model pilot with LoRA16/LoRA32/QLoRA16; best raw exact then macro-F1/validity/latency'}
        if confirm:_freeze(self.out/'final_choice.json',decision)
        return decision

    def final_train(self,resume=False):
        from local_model import train_adapter,evaluate_local
        if self.cfg['smoke']:raise ValueError('Smoke run cannot perform final training or held-out test; create full run')
        choice=read_json(self.out/'final_choice.json');key=choice['model_key'];method=self.method_map[choice['method_key']];spec=self.model_map[key]
        out=self.out/'final';revision=choice['model_revision']
        t=train_adapter(spec,revision,method,self.splits['train'],self.dev,self.cat,self.prompt,self.cfg,out,final=True,resume=resume)
        e=evaluate_local(spec,revision,method['quantization'],out/'adapter',self.dev,self.cat,self.prompt,self.cfg,out,'dev')
        return self._summary(key+'/'+method['key'],e['metrics'],e['meta'],t)

    def _final_ready(self):
        if self.cfg['smoke']:raise ValueError('Held-out test forbidden in smoke mode')
        choice=read_json(self.out/'final_choice.json');t=read_json(self.out/'final/training_result.json')
        if not t['signature']['final'] or t['signature']['train_hash']!=hash_value(self.splits['train']):raise ValueError('Final full training incomplete')
        if t['signature']['model']['key']!=choice['model_key'] or t['signature']['method']['key']!=choice['method_key']:raise ValueError('Final training selection mismatch')
        self._check_result(read_json(self.out/'final/dev_result.json'),self.dev)
        return choice

    def final_test(self):
        from local_model import evaluate_local
        choice=self._final_ready();key=choice['model_key'];revision=choice['model_revision'];spec=self.model_map[key];method=self.method_map[choice['method_key']]
        # Model selection is frozen before any held-out inference. Base BF16 is always reported.
        self.api('test',False)
        if self.cfg['openai_strict_additional']:self.api('test',True)
        self.base(key,'test')
        if method['quantization']=='nf4':
            evaluate_local(spec,revision,'nf4',None,self.splits['test'],self.cat,self.prompt,self.cfg,self.out/'final','test_base_nf4')
        evaluate_local(spec,revision,method['quantization'],self.out/'final/adapter',self.splits['test'],self.cat,self.prompt,self.cfg,self.out/'final','test')
        return self.final_table()

    def final_table(self,split='test'):
        choice=self._final_ready();rows=self.dev if split=='dev' else self.splits['test'];key=choice['model_key']
        result=read_json(self.out/'final'/f'{split}_result.json');self._check_result(result,rows)
        base=self._read_base(key,split)
        table=[self._summary('Base BF16',base['metrics'],base['meta']),self._summary('Tuned',result['metrics'],result['meta'])]
        if split=='test' and self.method_map[choice['method_key']]['quantization']=='nf4':
            quant=read_json(self.out/'final/test_base_nf4_result.json');self._check_result(quant,rows);table.append(self._summary('Base NF4',quant['metrics'],quant['meta']))
        for strict in (False,True):
            if strict and not self.cfg['openai_strict_additional']:continue
            m,meta=self.api_metrics(split,strict);table.append(self._summary('OpenAI strict (production)' if strict else 'OpenAI free',m,{}))
        return table

    def error_rows(self,split='test'):
        key=self._final_ready()['model_key'];base=self._read_base(key,split)['records'];tuned=read_json(self.out/'final'/f'{split}_result.json')['records']
        api=read_json(self.out/'api'/f'openai_free_{split}_predictions.json')
        before={r['id']:r for r in base};api_by={r['id']:r for r in api}
        return [{'id':r['id'],'kind':r['kind'],'question':r['question'],'gold':compact(r['expected']),
                 'Base':compact(before[r['id']]['predicted']),'Tuned':compact(r['predicted']),
                 'OpenAI':compact(api_by[r['id']]['predicted']),'raw':r['raw'],'error':r['error'],
                 'regression':equivalent(before[r['id']]['predicted'],r['expected']),
                 'missed':','.join(sorted(ids(r['expected'])-ids(r['predicted']))),'extra':','.join(sorted(ids(r['predicted'])-ids(r['expected'])))}
                for r in tuned if not equivalent(r['predicted'],r['expected'])]

    def _summary(self,name,m,meta,training=None):
        keys=('n','exact_match','route_accuracy','template_exact','template_micro_precision','template_micro_recall','template_micro_f1',
            'template_macro_f1_supported','strategy_positive_exact','strategy_false_positive_rate','multi_template_exact','active_context_exact',
            'valid_rate','json_valid_rate','latency_mean_ms','latency_p95_ms')
        row={'name':name,**{k:m.get(k) for k in keys},'infer_peak_allocated_gib':meta.get('peak_allocated_gib'),'infer_peak_reserved_gib':meta.get('peak_reserved_gib'),
             'infer_stage_seconds':meta.get('stage_seconds'),'train_seconds':None,'train_peak_allocated_gib':None,'train_peak_reserved_gib':None}
        if training:
            row.update(train_seconds=training['train_seconds'],train_peak_allocated_gib=training['peak_allocated_gib'],train_peak_reserved_gib=training['peak_reserved_gib'])
        if self.cfg['gpu_hourly_usd'] is not None and meta.get('stage_seconds') is not None:
            row['estimated_stage_gpu_usd']=self.cfg['gpu_hourly_usd']*(meta['stage_seconds']+(row['train_seconds'] or 0))/3600
        return row
