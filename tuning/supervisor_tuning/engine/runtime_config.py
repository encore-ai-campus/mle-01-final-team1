"""Shared .env/config resolution; never load the backend environment or expose secrets."""
from __future__ import annotations
import os
from pathlib import Path
from .primary_data import read_json, write_json


def env_setting(root, name, environ=None):
    if name not in ('OPENAI_API_KEY', 'OPENAI_MODEL'):
        raise ValueError('Unsupported shared setting')
    path=Path(root).parent/'.env'
    value=None
    if path.is_file():
        from dotenv import dotenv_values
        value=dotenv_values(path,interpolate=False).get(name)
    return (value or '').strip() or ((os.environ if environ is None else environ).get(name) or '').strip()


def resolve_config(root, cfg=None):
    """Explicit run config wins; an empty model uses the shared .env/process env."""
    root=Path(root)
    raw=read_json(root/'configs/run.json') if cfg is None else cfg
    if not isinstance(raw,dict):raise ValueError('Run config must be a JSON object')
    cfg=dict(raw)
    model=cfg.get('openai_model','')
    if not isinstance(model,str):raise ValueError('openai_model must be a string')
    cfg['openai_model']=model.strip() or env_setting(root,'OPENAI_MODEL')
    return cfg


def config_issues(root,cfg,models,*,check_key=True):
    issues=[]
    if not cfg.get('openai_model','').strip():
        issues.append('OPENAI_MODEL is empty: set tuning/.env or 00_environment/configs/run.json.')
    if check_key and not env_setting(root,'OPENAI_API_KEY'):
        issues.append('OPENAI_API_KEY is empty: set tuning/.env before API calls.')
    missing=[m['key'] for m in models if m.get('license_review') and m['key'] not in cfg.get('license_reviewed',[])]
    if missing:
        issues.append('License review required before loading: '+', '.join(missing)+'. Review terms, then configure; do not auto-accept.')
    return issues


def save_config(root,cfg):
    """Do not replace the configuration of an already-frozen experiment."""
    from .workflow import validate_config
    root=Path(root)
    cfg=resolve_config(root,cfg)
    validate_config(cfg,read_json(root/'configs/models.json'),read_json(root/'configs/training.json'))
    frozen=root/'runs'/cfg['run_name']/'experiment.json'
    if frozen.is_file() and read_json(frozen)['config']!=cfg:
        raise ValueError('Run already frozen with different settings. Choose a NEW RUN_NAME; old results are preserved.')
    write_json(root/'configs/run.json',cfg)
    return cfg
