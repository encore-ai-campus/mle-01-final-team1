"""Single-GPU, revision-pinned text-only benchmark and completion-only SFT.
Heavy dependencies are imported inside GPU stages. Never silently truncate or repair outputs.
"""
from __future__ import annotations
import copy
import gc
import time
from pathlib import Path
from .run_recovery import load_journal, resume_checkpoint
from .primary_data import (messages, compact, canonical_output, interpret,
                          evaluate_records, write_json, read_json, hash_value, record_fields, LEARNED_PROMPT, adapter_digest)


def hub_token(spec):
    """Public candidates do not depend on a stale/gated-only HF token."""
    return True if spec.get('license_review') else False


def gpu():
    import torch
    if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
        raise RuntimeError('CUDA + BF16 supported GPU required (A40 48GB recommended).')
    return torch


def release_gpu():
    import torch
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def environment():
    import platform
    import importlib.metadata as md
    torch = gpu()
    return {'python': platform.python_version(), 'torch': str(torch.__version__),
            'cuda': torch.version.cuda, 'gpu': torch.cuda.get_device_name(0),
            'gpu_total_gib': torch.cuda.get_device_properties(0).total_memory / 2**30,
            **{p: md.version(p) for p in ('transformers', 'peft', 'accelerate', 'bitsandbytes')}}


def render_messages(msgs, model_spec):
    # Gemma 3's multimodal chat template expects a list of text blocks; no images are used.
    if model_spec['family'] == 'gemma3':
        return [{'role': r['role'], 'content': [{'type':'text', 'text':r['content']}]} for r in msgs]
    return msgs


class ChatFormat:
    def __init__(self, tokenizer, renderer, spec, eos_ids):
        self.tokenizer = tokenizer
        self.renderer = renderer
        self.spec = spec
        self.eos_ids = list(eos_ids) if isinstance(eos_ids, (tuple, list)) else [eos_ids]
        self.eos_ids = [i for i in self.eos_ids if isinstance(i, int)]
        if not self.eos_ids:
            raise ValueError('Missing EOS token')
        self.end_id = self.eos_ids[0]
        # For Gemma, use the conversation turn terminator rather than generic EOS.
        if spec['family'] == 'gemma3':
            tid = tokenizer.convert_tokens_to_ids('<end_of_turn>')
            if tid in self.eos_ids:
                self.end_id = tid
        if tokenizer.pad_token_id is None:
            tokenizer.pad_token = tokenizer.eos_token
        if tokenizer.pad_token_id is None:
            raise ValueError('Missing pad token')

    def prefix(self, inp, cat, prompt, *, include_catalog=True):
        kwargs = {'tokenize': False, 'add_generation_prompt': True}
        if self.spec['nonthinking']:
            kwargs['enable_thinking'] = False
        from jinja2 import TemplateError
        try:
            text = self.renderer.apply_chat_template(render_messages(messages(inp,cat,prompt,include_catalog=include_catalog),self.spec),**kwargs)
        except TemplateError as exc:
            raise ValueError(f'{self.spec["key"]}: tokenizer chat template incompatible with the model input protocol') from exc
        if not isinstance(text, str) or not text:
            raise ValueError('Invalid chat template')
        return self.tokenizer.encode(text, add_special_tokens=False)

    def training_row(self, row, cat, prompt, max_length, max_new_tokens, *, include_catalog=False):
        prefix = self.prefix(row['input'], cat, prompt, include_catalog=include_catalog)
        answer = self.tokenizer.encode(compact(canonical_output(row['output'],cat)),add_special_tokens=False)+[self.end_id]
        if not prefix or len(prefix)+max_new_tokens>max_length or len(answer)>max_new_tokens:
            raise ValueError(f"{row['id']}: prefix={len(prefix)} answer={len(answer)}; increase length, never truncate")
        return {'input_ids':prefix+answer,'attention_mask':[1]*(len(prefix)+len(answer)),
                'labels':[-100]*len(prefix)+answer}


