#!/usr/bin/env python3
"""Inspect/configure the shared RunPod environment. No training or paid generation."""
from __future__ import annotations
import argparse
from getpass import getpass
import os
from pathlib import Path
import sys
import shutil
from urllib.parse import quote
from urllib.request import Request,urlopen
from urllib.error import HTTPError,URLError
ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
from engine.primary_data import read_json
from engine.active_models import active_models, select_active_models
from engine.runtime_config import resolve_config,env_setting,save_config,config_issues
from engine.run_recovery import failure_hint
from engine.workflow import Workflow,validate_config,code_fingerprints


def init_hf_home(root):
    if not os.environ.get('HF_HOME'):
        try:
            from jupyter_client.kernelspec import KernelSpecManager
            kernel=KernelSpecManager().get_kernel_spec('mle-tuning')
            value=kernel.env.get('HF_HOME')
            if value and '$' not in value:os.environ['HF_HOME']=value
        except Exception:pass  # fresh machine or kernel not yet registered
    return os.environ.setdefault('HF_HOME',str(root.parent/'hf_cache'))


def new_name(root,name):
    i=1
    while (root/'runs'/f'{name}_stable{i:02d}').exists():i+=1
    return f'{name}_stable{i:02d}'


def configure(root,args):
    root=Path(root);env=root.parent/'.env'
    from dotenv import set_key
    if not env.exists():
        fd=os.open(env,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        with os.fdopen(fd,'w',encoding='utf-8') as f:f.write((root.parent/'.env.example').read_text(encoding='utf-8'))
    current=resolve_config(root)
    profile=args.profile or ('smoke' if current['smoke'] else 'full')
    if (profile=='smoke')!=current['smoke']:
        cfg=read_json(root/'configs'/f'{profile}.example.json')
        for key in ('openai_model','openai_reasoning_effort','openai_temperature','license_reviewed','gpu_hourly_usd'):
            cfg[key]=current[key]
    else:cfg=dict(current)
    if args.run_name:cfg['run_name']=args.run_name
    model=args.model or cfg['openai_model']
    if not model:
        model=input('Production OpenAI API model ID: ').strip()
        if not model:raise ValueError('OPENAI_MODEL required; no default model is guessed')
    cfg['openai_model']=model
    if not env_setting(root,'OPENAI_MODEL'):set_key(str(env),'OPENAI_MODEL',model)
    if getattr(args,'refresh_api_key',False) or not env_setting(root,'OPENAI_API_KEY'):
        key=getpass('OpenAI API key (hidden): ').strip()
        if key:set_key(str(env),'OPENAI_API_KEY',key)
        else:print('No new API key supplied; existing key (if any) retained.')
    os.chmod(env,0o600)
    models=read_json(root/'configs/models.json')
    for spec in active_models(root, models):
        if spec.get('license_review') and spec['key'] not in cfg['license_reviewed']:
            print('Review model terms and access:', 'https://huggingface.co/'+spec['id'])
            if input(f"Have you reviewed/accepted the terms for {spec['key']}? [y/N]: ").strip().lower()=='y':
                cfg['license_reviewed'].append(spec['key'])
            else:print('No acceptance recorded. This candidate stays blocked until review or explicit exclusion.')
    validate_config(cfg,models,read_json(root/'configs/training.json'))
    # Compare current frozen experiment before editing any tracked run settings.
    old=root/'runs'/cfg['run_name']/'experiment.json'
    if old.is_file():
        frozen=read_json(old)
        mismatch=(frozen.get('config')!=cfg or frozen.get('code_sha256')!=code_fingerprints())
        if mismatch:
            suggestion=new_name(root,cfg['run_name'])
            answer=input(f'Existing frozen run differs. Preserve it and use {suggestion}? [Y/n]: ').strip().lower()
            if answer not in ('','y','yes'):raise ValueError('Choose another --run-name. Existing run not overwritten.')
            cfg['run_name']=suggestion
    save_config(root,cfg)
    print('Saved configs/run.json:',cfg['run_name'],'| model:',cfg['openai_model'])


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--configure',action='store_true',help='prompt for missing model/key and explicit license review')
    p.add_argument('--refresh-api-key',action='store_true',help='securely replace an invalid API key; requires --configure')
    p.add_argument('--profile',choices=['smoke','full']);p.add_argument('--run-name');p.add_argument('--model')
    p.add_argument('--gpu',action='store_true',help='real BF16/NF4 tiny operations')
    p.add_argument('--hf-check',action='store_true',help='model config access check only (no weights)')
    p.add_argument('--api-check',action='store_true',help='GET model metadata, no generated completion')
    args=p.parse_args(argv)
    if not args.configure and any((args.profile,args.run_name,args.model,args.refresh_api_key)):p.error('use --configure to change settings')
    try:
        print('Python:',sys.executable,'| HF_HOME:',init_hf_home(ROOT))
        print('Workspace free GiB:',round(shutil.disk_usage(ROOT).free/2**30,1))
        if args.configure:configure(ROOT,args)
        w=select_active_models(Workflow(ROOT,freeze=False))
        print('Dataset audit:',w.audit,'| run:',w.cfg['run_name'],'| model:',w.cfg['openai_model'] or '(missing)')
        warnings=w.readiness()
        for issue in warnings:print('ACTION REQUIRED:',issue)
        if args.gpu:
            from engine.local_model import gpu_preflight
            result=gpu_preflight();print('GPU preflight:',result)
            if not result['nf4_cuda_matmul']:print('NF4 FAILED: QLoRA needs retry or explicit exclusion; BF16 may still work.');warnings.append('NF4 failed')
        if args.hf_check:
            from huggingface_hub import hf_hub_download
            from engine.local_model import hub_token
            for model in w.models:
                if model.get('license_review') and model['key'] not in w.cfg['license_reviewed']:
                    print(model['key'],': skipped - license not reviewed');continue
                try:
                    hf_hub_download(model['id'],'config.json',revision=model['revision'],token=hub_token(model))
                    print(model['key'],': HF config access PASS')
                except Exception as exc:
                    # HF/network/auth failures must never expose tokens or raw request headers.
                    print(model['key'],': HF access failed |',type(exc).__name__,failure_hint(exc))
                    print('  Model:',model['id'],'| revision:',model['revision'],'| auth:', 'required' if hub_token(model) else 'anonymous')
                    response=getattr(exc,'response',None)
                    if response is not None:print('  HTTP status:',getattr(response,'status_code','unknown'))
                    warnings.append('HF access failed: '+model['key'])
        if args.api_check:
            model=w.cfg['openai_model'];key=env_setting(ROOT,'OPENAI_API_KEY')
            if not model or not key:print('API model metadata check skipped: configure model/key first.');warnings.append('API configuration missing')
            else:
                req=Request('https://api.openai.com/v1/models/'+quote(model,safe=''),headers={'Authorization':'Bearer '+key})
                try:
                    with urlopen(req,timeout=20) as response:response.read()
                    print('OpenAI model metadata access PASS (not an inference test).')
                except (HTTPError,URLError,OSError) as exc:
                    print('API metadata check failed:',type(exc).__name__,getattr(exc,'code','transport'),failure_hint(exc));warnings.append('API metadata check failed')
        print('READY FOR NOTEBOOK CONFIGURATION' if not warnings else 'CONFIGURATION CHECK COMPLETE WITH ACTION ITEMS')
        return 0 if not warnings else 2
    except (OSError,ValueError,RuntimeError,ImportError,EOFError,KeyboardInterrupt) as exc:
        print('Configuration stopped:',type(exc).__name__,failure_hint(exc))
        return 1

if __name__=='__main__':raise SystemExit(main())
