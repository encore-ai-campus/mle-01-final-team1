"""Single-GPU, revision-pinned text-only benchmark and completion-only SFT.
Heavy dependencies are imported inside GPU stages. Never silently truncate or repair outputs.
"""
from __future__ import annotations
import copy
import gc
import time
from pathlib import Path
from primary_data import (messages, compact, canonical_output, interpret,
                          evaluate_records, write_json, read_json, hash_value)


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

    def prefix(self, inp, cat, prompt):
        kwargs = {'tokenize': False, 'add_generation_prompt': True}
        if self.spec['nonthinking']:
            kwargs['enable_thinking'] = False
        text = self.renderer.apply_chat_template(render_messages(messages(inp,cat,prompt),self.spec),**kwargs)
        if not isinstance(text, str) or not text:
            raise ValueError('Invalid chat template')
        return self.tokenizer.encode(text, add_special_tokens=False)

    def training_row(self, row, cat, prompt, max_length, max_new_tokens):
        prefix = self.prefix(row['input'], cat, prompt)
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
    kw = dict(revision=revision, trust_remote_code=False, torch_dtype=torch.bfloat16,
              device_map={'':0}, attn_implementation='sdpa')
    if quantization == 'nf4':
        kw['quantization_config'] = BitsAndBytesConfig(load_in_4bit=True,bnb_4bit_quant_type='nf4',
                    bnb_4bit_use_double_quant=True,bnb_4bit_compute_dtype=torch.bfloat16)
    model = None
    try:
        if spec['family'] == 'gemma3':
            renderer = AutoProcessor.from_pretrained(spec['id'],revision=revision,trust_remote_code=False)
            tokenizer = renderer.tokenizer
            model = Gemma3ForConditionalGeneration.from_pretrained(spec['id'],**kw)
        else:
            tokenizer = AutoTokenizer.from_pretrained(spec['id'],revision=revision,trust_remote_code=False)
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


def _check_prefix(row, fmt, cat, prompt, cfg):
    tokens = fmt.prefix(row['input'],cat,prompt)
    if not tokens or len(tokens)+cfg['max_new_tokens']>cfg['max_length']:
        raise ValueError(f"{row['id']}: input {len(tokens)} exceeds max_length budget")
    return tokens


def evaluate_local(spec, revision, quantization, adapter, rows, cat, prompt, cfg, out, tag):
    """Same rows/prompt/validator, greedy output. Model and adapter freed even on error."""
    torch=gpu()
    from tqdm.auto import tqdm
    env=environment()
    adapter_path=Path(adapter) if adapter else None
    if adapter_path:
        from primary_data import hash_file
        weights=sorted(f for f in adapter_path.rglob('*') if f.is_file())
        if not weights:
            raise RuntimeError('Adapter missing')
        adapter_hash=hash_value({str(f.relative_to(adapter_path)):hash_file(f) for f in weights})
    else:
        adapter_hash=None
    signature={'model':spec,'revision':revision,'quantization':quantization,'adapter_hash':adapter_hash,
               'rows_hash':hash_value(rows),'catalog_hash':hash_value(cat),'prompt_hash':hash_value(prompt),
               'max_length':cfg['max_length'],'max_new_tokens':cfg['max_new_tokens'],'env':env,'decoding':'greedy'}
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    result_file=out/f'{tag}_result.json'
    if result_file.exists():
        cached=read_json(result_file)
        if cached['signature']!=signature:
            raise ValueError(f'{tag}: evaluation signature changed; use a new run name')
        if [r['id'] for r in cached['records']] != [r['id'] for r in rows]:
            raise ValueError('Cached record mismatch')
        return cached
    release_gpu(); torch.cuda.reset_peak_memory_stats()
    t=time.perf_counter();model=fmt=None
    try:
        model,fmt=load_model(spec,revision,quantization,adapter)
        torch.cuda.synchronize();load_seconds=time.perf_counter()-t
        encoded=[_check_prefix(r,fmt,cat,prompt,cfg) for r in rows]
        def generate(tokens):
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
        # Warmup excluded from per-query latency but included in measured total GPU stage time.
        generate(encoded[0]);torch.cuda.synchronize()
        records=[]
        for row,tokens in tqdm(zip(rows,encoded),total=len(rows),desc=tag):
            torch.cuda.synchronize();start=time.perf_counter()
            raw,n=generate(tokens);torch.cuda.synchronize()
            records.append({'id':row['id'],'kind':row['kind'],'question':row['input']['question'],
                            'expected':row['output'],'raw':raw,**interpret(raw,cat),
                            'latency_ms':(time.perf_counter()-start)*1000,'input_tokens':len(tokens),'generated_tokens':n})
        metrics=evaluate_records(records,cat)
        meta={'load_seconds':load_seconds,'stage_seconds':time.perf_counter()-t,
              'peak_allocated_gib':torch.cuda.max_memory_allocated()/2**30,
              'peak_reserved_gib':torch.cuda.max_memory_reserved()/2**30,
              'max_input_tokens':max(map(len,encoded)), 'latency_scope':'warm greedy, generation + decode; tokenization excluded'}
        result={'signature':signature,'metrics':metrics,'meta':meta,'records':records}
        write_json(result_file,result)
        return result
    finally:
        del model,fmt
        release_gpu()


