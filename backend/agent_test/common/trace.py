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
        self.span_seconds = {}

    def emit(self, event, phase, **kwargs):
        if self.writer is not None:
            self.writer.emit(self.case_id, event, phase, **kwargs)

    def call(self, event, function, *args, input_data=None, message='', console=False, result_view=None, source='observed', **kwargs):
        def timed(*call_args, **call_kwargs):
            started = time.perf_counter()
            try:
                return function(*call_args, **call_kwargs)
            finally:
                self.span_seconds[event] = self.span_seconds.get(event, 0.0) + time.perf_counter() - started
        return self._call(event, timed, *args, input_data=input_data, message=message, console=console, result_view=result_view, source=source, **kwargs)

    def _call(self, event, function, *args, input_data=None, message='', console=False, result_view=None, source='observed', **kwargs):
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
    """Write one readable overview; scoring and JSON are still authoritative."""
    try:
        from .schema import AGENTS, read
        import math
        from uuid import uuid4
        report_dir = Path(report_dir)
        # Avoid loading model outputs into the Markdown. Only measured scalar
        # summaries, case IDs and the names/statuses of checks are displayed.
        # Unknown or unmeasured data stays unknown, never converted to zero.
        def number(v, *, digits=2, suffix=''):
            return f'{v:,.{digits}f}{suffix}' if type(v) in (int, float) and math.isfinite(v) else '-'

        def percent(v):
            return number(v * 100, digits=1, suffix='%') if type(v) in (int,float) else '-'

        def count(v):
            return f'{v:,}' if type(v) is int else '-'

        def usage(v, total):
            if not isinstance(v,dict) or type(v.get('sum')) is not int:
                return '미측정'
            n=v.get('n')
            return f'{count(v["sum"])} (측정 {count(n)}/{count(total)}건)'

        def cell(v):
            # Escape link/formatting delimiters in dynamic Markdown table cells.
            return _inline(v).replace('[','&#91;').replace(']','&#93;').replace('*','&#42;').replace('_','&#95;')

        meta = read(report_dir/'summary.json') if (report_dir/'summary.json').is_file() else {}
        if not isinstance(meta,dict): meta={}
        lines = [f'# 평가 실행 요약 — {_inline(run_id)}', '',
                 f'- 모드: {cell(meta.get("mode", "unknown"))}',
                 f'- 요청 대상: {cell(", ".join(meta.get("requested_agents", list(summaries))))}',
                 f'- 중단 여부: {"중단" if meta.get("interrupted") else "아니오 / 진행 중일 수 있음"}',
                 '[종합 JSON](summary.json)', '',
                 '| 에이전트 | 실행 상태 | 기록/계획 | 통과 | 실패 | 검수 대기/판단 보류 | 실행 오류 | 미실행/미지원 | 공식 평균점수 |',
                 '|---|---|---:|---:|---:|---:|---:|---:|---:|']
        sections=[]
        for agent, summary in summaries.items():
            if agent not in AGENTS:
                continue
            statuses=summary.get('status_counts') or {}
            total=summary.get('planned_cases'); recorded=summary.get('recorded_cases')
            lines.append(f'| {cell(agent)} | {cell(summary.get("run_status","unknown"))} | {count(recorded)}/{count(total)} | {statuses.get("passed",0)} | {statuses.get("failed",0)} | {statuses.get("review_required",0)+statuses.get("inconclusive",0)} | {statuses.get("execution_error",0)} | {statuses.get("not_run",0)+statuses.get("not_supported",0)} | {number(summary.get("mean_score_measured_only"),digits=1)} |')
            files=(('metrics.json','평가 지표'),('summary.csv','케이스 요약 CSV'),
                   ('results.json','전체 상세 결과'),('metadata.json','실행 설정'),
                   ('flow.md','단계별 흐름'),('trace.md','상세 로그 MD'),('trace.jsonl','상세 로그 JSONL'),
                   ('results.csv','Reflection 상세 CSV'),('summary.md','Reflection 전용 요약'))
            links=[f'[{label}]({agent}/{name})' for name,label in files if (report_dir/agent/name).is_file()]
            if (report_dir/agent/'native').is_dir():links.append(f'[E2E 원본 기록]({agent}/native/)')
            info=summary.get('trace') or {}; latency=summary.get('latency_seconds') or {}
            sections.extend(['',f'## {cell(agent)}','', ' · '.join(links) or '기록된 결과 파일 없음', '',
                             f'- 공식 채점: {count(summary.get("graded_cases"))}/{count(summary.get("planned_approved_or_frozen"))}건 · 계획 기준 통과율 {percent(summary.get("pass_rate_planned"))} · 채점 커버리지 {percent(summary.get("grading_coverage"))}',
                             f'- 실행 커버리지: {percent(summary.get("execution_coverage"))} · 중요 오류: {count(summary.get("critical_errors"))}건',
                             f'- 평균 / P95 시간: {number(latency.get("mean"),suffix="초")} / {number(latency.get("p95"),suffix="초")} (측정 {count(latency.get("n"))}건)',
                             f'- 모델 호출: {usage(summary.get("llm_calls"),recorded)} · 총 토큰: {usage(summary.get("total_tokens"),recorded)}',
                             f'- Judge 호출: {usage(summary.get("judge_calls"),recorded)} · Judge 토큰: {usage(summary.get("judge_total_tokens"),recorded)}',
                             f'- 추적 상태: {cell(info.get("status","not_recorded"))} · 이벤트 {count(info.get("event_count"))}건'])
            if agent=='reflection_agent':
                sections.extend(['', '### Reflection 독립 진단 지표 (공식 가중치 점수 아님)', '',
                    f'- 사례 통과율: {percent(summary.get("pass_rate"))}',
                    '| 지표 | 관측값 |', '|---|---:|'])
                for name,value in (summary.get('semantic') or {}).items():
                    sections.append(f'| {cell(name)} | {percent(value) if name.endswith(("_rate","precision","recall","f1")) else count(value)} |')
                sections.append('- 별도 LLM Judge 없음. Fixture는 고정 응답 계약 검사이며 실제 모델 품질이 아닙니다.')
            capabilities = summary.get('capabilities') or []
            if capabilities:
                from ..e2e.stability import RESULT_LABELS
                sections.extend(['', '### 핵심 기능별 결과', '',
                                 '| 핵심 기능 | 사례 ID | 진단 결과 | 목표 충족 점수 | 이해 | 실행 | 답변 | 처음 막힌 단계 | 반복 통과 | 외부 장애 |',
                                 '|---|---|---|---:|---:|---:|---:|---|---:|---:|'])
                for row in capabilities:
                    groups = row['group_scores']
                    sections.append('| ' + ' | '.join([cell(row['capability']), cell(row['case_id']), cell(RESULT_LABELS.get(row['result'], row['result'])) + ('' if row['gold_status'] in ('approved', 'frozen') else ' (정답 검수 전)'), number(row['score'], digits=1),
                        *(number(groups.get(k), digits=1) for k in ('understanding', 'execution', 'answer')), cell(row['first_problem'] or '-'),
                        f"{row['passed']}/{row['measured']}", count(row['external_errors'])]) + ' |')
                sections.append('- 점수는 문항이 요구한 목표의 충족률입니다. 내부 계약 위반은 점수 대신 실패로 처리합니다. 상세 원인은 flow.md에 있습니다.')
            coverage = summary.get('supervisor_observation_coverage')
            if coverage is not None:
                sections.extend(['', '### Supervisor 독립 관측 범위 (실행 오류 포함)', '',
                                 '| 관측 지표 | 건수 |', '|---|---:|'])
                for key, value in coverage.items():
                    sections.append(f'| {cell(key)} | {count(value)} |')
                for key, value in (summary.get('evaluation_issue_counts') or {}).items():
                    sections.append(f'| {cell(key)} | {count(value)} |')
                sections.append('- ' + cell(summary.get('observed_metrics_note', '')))
            coverage = summary.get('final_advice_answer_coverage')
            if coverage is not None:
                sections.extend(['', '### Final Advice 답변 생성·품질 측정 범위', '',
                                 '| 관측 지표 | 건수 / 비율 |', '|---|---:|'])
                for key, value in coverage.items():
                    sections.append(f'| {cell(key)} | {percent(value) if key.endswith(("_rate", "_coverage")) else count(value)} |')
                sections.append('- ' + cell(summary.get('observed_metrics_note', '')))
            subset=summary.get('judged_subset')
            if subset and subset.get('planned_cases'):
                sections.extend(['','### 정책 부분 검수 ID 채점','',
                                 f'- 별도 채점: {count(subset.get("graded_cases"))}/{count(subset.get("planned_cases"))}건 · 통과 {count(subset.get("passed"))}건 · 실패 {count(subset.get("failed"))}건 · 평균점수 {number(subset.get("mean_score_measured_only"),digits=1)}',
                                 '- 검수하지 않은 후보는 중립입니다. 이 점수는 전체 후보 Precision·Recall이 아니며 위 공식 평균점수에 합산하지 않습니다.'])
                values=subset.get('metrics') or {}
                if values:
                    sections.extend(['','| 부분 검수 지표 | 평균 | 측정 건수 |','|---|---:|---:|'])
                    for name,value in sorted(values.items()):
                        if isinstance(value,dict):sections.append(f'| {cell(name)} | {number(value.get("mean"),digits=4)} | {count(value.get("n"))} |')
            for key,label in (('group_scores','공식 평가 영역 점수'),('metrics','공식 KPI'),('observed_metrics','진단용 관측 KPI (초안/검수 대기 포함, 공식 점수 아님)')):
                values=summary.get(key) or {}
                if not values:continue
                sections.extend(['',f'### {label}','','| 지표 | 평균 | 측정 건수 |','|---|---:|---:|'])
                for name,value in sorted(values.items()):
                    if isinstance(value,dict):sections.append(f'| {cell(name)} | {number(value.get("mean"),digits=4)} | {count(value.get("n"))} |')
            roles=summary.get('role_observations') or {}
            if roles:
                sections.extend(['','### 역할별 호출 및 토큰 (관측값)','','| 역할/지표 | 합계 · 측정 범위 |','|---|---|'])
                for name,value in sorted(roles.items()):sections.append(f'| {cell(name)} | {usage(value,recorded)} |')
            sections.extend(['','### 확인이 필요한 사례',''])
            try:
                rows=read(report_dir/agent/'results.json')
                if not isinstance(rows,list):raise ValueError('invalid results array')
            except (OSError,ValueError,TypeError):
                sections.append('상세 결과를 읽지 못했습니다. 원본 JSON을 확인하세요.')
                continue
            attention=[]
            for row in rows:
                if not isinstance(row,dict):continue
                raw_checks=row.get('checks',[])
                if agent=='reflection_agent' and isinstance(raw_checks,dict):
                    checks=[{'name':k,'status':'pass' if v else 'fail'} for k,v in raw_checks.items()]
                else:checks=[c for c in raw_checks if isinstance(c,dict)]
                failures=[c for c in checks if c.get('status')=='fail']
                pending=[c for c in checks if c.get('status')=='review']
                if row.get('status')=='passed' and not failures and not pending:continue
                if row.get('status') not in ('failed','review_required','inconclusive','execution_error','not_run','not_supported') and not failures and not pending:continue
                # Keep every relevant case, not repeated raw question/model output.
                names=', '.join(str(c.get('name','unknown')) for c in failures)
                error=cell(row.get('error_type') or '-')
                attention.append(f'| {cell(row.get("case_id","unknown"))} | {cell(row.get("status","unknown"))} | {"예" if row.get("critical_error") else "-"} | {cell(names or "-")} | {len(pending)} | {error} |')
            if attention:
                sections.extend(['| 사례 ID | 평가 상태 | 중요 오류 | 실패 검사 | 검수 검사 수 | 실행 오류/미실행 사유 |','|---|---|---|---|---:|---|']+attention)
            else:sections.append('기록된 실패·검수·미실행 사례 없음.')
        lines += ['', '공식 점수는 승인/동결 골든셋의 기존 집계 기준을 따릅니다. 진단용 관측값은 공식 KPI가 아니며 서로 다른 에이전트의 점수를 평균하지 않습니다. 시간·토큰·호출은 측정된 범위만 표시합니다. 실패 원인은 별도로 검증해야 합니다.']+sections
        target=report_dir/'summary.md'
        tmp=target.with_name(target.name+'.'+uuid4().hex+'.tmp')
        try:
            tmp.write_text('\n'.join(lines)+'\n',encoding='utf-8')
            tmp.replace(target)
        finally:
            tmp.unlink(missing_ok=True)
    except Exception as exc:
        # Markdown is a convenience view; original scoring/JSON must survive.
        print(f'  [report warning] Markdown overview: {type(exc).__name__}', flush=True)
