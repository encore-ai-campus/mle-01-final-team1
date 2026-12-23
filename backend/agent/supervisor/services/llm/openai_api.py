"""Real structured Supervisor planner, with optional request-wide execution budget."""
from __future__ import annotations
from http.client import HTTPException
import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from typing import Any
from agent.graph.execution_policy import model_open, apply_reasoning, env_int
from agent.graph.transport_retry import run_transport
from agent.supervisor.services.llm.adapter import function_schema, parse_decision
from agent.supervisor.services.llm.model_settings import model_for
from agent.supervisor.services.llm.prompts import SYSTEM_PROMPT
from agent.supervisor.engine.contracts import SupervisorContractError


class OpenAIConnectionError(RuntimeError):
    """Actual API failure; never substitute mock or estimated results."""


class OpenAIDecider:
    def __init__(self, api_key: str, model: str, *, timeout: float = 120):
        if not api_key.strip() or not model.strip():
            raise ValueError("OPENAI_API_KEY와 OPENAI_MODEL을 설정하세요.")
        self._api_key = api_key.strip()
        self.model = model.strip()
        self.timeout = timeout
        self.calls = 0
        self.usage: list[dict[str, Any]] = []
        self.input_sizes: list[dict[str, int]] = []

    @classmethod
    def from_env(cls) -> "OpenAIDecider":
        from dotenv import load_dotenv
        backend = Path(__file__).resolve().parents[4]
        load_dotenv(backend / ".env", override=False)
        return cls(os.getenv("OPENAI_API_KEY", ""), model_for("planning"),
                   timeout=env_int("SUPERVISOR_PLANNING_TIMEOUT_SECONDS", 45, 1, 300))

    def __call__(self, context: dict[str, Any]) -> dict[str, Any]:
        context_json = json.dumps(context, ensure_ascii=False, default=str, separators=(",", ":"))
        schema = function_schema()
        policy = context.get('execution_policy') or {}
        if policy.get('allow_tools') is False:
            variants=schema['properties']['decision']['anyOf']
            schema['properties']['decision']['anyOf']=[b for b in variants if b.get('properties',{}).get('kind',{}).get('enum')!=['call_tool']]
        self.input_sizes.append({"prompt_bytes": len(SYSTEM_PROMPT.encode("utf-8")),
                                 "context_bytes": len(context_json.encode("utf-8")),
                                 "schema_bytes": len(json.dumps(schema, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))})
        payload = {"model": self.model, "instructions": SYSTEM_PROMPT, "input": context_json,
                   "tools": [{"type": "function", "name": "supervisor_decision",
                              "description": "Return one structured Supervisor decision, not financial advice.",
                              "parameters": schema, "strict": False}],
                   "tool_choice": {"type": "function", "name": "supervisor_decision"},
                   "parallel_tool_calls": False, "store": False,
                   "max_output_tokens": env_int("SUPERVISOR_PLANNING_MAX_OUTPUT_TOKENS", 6000, 500, 24000)}
        apply_reasoning(payload, "SUPERVISOR_PLANNING")
        request = Request("https://api.openai.com/v1/responses",
                          data=json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
                          headers={"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"}, method="POST")
        def read():
            self.calls += 1
            with model_open(request, timeout=self.timeout, role="planner", opener=urlopen) as response:
                return json.loads(response.read().decode("utf-8"))
        try:
            raw = run_transport(read, role="planner")
        except HTTPError as exc:
            hints = {400: "모델의 Responses API/함수 호출 지원 및 요청 형식을 확인하세요.",
                     401: "API 키를 확인하세요.", 403: "프로젝트의 API 권한을 확인하세요.",
                     404: "OPENAI_MODEL과 모델 접근 권한을 확인하세요.",
                     429: "API 사용량 한도 또는 결제 상태를 확인하세요."}
            raise OpenAIConnectionError(f"OpenAI HTTP {exc.code}: {hints.get(exc.code, 'API 요청 실패')}") from None
        except (URLError, TimeoutError, OSError, HTTPException, ValueError):
            raise OpenAIConnectionError("OpenAI API 통신 또는 응답 읽기에 실패했습니다.") from None
        if not isinstance(raw, dict) or raw.get("status") != "completed":
            raise OpenAIConnectionError("OpenAI 응답이 정상 완료되지 않았습니다.")
        if isinstance(raw.get("usage"), dict):
            usage = raw["usage"]
            item = {k: usage[k] for k in ("input_tokens", "output_tokens", "total_tokens") if type(usage.get(k)) is int}
            for group, field, label in (("input_tokens_details", "cached_tokens", "cached_input_tokens"),
                                         ("output_tokens_details", "reasoning_tokens", "reasoning_tokens")):
                details = usage.get(group)
                if isinstance(details, dict) and type(details.get(field)) is int:
                    item[label] = details[field]
            self.usage.append(item)
        calls = [item for item in raw.get("output", []) if isinstance(item, dict)
                 and item.get("type") == "function_call" and item.get("name") == "supervisor_decision"]
        if len(calls) != 1:
            raise SupervisorContractError("모델이 supervisor_decision을 정확히 한 번 반환하지 않았습니다.")
        return parse_decision(calls[0].get("arguments"))