def train_adapter(spec,revision,method,train_rows,dev_rows,cat,prompt,cfg,out,*,final=False,resume=False):
    """Always start from the original pinned instruct model, not a previous pilot adapter."""
    torch=gpu()
    from transformers import TrainingArguments,Trainer,set_seed
    from peft import LoraConfig,TaskType,get_peft_model,prepare_model_for_kbit_training
    from tqdm.auto import tqdm
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    signature={'model':spec,'revision':revision,'method':method,'train_hash':hash_value(train_rows),
               'dev_hash':hash_value(dev_rows),'catalog_hash':hash_value(cat),'prompt_hash':hash_value(prompt),
               'config':{k:cfg[k] for k in ('seed','max_length','max_new_tokens','batch_size','grad_accum','learning_rate','lora_dropout')},
               'epochs':cfg['final_epochs'] if final else cfg['pilot_epochs'],
               'max_steps':-1 if final else cfg['pilot_max_steps'],'environment':environment(),'final':final}
    sig_file=out/'training_config.json';done_file=out/'training_result.json';adapter=out/'adapter'
    if sig_file.exists() and read_json(sig_file)!=signature:
        raise ValueError('Training config changed; choose new run name')
    if done_file.exists():
        result=read_json(done_file)
        if not (adapter/'adapter_config.json').is_file() or result['signature']!=signature:
            raise ValueError('Completed adapter missing or config mismatch')
        return result
    if adapter.exists():
        raise RuntimeError('Incomplete export found; inspect/remove it before resuming')
    checkpoints=out/'checkpoints'
    if checkpoints.exists() and any(checkpoints.glob('checkpoint-*')) and not resume:
        raise RuntimeError('Existing checkpoints; explicitly set RESUME=True or use a new run')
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
            eval_strategy='epoch',save_strategy='epoch',logging_steps=5,logging_first_step=True,
            load_best_model_at_end=True,metric_for_best_model='eval_loss',greater_is_better=False,save_total_limit=2,
            prediction_loss_only=True,eval_accumulation_steps=1,remove_unused_columns=False,report_to=[],seed=cfg['seed'],
            data_seed=cfg['seed'],dataloader_num_workers=0)
        trainer=Trainer(model=model,args=args,train_dataset=train_tokens,eval_dataset=dev_tokens,data_collator=collate)
        trainer.train(resume_from_checkpoint=True if resume and any(checkpoints.glob('checkpoint-*')) else None)
        trainer.save_model(str(adapter));fmt.tokenizer.save_pretrained(str(adapter))
        if spec['family']=='gemma3':fmt.renderer.save_pretrained(str(adapter))
        result={'signature':signature,'train_seconds':time.perf_counter()-start,
                'peak_allocated_gib':torch.cuda.max_memory_allocated()/2**30,
                'peak_reserved_gib':torch.cuda.max_memory_reserved()/2**30,
                'train_n':len(train_rows),'dev_n':len(dev_rows),'best_checkpoint':trainer.state.best_model_checkpoint,
                'best_eval_loss':trainer.state.best_metric,'trainable_parameters':sum(p.numel() for p in model.parameters() if p.requires_grad)}
        write_json(out/'loss_history.json',trainer.state.log_history);write_json(done_file,result)
        return result
    finally:
        del trainer,model,fmt
        release_gpu()