def load_model(spec, revision, quantization='bf16', adapter=None, *, training=False):
    torch = gpu()
    from transformers import AutoTokenizer, AutoModelForCausalLM, AutoProcessor, Gemma3ForConditionalGeneration, BitsAndBytesConfig
    if quantization not in ('bf16','nf4'):
        raise ValueError('Unsupported precision')
    kw = dict(revision=revision, token=hub_token(spec), trust_remote_code=False, torch_dtype=torch.bfloat16,
              device_map={'':0}, attn_implementation='sdpa')
    if quantization == 'nf4':
        kw['quantization_config'] = BitsAndBytesConfig(load_in_4bit=True,bnb_4bit_quant_type='nf4',
                    bnb_4bit_use_double_quant=True,bnb_4bit_compute_dtype=torch.bfloat16)
    model = None
    try:
        if spec['family'] == 'gemma3':
            renderer = AutoProcessor.from_pretrained(spec['id'],revision=revision,token=hub_token(spec),trust_remote_code=False)
            tokenizer = renderer.tokenizer
            model = Gemma3ForConditionalGeneration.from_pretrained(spec['id'],**kw)
        else:
            tokenizer = AutoTokenizer.from_pretrained(spec['id'],revision=revision,token=hub_token(spec),trust_remote_code=False)
            renderer = tokenizer
            model = AutoModelForCausalLM.from_pretrained(spec['id'],**kw)
        eos = model.generation_config.eos_token_id
        fmt = ChatFormat(tokenizer,renderer,spec,eos if eos is not None else tokenizer.eos_token_id)
        if adapter is not None:
            from peft import PeftModel
            model = PeftModel.from_pretrained(model,str(adapter),is_trainable=False)
        if not training:
            model.eval()
        return model,fmt
    except Exception:
        del model
        release_gpu()
        raise


def _check_prefix(row, fmt, cat, prompt, cfg, *, include_catalog=True):
    tokens = fmt.prefix(row['input'],cat,prompt,include_catalog=include_catalog)
    if not tokens or len(tokens)+cfg['max_new_tokens']>cfg['max_length']:
        raise ValueError(f"{row['id']}: input {len(tokens)} exceeds max_length budget")
    return tokens


def generate_raw(model,fmt,tokens,cfg):
    import torch
    input_ids=torch.tensor([tokens],device='cuda:0',dtype=torch.long)
    attention_mask=torch.ones_like(input_ids)
    gcfg=copy.deepcopy(model.generation_config)
    gcfg.do_sample=False;gcfg.temperature=None;gcfg.top_p=None;gcfg.top_k=None
    gcfg.max_new_tokens=cfg['max_new_tokens'];gcfg.pad_token_id=fmt.tokenizer.pad_token_id
    gcfg.eos_token_id=fmt.eos_ids;gcfg.use_cache=True
    with torch.inference_mode():
        output=model.generate(input_ids=input_ids,attention_mask=attention_mask,generation_config=gcfg)
    generated=output[0,input_ids.shape[-1]:].tolist()
    return fmt.tokenizer.decode(generated,skip_special_tokens=True),len(generated)


def predict_learned(spec,revision,quantization,adapter,inp,cat,cfg):
    """One manual inference, no gold answer or catalog descriptions in model input."""
    if not adapter or not (Path(adapter)/'adapter_config.json').is_file():raise ValueError('Trained adapter required')
    torch=gpu();release_gpu();model=fmt=None
    try:
        model,fmt=load_model(spec,revision,quantization,adapter)
        tokens=_check_prefix({'id':'manual','input':inp},fmt,cat,LEARNED_PROMPT,cfg,include_catalog=False)
        torch.cuda.synchronize();start=time.perf_counter()
        raw,n=generate_raw(model,fmt,tokens,cfg);torch.cuda.synchronize()
        return {'raw':raw,**interpret(raw,cat),'input_tokens':len(tokens),'generated_tokens':n,
                'latency_ms':(time.perf_counter()-start)*1000,'include_catalog':False}
    finally:
        del model,fmt
        release_gpu()


