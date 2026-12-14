"""Local, bounded, best-effort evaluation trace (not model chain-of-thought).

Only explicit adapter boundaries / native structured events are recorded. A trace
failure never changes a score, retries a call, or replaces an agent response.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone, timedelta
import json
import math
from pathlib import Path
import re
from threading import RLock
import time
from uuid import UUID, uuid4
from decimal import Decimal
from datetime import date

SCHEMA = 'agent_test.trace.v1'
LEVELS = ('detail', 'summary', 'off')
MAX_EVENT_CHARS = 24000
MAX_TEXT_CHARS = 3000
MAX_ITEMS = 50
MAX_DEPTH = 9
_ACTIVE = ContextVar('agent_test_trace', default=None)
_SECRET_KEYS = {'authorization', 'proxy_authorization', 'api_key', 'apikey',
                'password', 'passwd', 'secret', 'client_secret', 'access_token',
                'refresh_token', 'id_token', 'auth_token', 'token', 'cookie',
                'set_cookie', 'credentials', 'headers', 'database_url', 'dsn',
                'neo4j_uri', 'connection_string', 'system_prompt', 'prompt',
                'chain_of_thought', 'private_reasoning', 'raw_response', 'embedding',
                'semantic_embedding', 'vector', 'query_vector'}
_SECRET_TEXT = re.compile(r'(?i)(?:\bBearer\s+[^\s,;"\']+|\bsk-[A-Za-z0-9_\-]{8,}|\beyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+|(?<=://)[^\s/@:]+:[^\s/@]+(?=@)|\b(?:[A-Z0-9_]*API[_-]?KEY|[A-Z0-9_]*PASSWORD|ACCESS_TOKEN|REFRESH_TOKEN|SECRET)\s*[:=]\s*[^\s,;]+)')


def _text(value):
    value = _SECRET_TEXT.sub('[REDACTED]', str(value))
    # No terminal control sequences; keep newlines for structured text.
    value = ''.join(c for c in value if c in '\n\t' or ord(c) >= 32 and ord(c) != 127)
    return value


def _sensitive(key):
    key = key.lower().replace('-', '_')
    return key in _SECRET_KEYS or key.endswith(('_api_key', '_password', '_secret', '_access_token', '_refresh_token', '_embedding', '_vector'))


def payload(value):
    """Bound before serialization; explicit omission markers, no repr of arbitrary objects."""
    flags = {'redacted': False, 'truncated': False}
    budget = [MAX_EVENT_CHARS]

    def clean(v, depth=0):
        if budget[0] <= 0 or depth > MAX_DEPTH:
            flags['truncated'] = True
            return {'_trace_omitted': 'budget_or_depth'}
        budget[0] -= 16
        if v is None or type(v) in (bool, int):
            return v
        if type(v) is float:
            return v if math.isfinite(v) else None
        if isinstance(v, (date, datetime, UUID, Decimal, Path)):
            v = str(v)
        if isinstance(v, str):
            s = _text(v)
            if s != v:
                flags['redacted'] = True
            n = max(0, min(MAX_TEXT_CHARS, budget[0]))
            budget[0] -= min(len(s), n)
            if len(s) > n:
                flags['truncated'] = True
                return s[:n] + ' [TRUNCATED]'
            return s
        if isinstance(v, dict):
            result = {}
            for i, (k, item) in enumerate(v.items()):
                if i >= MAX_ITEMS or budget[0] <= 0:
                    flags['truncated'] = True
                    result['_trace_omitted_fields'] = len(v) - i
                    break
                key = _text(k)[:200]
                budget[0] -= len(key)
                if _sensitive(str(k)):
                    flags['redacted'] = True
                    result[key] = '[REDACTED]'
                else:
                    result[key] = clean(item, depth + 1)
            return result
        if isinstance(v, (list, tuple)):
            result = []
            for i, item in enumerate(v):
                if i >= MAX_ITEMS or budget[0] <= 0:
                    flags['truncated'] = True
                    result.append({'_trace_omitted_items': len(v) - i})
                    break
                result.append(clean(item, depth + 1))
            return result
        # Never call arbitrary repr/model_dump for logging.
        flags['truncated'] = True
        return {'_trace_unsupported_type': type(v).__name__}

    cleaned = clean(value)
    # Secondary size bound accounts for escaped JSON characters and punctuation.
    encoded = json.dumps(cleaned, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    if len(encoded) > MAX_EVENT_CHARS:
        cleaned = {'_trace_omitted': 'serialized_event_limit', 'preview': encoded[:MAX_EVENT_CHARS // 2]}
        flags['truncated'] = True
    return cleaned, flags


def _inline(value):
    # Prevent injected Markdown headers/links/HTML in labels.
    return _text(value).replace('\n', ' ').replace('\t', ' ').replace('`', "'").replace('<', '&lt;').replace('>', '&gt;').replace('|', '\\|')[:300]


def _preview(value):
    s = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)
    if len(s) > 2400:
        s = s[:2400] + '\n... (미리보기 생략: trace.jsonl 확인)'
    # JSON may contain text with backticks; choose a fence longer than every run.
    fence = '`' * max(3, 1 + max((len(x) for x in re.findall(r'`+', s)), default=0))
    return f'{fence}json\n{s}\n{fence}\n'


class TraceWriter:
    def __init__(self, out, *, agent, run_id, mode, level='detail'):
        self.out, self.agent, self.run_id, self.mode, self.level = Path(out), agent, run_id, mode, level
        self.lock = RLock()
        self.start = time.perf_counter()
        self.seq = 0
        self.error = None
        self.closed = False
        if level == 'off':
            return
        try:
            (self.out / 'trace.jsonl').touch(exist_ok=False)
            (self.out / 'trace.md').write_text(
                f'# {_inline(agent)} 실행 추적\n\n- 실행 ID: `{_inline(run_id)}`\n- 모드: `{_inline(mode)}` / `{_inline(level)}`\n'
                '- 실제 호출 경계와 공개 구조화 결과만 기록. `returned_record`는 반환 후 수집한 이력이며 원래 실행 시각이 아님.\n'
                '- 상세 데이터는 제한·마스킹될 수 있음. 전체 평가 결과는 `results.json` 참조(민감정보 공유 전 검수).\n'
                '- `return`은 호출 반환을 뜻하며 성공 판정은 아님. 채점 결과는 `evaluation`을 확인.\n', encoding='utf-8')
        except Exception as exc:
            self._disable(exc)

    def _disable(self, exc):
        if self.error is None:
            self.error = type(exc).__name__
            try:
                print(f'  [trace warning] {self.agent}: {self.error}; trace disabled, evaluation continues', flush=True)
            except Exception:
                pass

    def info(self):
        with self.lock:
            return {'schema_version': SCHEMA, 'level': self.level,
                    'status': 'disabled' if self.level == 'off' else 'error' if self.error else 'complete' if self.closed else 'recording',
                    'event_count': self.seq, 'error_type': self.error,
                    'jsonl': 'trace.jsonl' if self.level != 'off' else None,
                    'markdown': 'trace.md' if self.level != 'off' else None}

    @contextmanager
    def bind(self, case_id=None):
        trace = CaseTrace(self, case_id)
        token = _ACTIVE.set(trace)
        try:
            yield trace
        finally:
            _ACTIVE.reset(token)

    def emit(self, case_id, event, phase, *, data=None, message='', source='observed', span_id=None, duration_ms=None, console=False):
        if self.level == 'off' or self.error or self.closed:
            return
        with self.lock:
            if self.error or self.closed:
                return
            try:
                cleaned, flags = payload(data) if self.level == 'detail' and data is not None else (None, {'redacted': False, 'truncated': False})
                row = {'schema_version': SCHEMA, 'seq': self.seq + 1,
                       'timestamp': datetime.now(timezone(timedelta(hours=9))).isoformat(timespec='milliseconds'),
                       'elapsed_ms': round((time.perf_counter() - self.start) * 1000, 2),
                       'run_id': self.run_id, 'agent': self.agent, 'mode': self.mode,
                       'case_id': _text(case_id) if case_id is not None else None,
                       'event': _text(event), 'phase': phase, 'source': source,
                       'span_id': span_id, 'duration_ms': duration_ms,
                       'message': _text(message)[:500], 'data': cleaned,
                       'payload_status': 'omitted_by_level' if self.level == 'summary' and data is not None else 'bounded' if flags['truncated'] else 'captured' if data is not None else 'none',
                       **flags}
                with (self.out / 'trace.jsonl').open('a', encoding='utf-8') as f:
                    f.write(json.dumps(row, ensure_ascii=False, allow_nan=False, separators=(',', ':')) + '\n')
                self.seq += 1
                label = f'{_inline(event)} / {_inline(phase)}'
                elapsed = f' · {duration_ms:.1f} ms' if duration_ms is not None else ''
                msg = f' — {_inline(row["message"])}' if row['message'] else ''
                with (self.out / 'trace.md').open('a', encoding='utf-8') as f:
                    if event == 'case.start':
                        f.write(f'\n## {_inline(case_id)}\n\n')
                    f.write(f'\n**{row["seq"]:04d} | +{row["elapsed_ms"]:.0f} ms | {_inline(case_id or "suite")} | {label}**{elapsed}{msg}\n\n')
                    if source != 'observed':
                        f.write(f'출처: `{_inline(source)}`\n\n')
                    if flags['truncated'] or flags['redacted']:
                        f.write('일부 데이터 생략 또는 마스킹됨.\n\n')
                    if cleaned is not None:
                        f.write(_preview(cleaned) + '\n')
                if console:
                    try:
                        print(f'    [{_inline(case_id or "suite")}] {label}{elapsed}{msg}', flush=True)
                    except Exception:
                        pass
            except Exception as exc:
                self._disable(exc)

    def finish(self):
        with self.lock:
            self.closed = True


class CaseTrace:
    def __init__(self, writer=None, case_id=None):
        self.writer, self.case_id = writer, case_id

    def emit(self, event, phase, **kwargs):
        if self.writer is not None:
            self.writer.emit(self.case_id, event, phase, **kwargs)

    def call(self, event, function, *args, input_data=None, message='', console=False, result_view=None, source='observed', **kwargs):
        # The function is invoked exactly once, with unchanged arguments.
        if self.writer is None or self.writer.level == 'off' or self.writer.error:
            return function(*args, **kwargs)
        span = uuid4().hex[:12]
        self.emit(event, 'input', data=input_data, message=message, span_id=span, console=console, source=source)
        started = time.perf_counter()
        try:
            result = function(*args, **kwargs)
        except BaseException as exc:
            self.emit(event, 'error', data={'error_type': type(exc).__name__}, message=type(exc).__name__, span_id=span,
                      duration_ms=round((time.perf_counter() - started) * 1000, 2), console=console, source=source)
            raise
        duration=round((time.perf_counter() - started) * 1000, 2)
        try:
            view=result_view(result) if result_view else result
        except Exception as exc:
            view={'_trace_projection_error':type(exc).__name__}
        detail=''
        if isinstance(view,dict):
            detail=' / '.join(f'{k}={view[k]}' for k in ('status','retrieval_status','outcome','mode','next_node') if isinstance(view.get(k),str))
            counts=[f'{k}={len(view[k])}' for k in ('hits','selected','retrieved','candidates','specs','search_specs','changes','retrieved_ids') if isinstance(view.get(k),list)]
            detail=' / '.join([x for x in (detail,', '.join(counts)) if x])
        self.emit(event, 'return', data=view, message=detail, span_id=span, duration_ms=duration, console=console, source=source)
        return result


def current_trace():
    return _ACTIVE.get() or CaseTrace()


def write_index(report_dir, run_id, summaries):
    """Optional human entry point; never block scoring on a Markdown error."""
    try:
        if not any((s.get('trace') or {}).get('status') not in (None,'disabled') for s in summaries.values()):
            return
        lines = [f'# 평가 로그 인덱스 — {_inline(run_id)}', '', '| 에이전트 | 실행 상태 | 평가 결과 | 로그 상태 | 로그 |', '|---|---|---|---|---|']
        for agent, summary in summaries.items():
            info = summary.get('trace') or {}
            counts = ', '.join(f'{k} {v}' for k, v in summary.get('status_counts', {}).items()) or '-'
            base = f'../../{agent}/results/{run_id}'
            link = f'[사람용]({base}/trace.md) · [AI용]({base}/trace.jsonl)' if info.get('status') not in (None, 'disabled') else '-'
            lines.append(f'| {_inline(agent)} | {_inline(summary.get("run_status", "unknown"))} | {_inline(counts)} | {_inline(info.get("status", "not_recorded"))} | {link} |')
        (Path(report_dir) / 'trace_index.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    except Exception:
        # Existing summary.json remains authoritative.
        pass
