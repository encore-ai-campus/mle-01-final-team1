"""Supervisor와 동일한 환경변수 및 Responses API 기반 Tool Calling 어댑터."""
from __future__ import annotations
from http.client import HTTPException
import json
import os
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from agent.graph.execution_policy import model_open, apply_reasoning, env_int
from agent.graph.transport_retry import run_transport


class FundAPIError(RuntimeError):
    """민감한 요청/응답 원문을 포함하지 않는 API 오류."""


class OpenAIFundModel:
    def __init__(self, api_key: str, model: str, *, timeout: float = 120):
        if not api_key.strip() or not model.strip():
            raise ValueError('OPENAI_API_KEY와 OPENAI_MODEL을 설정하세요.')
        self._key=api_key.strip(); self.model=model.strip(); self.timeout=timeout
        self.calls=0; self.usage=[]; self.input_sizes=[]; self.last_error=None; self.last_calls=[]

    @classmethod
    def from_env(cls):
        from dotenv import load_dotenv
        load_dotenv(Path(__file__).resolve().parents[4]/'.env',override=False)
        return cls(os.getenv('OPENAI_API_KEY',''),os.getenv('FUND_AGENT_MODEL') or os.getenv('OPENAI_MODEL',''),
                   timeout=env_int('FUND_AGENT_TIMEOUT_SECONDS',30,1,300))

    def bind_tools(self,tools,tool_choice='required'):
        return _BoundModel(self,tools,tool_choice)


class _BoundModel:
    def __init__(self,parent,tools,choice):
        self.parent=parent
        self.tools=[{'type':'function',**tool['function'],'strict':False} for tool in tools]
        self.choice=choice

    def invoke(self,messages,config=None):
        p=self.parent; p.last_error=None; p.last_calls=[]
        instruction=next(content for role,content in messages if role=='system')
        context=next(content for role,content in messages if role=='human')
        p.input_sizes.append({'prompt_bytes':len(instruction.encode()),'context_bytes':len(context.encode()),
                              'schema_bytes':len(json.dumps(self.tools,ensure_ascii=False,separators=(',',':')).encode())})
        payload={'model':p.model,'instructions':instruction,'input':context,
                 'tools':self.tools,'tool_choice':self.choice,'parallel_tool_calls':True,'store':False}
        apply_reasoning(payload, 'FUND_AGENT')
        req=Request('https://api.openai.com/v1/responses',
                    data=json.dumps(payload,ensure_ascii=False,separators=(',',':')).encode(),
                    headers={'Authorization':f'Bearer {p._key}','Content-Type':'application/json'},method='POST')
        def read():
            p.calls+=1
            with model_open(req,timeout=p.timeout,role='fund',opener=urlopen) as response:
                return json.loads(response.read().decode('utf-8'))
        try:
            raw=run_transport(read,role='fund')
        except HTTPError as exc:
            p.last_error=f'OpenAI HTTP {exc.code}: API 요청 실패';raise FundAPIError(p.last_error) from None
        except (URLError,TimeoutError,OSError,HTTPException,ValueError):
            p.last_error='OpenAI API 통신/응답 오류';raise FundAPIError(p.last_error) from None
        if not isinstance(raw,dict):
            p.last_error='OpenAI 응답 형식 오류';raise FundAPIError(p.last_error)
        usage=raw.get('usage') or {}
        if isinstance(usage,dict):
            item={k:usage[k] for k in ('input_tokens','output_tokens','total_tokens') if type(usage.get(k)) is int}
            for group,key,label in [('input_tokens_details','cached_tokens','cached_input_tokens'),('output_tokens_details','reasoning_tokens','reasoning_tokens')]:
                detail=usage.get(group)
                if isinstance(detail,dict) and type(detail.get(key)) is int:item[label]=detail[key]
            p.usage.append(item)
        if raw.get('status')!='completed' or not isinstance(raw.get('output'),list):
            p.last_error='OpenAI 응답 미완료';raise FundAPIError(p.last_error)
        calls=[];invalid=[];allowed={t['name'] for t in self.tools}
        for item in raw['output']:
            if not isinstance(item,dict) or item.get('type')!='function_call':continue
            try:
                args=json.loads(item['arguments'])
                if item.get('name') not in allowed or not isinstance(args,dict):raise ValueError
                calls.append({'name':item['name'],'args':args,'id':item.get('call_id')})
            except (ValueError,TypeError,KeyError):invalid.append({'name':str(item.get('name','invalid'))[:80]})
        p.last_calls=calls
        if invalid or not calls:p.last_error='OpenAI 함수 호출 응답 오류'
        return SimpleNamespace(tool_calls=calls,invalid_tool_calls=invalid)