def evaluate_local(spec, revision, quantization, adapter, rows, cat, prompt, cfg, out, tag, *, include_catalog=True):
    """Same rows/prompt/validator, greedy output. Model and adapter freed even on error."""
    torch=gpu()
    from tqdm.auto import tqdm
    env=environment()
    adapter_path=Path(adapter) if adapter else None
    adapter_hash=adapter_digest(adapter_path) if adapter_path else None
    signature={'model':spec,'revision':revision,'quantization':quantization,'adapter_hash':adapter_hash,
               'rows_hash':hash_value(rows),'catalog_hash':hash_value(cat),'prompt_hash':hash_value(prompt),
               'max_length':cfg['max_length'],'max_new_tokens':cfg['max_new_tokens'],'env':env,'decoding':'greedy','include_catalog':include_catalog}
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    result_file=out/f'{tag}_result.json'
    if result_file.exists():
        cached=read_json(result_file)
        if cached['signature']!=signature:
            raise ValueError(f'{tag}: evaluation signature changed; use a new run name')
        if [r['id'] for r in cached['records']] != [r['id'] for r in rows]:
            raise ValueError('Cached record mismatch')
        return cached
    if not rows:raise ValueError('Empty local evaluation')
    journal_path=out/f'{tag}_journal.json'
    state=load_journal(journal_path,signature,rows)
    records=state['records'];previous=state['meta'].copy()
    release_gpu(); torch.cuda.reset_peak_memory_stats()
    t=time.perf_counter();model=fmt=None
    try:
        model,fmt=load_model(spec,revision,quantization,adapter)
        torch.cuda.synchronize();load_seconds=time.perf_counter()-t
        encoded=[_check_prefix(r,fmt,cat,prompt,cfg,include_catalog=include_catalog) for r in rows]
        def generate(tokens):
            return generate_raw(model,fmt,tokens,cfg)
        # Warmup is excluded from individual latency; completed rows survive restart.
        if len(records)<len(rows):generate(encoded[len(records)]);torch.cuda.synchronize()
        def metadata():
            return {'load_seconds':previous.get('load_seconds',0)+load_seconds,
                    'stage_seconds':previous.get('stage_seconds',0)+time.perf_counter()-t,
                    'peak_allocated_gib':max(previous.get('peak_allocated_gib',0),torch.cuda.max_memory_allocated()/2**30),
                    'peak_reserved_gib':max(previous.get('peak_reserved_gib',0),torch.cuda.max_memory_reserved()/2**30),
                    'max_input_tokens':max(map(len,encoded)), 'mean_input_tokens':sum(map(len,encoded))/len(encoded),
                    'include_catalog':include_catalog,'latency_scope':'warm greedy generation + decode; resumed rows retain original latency'}
        offset=len(records)
        for row,tokens in tqdm(zip(rows[offset:],encoded[offset:]),total=len(rows)-offset,desc=tag):
            torch.cuda.synchronize();start=time.perf_counter()
            raw,n=generate(tokens);torch.cuda.synchronize()
            records.append({**record_fields(row),'raw':raw,**interpret(raw,cat),
                            'latency_ms':(time.perf_counter()-start)*1000,'input_tokens':len(tokens),'generated_tokens':n})
            state['meta']=metadata();write_json(journal_path,state)
        metrics=evaluate_records(records,cat)
        meta=metadata()
        result={'signature':signature,'metrics':metrics,'meta':meta,'records':records}
        write_json(result_file,result)
        journal_path.unlink(missing_ok=True)
        return result
    finally:
        del model,fmt
        release_gpu()


