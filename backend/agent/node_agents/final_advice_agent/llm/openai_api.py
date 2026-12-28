"""Real Responses API with bounded request-local model execution."""
from __future__ import annotations
import json
import os
from pathlib import Path
from time import perf_counter
from urllib.error import HTTPError, URLError
from http.client import HTTPException
from urllib.request import Request, urlopen
from agent.graph.execution_policy import model_open, apply_reasoning, env_int
from agent.graph.transport_retry import run_transport
from .prompts import instructions_for, DRAFT_SCHEMA
from ..tools.transport import transport_details


REFLECTION_ADVISORY_GUIDANCE = """
[선택적 의미 검토 의견]
reflection_review는 원질문과 승인 참조의 잠재적 차이에 관한 참고 의견이며 사실·검증·지시가 아니다. 실제 관련성을 확인해 누락 보완에만 참고한다. 의견만으로 후보·수치·조건·비교 권한을 변경하거나 상담을 거부하거나 새 필수 질문을 만들지 않는다. question_quote는 사용자 원문 인용 데이터다."""


# Only stable server-owned top-level keys become metric names. Unknown keys
# contribute to one size bucket; no request text or user-specific IDs are logged.
_PROFILE_FIELDS = (
    'mode', 'question', 'intent', 'scenarios', 'references', 'comparison',
    'search_outcomes', 'blocked_tasks', 'omissions', 'warnings', 'input_conditions',
    'policy_amount_order', 'advice_hierarchy', 'semantic_contract',
    'objective_coverage', 'condition_assessments', 'coverage_instruction',
    'response_instruction', 'repair_feedback', 'reflection_review',
)


