"""직접 Responses API 호출의 선택적 Langfuse generation. 원문/키/State 전송 금지."""
from __future__ import annotations
from contextlib import contextmanager
import os


@contextmanager
def generation(name, model):
    # Existing root callback initializes the masked client. Standalone agent calls do not
    # create another client or export raw input/output; instrumentation failure is nonfatal.
    span=None; cm=None
    if os.getenv('LANGFUSE_ENABLED','false').strip().lower() in ('1','true','yes','on'):
        try:
            from services.observability import get_langfuse_handler
            if get_langfuse_handler() is not None:
                from langfuse import get_client
                cm=get_client().start_as_current_observation(name=name,as_type='generation',model=model)
                span=cm.__enter__()
        except Exception:
            cm=None; span=None
    try:
        yield span
    except BaseException:
        if span is not None:
            try: span.update(level='ERROR',status_message='API_REQUEST_FAILED')
            except Exception: pass
        raise
    finally:
        if cm is not None:
            try: cm.__exit__(None,None,None)
            except Exception: pass


def record_usage(span, raw):
    if span is None or not isinstance(raw,dict): return
    try:
        usage=raw.get('usage') or {}; names={'input_tokens':'input','output_tokens':'output','total_tokens':'total'}
        metrics={label:usage[k] for k,label in names.items() if type(usage.get(k)) is int and usage[k]>=0}
        if metrics: span.update(usage_details=metrics)
    except Exception: pass