def train_adapter(spec,revision,method,train_rows,dev_rows,cat,prompt,cfg,out,*,final=False,resume=False):
    """Always start from the original pinned instruct model, not a previous pilot adapter."""
    if prompt!=LEARNED_PROMPT:raise ValueError("Training requires the learned no-catalog wire prompt")
    torch=gpu()
    from transformers import TrainingArguments,Trainer,TrainerCallback,set_seed
    from peft import LoraConfig,TaskType,get_peft_model,prepare_model_for_kbit_training
    from tqdm.auto import tqdm
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    signature={'model':spec,'revision':revision,'method':method,'train_hash':hash_value(train_rows),
               'dev_hash':hash_value(dev_rows),'catalog_hash':hash_value(cat),'prompt_hash':hash_value(prompt),
               'config':{k:cfg[k] for k in ('seed','max_length','max_new_tokens','batch_size','grad_accum','learning_rate','lora_dropout')},
               'epochs':cfg['final_epochs'] if final else cfg['pilot_epochs'], 'include_catalog':False,
               'checkpoint_steps':cfg.get('checkpoint_steps',50) if final else None,
               'max_steps':-1 if final else cfg['pilot_max_steps'],'environment':environment(),'final':final}
    sig_file=out/'training_config.json';done_file=out/'training_result.json';adapter=out/'adapter'
    if sig_file.exists() and read_json(sig_file)!=signature:
        raise ValueError('Training config changed; choose new run name')
    if done_file.exists():
        result=read_json(done_file)
        if result['signature']!=signature:raise ValueError('Completed adapter config mismatch')
        adapter_digest(adapter)
        return result
    if adapter.exists():
        marker=adapter/'tuning_completion.json'
        if marker.is_file():
            result=read_json(marker)
            if result['signature']!=signature:raise ValueError('Recovered adapter config mismatch')
            adapter_digest(adapter);write_json(done_file,result);return result
        raise RuntimeError('Incomplete adapter export found; move it to a backup location before resuming')
    staging=out/'adapter_exporting'
    if staging.exists():
        marker=staging/'tuning_completion.json'
        if marker.is_file():
            result=read_json(marker)
            if result['signature']!=signature:raise ValueError('Recovered staging config mismatch')
            adapter_digest(staging);staging.rename(adapter);write_json(done_file,result);return result
        raise RuntimeError('Incomplete adapter_exporting directory: move it to backup, then resume from a complete checkpoint')
    checkpoints=out/'checkpoints'
    checkpoint=resume_checkpoint(checkpoints,resume)
    write_json(sig_file,signature)
    set_seed(cfg['seed']);release_gpu();torch.cuda.reset_peak_memory_stats()
    start=time.perf_counter();model=fmt=trainer=None
    try:
        model,fmt=load_model(spec,revision,method['quantization'],training=True)
        train_tokens=[fmt.training_row(r,cat,prompt,cfg['max_length'],cfg['max_new_tokens']) for r in tqdm(train_rows,desc='Train tokens')]
        dev_tokens=[fmt.training_row(r,cat,prompt,cfg['max_length'],cfg['max_new_tokens']) for r in tqdm(dev_rows,desc='Dev tokens')]
        if method['quantization']=='nf4':
            model=prepare_model_for_kbit_training(model,use_gradient_checkpointing=True,gradient_checkpointing_kwargs={'use_reentrant':False})
        suffixes=['q_proj','k_proj','v_proj','o_proj','gate_proj','up_proj','down_proj']
        targets=suffixes if spec['family']!='gemma3' else r'.*language_model.*\.(q_proj|k_proj|v_proj|o_proj|gate_proj|up_proj|down_proj)'
        model=get_peft_model(model,LoraConfig(task_type=TaskType.CAUSAL_LM,r=method['rank'],lora_alpha=method['alpha'],
                          lora_dropout=cfg['lora_dropout'],target_modules=targets,bias='none'))
        model.print_trainable_parameters()
        model.config.use_cache=False
        if hasattr(model.config,'text_config'):
            model.config.text_config.use_cache=False
        model.enable_input_require_grads()
        pad=fmt.tokenizer.pad_token_id
        def collate(items):
            length=max(len(x['input_ids']) for x in items)
            return {k:torch.tensor([x[k]+[fill]*(length-len(x[k])) for x in items],dtype=torch.long)
                    for k,fill in [('input_ids',pad),('attention_mask',0),('labels',-100)]}
        args=TrainingArguments(output_dir=str(checkpoints),per_device_train_batch_size=cfg['batch_size'],
            per_device_eval_batch_size=1,gradient_accumulation_steps=cfg['grad_accum'],
            num_train_epochs=signature['epochs'],max_steps=signature['max_steps'],learning_rate=cfg['learning_rate'],
            warmup_ratio=.03,lr_scheduler_type='cosine',optim='adamw_torch',weight_decay=.01,bf16=True,
            gradient_checkpointing=True,gradient_checkpointing_kwargs={'use_reentrant':False},
            eval_strategy='steps' if final else 'epoch',save_strategy='steps' if final else 'epoch',
            eval_steps=cfg.get('checkpoint_steps',50) if final else None,save_steps=cfg.get('checkpoint_steps',50) if final else 500,
            logging_steps=5,logging_first_step=True,
            load_best_model_at_end=True,metric_for_best_model='eval_loss',greater_is_better=False,save_total_limit=2,
            prediction_loss_only=True,eval_accumulation_steps=1,remove_unused_columns=False,report_to=[],seed=cfg['seed'],
            data_seed=cfg['seed'],dataloader_num_workers=0)
        class SaveLast(TrainerCallback):
            def on_step_end(self,args,state,control,**kwargs):
                if state.global_step>=state.max_steps:
                    control.should_evaluate=True
                    control.should_save=True
                return control
        trainer=Trainer(model=model,args=args,train_dataset=train_tokens,eval_dataset=dev_tokens,data_collator=collate,callbacks=[SaveLast()])
        trainer.train(resume_from_checkpoint=checkpoint)
        trainer.save_model(str(staging));fmt.tokenizer.save_pretrained(str(staging))
        if spec['family']=='gemma3':fmt.renderer.save_pretrained(str(staging))
        result={'signature':signature,'train_seconds':time.perf_counter()-start,
                'peak_allocated_gib':torch.cuda.max_memory_allocated()/2**30,
                'peak_reserved_gib':torch.cuda.max_memory_reserved()/2**30,
                'train_n':len(train_rows),'dev_n':len(dev_rows),'max_train_tokens':max(len(r['input_ids']) for r in train_tokens), 'mean_train_tokens':sum(len(r['input_ids']) for r in train_tokens)/len(train_tokens),'best_checkpoint':trainer.state.best_model_checkpoint,
                'best_eval_loss':trainer.state.best_metric,'trainable_parameters':sum(p.numel() for p in model.parameters() if p.requires_grad)}
        write_json(out/'loss_history.json',trainer.state.log_history)
        adapter_digest(staging)
        write_json(staging/'tuning_completion.json',result)
        staging.rename(adapter)
        write_json(done_file,result)
        return result
    finally:
        del trainer,model,fmt
        release_gpu()


