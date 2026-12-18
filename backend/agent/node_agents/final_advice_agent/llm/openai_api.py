"""Real Responses API with bounded request-local model execution."""
from __future__ import annotations
import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from http.client import HTTPException
from urllib.request import Request, urlopen
from agent.graph.execution_policy import model_open, apply_reasoning, env_int
from .prompts import SYSTEM_PROMPT, DRAFT_SCHEMA
from ..tools.transport import transport_details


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

    @classmethod
    def from_env(cls):
        from dotenv import load_dotenv
        load_dotenv(Path(__file__).resolve().parents[4]/'.env',override=False)
        return cls(os.getenv('OPENAI_API_KEY',''), os.getenv('FINAL_ADVICE_OPENAI_MODEL') or os.getenv('OPENAI_MODEL',''),
                   timeout=env_int('FINAL_ADVICE_TIMEOUT_SECONDS',35,1,300))

    def invoke(self, context, config=None):
        payload={'model':self.model,'instructions':SYSTEM_PROMPT,
                 'input':json.dumps(context,ensure_ascii=False,separators=(',',':'),allow_nan=False),
                 'tools':[{'type':'function','name':'submit_advice','description':'검증된 참조로 상담 답변 초안 작성',
                            'parameters':DRAFT_SCHEMA,'strict':True}],
                 'tool_choice':{'type':'function','name':'submit_advice'},'parallel_tool_calls':False,
                 'max_output_tokens':8000,'store':False}
        apply_reasoning(payload, 'FINAL_ADVICE')
        req=Request('https://api.openai.com/v1/responses',data=json.dumps(payload,ensure_ascii=False,separators=(',',':')).encode(),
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
            with observation as span:
                with model_open(req,timeout=self.timeout,role='final_advice',opener=urlopen) as response:
                    phase = 'read_response'
                    data = response.read()
                    phase = 'decode_response'
                    raw=json.loads(data.decode('utf-8'))
                record_usage(span,raw)
                if isinstance(raw, dict) and isinstance(raw.get('usage'), dict):
                    self.usage.append({k: raw['usage'][k] for k in ('input_tokens', 'output_tokens', 'total_tokens') if type(raw['usage'].get(k)) is int})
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
