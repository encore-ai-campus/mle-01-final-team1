"""Publish only the evaluated PEFT adapter to a fresh private model repository."""
import getpass
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

from .primary_data import adapter_digest

FILES = ('adapter_config.json', 'adapter_model.safetensors')
ENDPOINT = 'https://huggingface.co'


def preview(w):
    w.check_compatible()
    if w.cfg['smoke']:
        raise ValueError('Full run required')
    folder = w.out / 'final/adapter'
    if folder.is_symlink() or any((folder / f).is_symlink() for f in FILES):
        raise ValueError('Symlinked adapter')
    choice = w._final_ready()
    w.final_table('test')
    w.final_table('official')
    if adapter_digest(folder) != w._verified_adapter_hash:
        raise ValueError('Adapter changed after evaluation')
    config = json.loads((folder / FILES[0]).read_text(encoding='utf-8'))
    if config.get('peft_type') != 'LORA' or not re.fullmatch(
            r'[\w.-]+/[\w.-]+', config.get('base_model_name_or_path') or ''):
        raise ValueError('Expected a LoRA with a Hub base model ID')
    return dict(base=config['base_model_name_or_path'], revision=choice['model_revision'],
                files={f: (folder / f).stat().st_size for f in FILES})


def _client():
    from huggingface_hub import HfApi
    token = os.getenv('HF_TOKEN') or getpass.getpass('Hugging Face write token: ')
    if not token.strip():
        raise ValueError('HF_TOKEN required')
    return HfApi(endpoint=ENDPOINT, token=token.strip())


def upload(w, name):
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,95}', name) or '--' in name:
        raise ValueError('Enter a new repository name without a namespace')
    with w.execution(), tempfile.TemporaryDirectory() as tmp:
        preview(w)
        for filename in FILES:
            shutil.copyfile(w.out / 'final/adapter' / filename, Path(tmp) / filename)
        api = _client()
        repo = api.whoami()['name'] + '/' + name
        api.create_repo(repo_id=repo, repo_type='model', private=True, exist_ok=False)

        def verify():
            info = api.model_info(repo)
            if info.private is not True or info.id != repo:
                raise RuntimeError('Private repository verification failed')

        verify()
        commit = api.upload_folder(repo_id=repo, repo_type='model', folder_path=tmp,
                                   allow_patterns=list(FILES), commit_message='Upload evaluated LoRA')
        verify()
        return f'{ENDPOINT}/{repo}/commit/{commit.oid}'