def gpu_preflight():
    """Real small CUDA/BF16 operations. NF4 failure is reported separately."""
    import sys
    if not (3,10)<=sys.version_info[:2]<=(3,12):
        raise RuntimeError('Supported Python versions: 3.10-3.12')
    torch=gpu()
    x=torch.ones((64,64),device='cuda:0',dtype=torch.bfloat16)
    y=x@x
    torch.cuda.synchronize()
    if not torch.isfinite(y).all().item() or y[0,0].item()!=64:
        raise RuntimeError('BF16 CUDA matmul failed')
    result={'environment':environment(),'bf16_cuda_matmul':True,'nf4_cuda_matmul':False}
    layer=None
    try:
        import bitsandbytes as bnb
        layer=bnb.nn.Linear4bit(64,64,bias=False,compute_dtype=torch.bfloat16,quant_type='nf4',compress_statistics=True).to('cuda:0')
        with torch.no_grad(): output=layer(x)
        torch.cuda.synchronize()
        result['nf4_cuda_matmul']=bool(torch.isfinite(output).all().item())
    except (RuntimeError,ImportError,OSError,ValueError) as exc:
        result['nf4_error_type']=type(exc).__name__
    finally:
        del layer,x,y
        release_gpu()
    return result


def tokenizer_preflight(spec,revision,cat,baseline_prompt,learned_prompt,cfg,dev,train):
    """Tokenizer only: no weights, no test/official inputs, no paid API call."""
    from transformers import AutoTokenizer,AutoProcessor
    from tqdm.auto import tqdm
    if spec['family']=='gemma3':
        renderer=AutoProcessor.from_pretrained(spec['id'],revision=revision,token=hub_token(spec),trust_remote_code=False)
        tokenizer=renderer.tokenizer
    else:
        tokenizer=AutoTokenizer.from_pretrained(spec['id'],revision=revision,token=hub_token(spec),trust_remote_code=False)
        renderer=tokenizer
    fmt=ChatFormat(tokenizer,renderer,spec,tokenizer.eos_token_id)
    stats={}
    for name,rows,prompt,include in [('dev_catalog',dev,baseline_prompt,True),('dev_learned',dev,learned_prompt,False),('train_learned',train,learned_prompt,False)]:
        lengths=[];answers=[]
        for row in tqdm(rows,desc=spec['key']+'/'+name):
            tokens=_check_prefix(row,fmt,cat,prompt,cfg,include_catalog=include)
            answer=tokenizer.encode(compact(canonical_output(row['output'],cat)),add_special_tokens=False)+[fmt.end_id]
            if len(answer)>cfg['max_new_tokens']:raise ValueError('Completion token budget exceeded: '+row['id'])
            lengths.append(len(tokens));answers.append(len(answer))
        stats[name]={'n':len(lengths),'mean_input_tokens':sum(lengths)/len(lengths),'max_input_tokens':max(lengths),'max_completion_tokens':max(answers),'include_catalog':include}
    return stats