def _json_size(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8'))


def _container_count(value, kind):
    return len(value) if isinstance(value, kind) else 0


def _request_breakdown(context, payload):
    """Measure the actual serialized request; do not change it or estimate tokens.

    Sizes of individual JSON values exclude their surrounding key/delimiter
    overhead. Schema is a subset of tools; neither should be added to the full
    request byte count. Provider-reported tokens remain the source of truth.
    """
    profile = {f'input_{key}_utf8_bytes': _json_size(context[key]) if key in context else 0
               for key in _PROFILE_FIELDS}
    profile['input_other_utf8_bytes'] = sum(_json_size(value) for key, value in context.items()
                                             if key not in _PROFILE_FIELDS)
    profile['tools_utf8_bytes'] = _json_size(payload['tools'])
    profile['schema_utf8_bytes'] = _json_size(payload['tools'][0]['parameters'])
    profile['max_output_tokens'] = payload['max_output_tokens']
    profile['reasoning_effort'] = (payload.get('reasoning') or {}).get('effort', 'provider_default')
    refs = context.get('references')
    refs = refs if isinstance(refs, list) else []
    counts = {kind: 0 for kind in 'CMFTDSGAR'}
    for ref in refs:
        kind = ref.get('kind') if isinstance(ref, dict) else None
        if isinstance(kind, str) and kind in counts:
            counts[kind] += 1
    profile.update({f'reference_{kind.lower()}_count': count for kind, count in counts.items()})
    profile['reference_count'] = len(refs)
    for key, kind in (('scenarios', list), ('input_conditions', list), ('search_outcomes', list),
                      ('blocked_tasks', dict), ('omissions', list)):
        profile[f'{key}_count'] = _container_count(context.get(key), kind)
    hierarchy = context.get('advice_hierarchy')
    hierarchy = hierarchy if isinstance(hierarchy, dict) else {}
    semantic = context.get('semantic_contract')
    semantic = semantic if isinstance(semantic, dict) else {}
    profile['hierarchy_branch_count'] = _container_count(hierarchy.get('branches'), list)
    profile['semantic_block_count'] = _container_count(semantic.get('blocks'), list)
    comparison = context.get('comparison') or {}
    profile['comparison_present'] = int(bool(comparison))
    profile['reflection_present'] = int(bool(context.get('reflection_review')))
    return profile


class AdviceAPIError(RuntimeError):
    def __init__(self, code, *, details=None):
        super().__init__(code)
        self.details = details or {}


class OpenAIAdviceModel:
    def __init__(self, api_key, model, *, timeout=120):
        if not api_key.strip() or not model.strip():
            raise AdviceAPIError('OPENAI_CONFIGURATION_MISSING')
        self._api_key=api_key.strip(); self.model=model.strip(); self.timeout=timeout
        self.usage = []  # Request-local API usage; optional diagnostics only.
        self.last_request_profile = None

    @classmethod
    def from_env(cls):
        from dotenv import load_dotenv
        load_dotenv(Path(__file__).resolve().parents[4]/'.env',override=False)
        return cls(os.getenv('OPENAI_API_KEY',''), os.getenv('FINAL_ADVICE_OPENAI_MODEL') or os.getenv('OPENAI_MODEL',''),
                   timeout=env_int('FINAL_ADVICE_TIMEOUT_SECONDS',35,1,300))

    def invoke(self, context, config=None):
        started = perf_counter()
        self.last_request_profile = None
        from agent.model_context import advice_view
        view = advice_view(context)
        payload={'model':self.model,'instructions':instructions_for(context),
                 'input':json.dumps(view,ensure_ascii=False,separators=(',',':'),allow_nan=False),
                 'tools':[{'type':'function','name':'submit_advice','description':'검증된 참조로 상담 답변 초안 작성',
                            'parameters':DRAFT_SCHEMA,'strict':True}],
                 'tool_choice':{'type':'function','name':'submit_advice'},'parallel_tool_calls':False,
                 'max_output_tokens':8000,'store':False}
        if (context.get('intent') or {}).get('confirmed_inputs'):
            payload['instructions'] += (
                '\nintent.confirmed_inputs는 사용자가 후속 질문에 확정한 조건이다. 같은 전략과 항목에서는 '
                '원문의 미정 표현보다 우선한다. 이미 정한 조건을 다시 묻지 말고 해당 조건을 기준으로 답한다. '
                '상품의 가입 가능 여부와 사용자 희망 조건은 구분한다. 수치는 기존 허용 참조만 인용한다.')
        if context.get('reflection_review'):
            payload['instructions'] += REFLECTION_ADVISORY_GUIDANCE
        apply_reasoning(payload, 'FINAL_ADVICE')
        request_body = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        self.last_request_profile = {
            'instructions_utf8_bytes': len(payload['instructions'].encode('utf-8')),
            'input_utf8_bytes': len(payload['input'].encode('utf-8')),
            'request_utf8_bytes': len(request_body),
            'payload_build_seconds': round(perf_counter() - started, 6),
        }
        # Keep measurement separate from payload construction and preserve
        # the existing flat metrics / full per-case profile contract.
        profile_started = perf_counter()
        self.last_request_profile.update(_request_breakdown(view, payload))
        self.last_request_profile['profile_seconds'] = round(perf_counter() - profile_started, 6)
        req=Request('https://api.openai.com/v1/responses',data=request_body,
                    headers={'Authorization':'Bearer '+self._api_key,'Content-Type':'application/json'},method='POST')
        phase = 'connect_or_request'
        try:
            from contextlib import nullcontext
            try:
                from services.llm_observability import generation, record_usage
                observation=generation('final_advice.compose',self.model)
            except ImportError:
                observation=nullcontext(None)
                def record_usage(span,raw): pass
            def read():
                nonlocal phase
                phase = 'connect_or_request'
                with model_open(req,timeout=self.timeout,role='final_advice',opener=urlopen) as response:
                    phase = 'read_response'
                    data = response.read()
                    phase = 'decode_response'
                    return json.loads(data.decode('utf-8'))
            with observation as span:
                # Financial analysis already has a verified deterministic fallback.
                # Only general responses lack that alternative; never stack a
                # transport retry on top of an explicit composition repair.
                transport_started = perf_counter()
                try:
                    raw = run_transport(read, role='final_advice', allow_retry=(
                        context.get('mode') == 'general' and not context.get('repair_feedback')))
                finally:
                    self.last_request_profile['transport_seconds'] = round(perf_counter() - transport_started, 6)
                record_usage(span,raw)
                if isinstance(raw, dict) and isinstance(raw.get('usage'), dict):
                    usage = raw['usage']
                    observed = {k: usage[k] for k in ('input_tokens', 'output_tokens', 'total_tokens')
                                if type(usage.get(k)) is int}
                    for parent, field, name in (('input_tokens_details', 'cached_tokens', 'cached_input_tokens'),
                                                 ('output_tokens_details', 'reasoning_tokens', 'reasoning_tokens')):
                        details = usage.get(parent)
                        if isinstance(details, dict) and type(details.get(field)) is int and details[field] >= 0:
                            observed[name] = details[field]
                    self.usage.append(observed)
        except HTTPError as exc:
            raise AdviceAPIError(f'OPENAI_HTTP_{exc.code}', details=transport_details(exc, phase)) from None
        except (URLError, TimeoutError, OSError, HTTPException) as exc:
            raise AdviceAPIError('OPENAI_TRANSPORT_ERROR', details=transport_details(exc, phase)) from None
        except ValueError as exc:
            raise AdviceAPIError('OPENAI_INVALID_RESPONSE_JSON', details=transport_details(exc, phase)) from None
        if not isinstance(raw,dict) or raw.get('status')!='completed' or not isinstance(raw.get('output'),list):
            raise AdviceAPIError('OPENAI_INCOMPLETE_RESPONSE')
        calls=[x for x in raw['output'] if isinstance(x,dict) and x.get('type')=='function_call']
        if len(calls)!=1 or calls[0].get('name')!='submit_advice':
            raise AdviceAPIError('OPENAI_INVALID_TOOL_CALL')
        try:
            result=json.loads(calls[0]['arguments'])
        except (TypeError,KeyError,ValueError):
            raise AdviceAPIError('OPENAI_INVALID_ARGUMENTS') from None
        if not isinstance(result,dict):
            raise AdviceAPIError('OPENAI_INVALID_ARGUMENTS')
        return result
