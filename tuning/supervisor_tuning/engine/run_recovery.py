"""Expected runtime failures and resumable result helpers, without GPU imports."""
from pathlib import Path
from functools import wraps
import re
from .primary_data import read_json,write_json


def failure_hint(exc):
    raw=re.sub(r'(?i)\b(?:sk|hf)[-_][a-z0-9_-]{8,}\b','[REDACTED]',str(exc))
    text=raw.lower()
    if 'another active stage' in text:return 'Another notebook/process is executing this run. Stop it or wait for its active cell to finish; never run the same run in parallel.'
    if 'shared jupyter kernel' in text:return 'Select MLE Tuning (shared .venv) and restart the notebook kernel.'
    if 'out of memory' in text or 'cuda error: out of memory' in text:return 'GPU OOM: close other kernels, release GPU, retry or explicitly exclude the failed candidate.'
    if 'gated' in text or '401' in text or '403' in text or 'license' in text:return 'Check model access/license and HF login (use the same HF_HOME); for API check key/permissions.'
    if '429' in text:return 'Check API rate limit/quota; completed API rows are preserved. Retry the same run after resolving the limit.'
    if 'revision_conflict' in text or 'mixed_api_model_revisions' in text:return 'API model revision changed. Preserve prior results and use a new run with a pinned model.'
    if '404' in text:return 'Check model ID, access, or missing resource.'
    if 'http 400' in text:return 'Check API model ID, reasoning/temperature options and JSON schema support.'
    if 'no space' in text or 'disk quota' in text:return 'Insufficient disk: check df -h /workspace. Preserve existing checkpoints and caches.'
    if 'checkpoint' in text or 'adapter_exporting' in text or 'incomplete adapter' in text:return 'Inspect checkpoint/export directory, move incomplete output to backup and use RESUME=True. Do not delete complete checkpoints.'
    if 'token budget' in text or 'max_length' in text or 'increase length' in text:return 'Token limit exceeded; review token preflight and start a new run with a suitable token budget.'
    if isinstance(exc,FileNotFoundError):return 'Required previous-stage file is missing. Complete and confirm the preceding notebook first.'
    if isinstance(exc,ImportError):return 'Check shared Jupyter kernel and tuning/.venv dependencies.'
    # Only internal validation strings are safe to display verbatim, not arbitrary provider exceptions.
    if isinstance(exc,ValueError) and any(k in text for k in ('openai_model','openai_api_key','new run_name','smoke','frozen','template','selection','config','resume','required')):
        return raw[:300]
    return 'Review the stage input/config and the original terminal error; previous completed files are retained.'


def load_journal(path,signature,rows):
    path=Path(path)
    state=read_json(path) if path.exists() else {'signature':signature,'records':[],'meta':{}}
    if state['signature']!=signature:raise ValueError('Evaluation journal signature changed; choose a NEW RUN_NAME')
    records=state['records'];expected=[r['id'] for r in rows]
    if len(records)>len(rows) or [r['id'] for r in records]!=expected[:len(records)]:raise ValueError('Evaluation journal row order mismatch')
    return state


def complete_checkpoint(path):
    path=Path(path)
    return (path/'trainer_state.json').is_file() and (path/'optimizer.pt').is_file() and (path/'scheduler.pt').is_file() and (path/'rng_state.pth').is_file() and (path/'adapter_config.json').is_file() and any((path/name).is_file() for name in ('adapter_model.safetensors','adapter_model.bin'))


def resume_checkpoint(checkpoints, resume):
    paths=sorted((p for p in Path(checkpoints).glob('checkpoint-*') if p.is_dir() and p.name.split('-')[-1].isdigit()),key=lambda p:int(p.name.split('-')[-1]))
    if not paths:return None
    if not resume:raise RuntimeError('Existing checkpoints: set RESUME=True or use a new run name')
    if not complete_checkpoint(paths[-1]):
        raise RuntimeError('Latest checkpoint is incomplete: '+str(paths[-1])+'. Move that incomplete directory to a backup location before retrying. Do not remove a complete checkpoint.')
    return str(paths[-1])


def exclusive_action(fn):
    """One writer per run. Nested calls on the same Workflow instance are reentrant."""
    @wraps(fn)
    def wrapped(self,*args,**kwargs):
        with self.execution():return fn(self,*args,**kwargs)
    return wrapped
