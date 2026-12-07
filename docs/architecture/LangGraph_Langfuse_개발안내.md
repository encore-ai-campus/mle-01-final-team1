# LangGraph · Langfuse 개발 안내

> 기준: 2026-11-30 `main` (`03f7dd302bad209c4c4c8b1680495f37ea3f6c12`) + Final Advice 안정화 v2 (통합 v1에 덮어쓰기). 이 문서는 적용 후 구조를 설명한다. 노드별 세부 책임은 [LangGraph_노드_개발안내.md](LangGraph_노드_개발안내.md), 기존 공용 계약은 [State_설계안.md](State_설계안.md), [State_설계안_v4.1.md](State_설계안_v4.1.md)를 따른다. 기존 멀티에이전트 설계의 독립 Comparison 노드는 이 통합판에서 Final Advice 내부 도구로 대체한다.

## 1. 개발 범위

`backend/agent/runtime.py:get_workflow()`는 실제 Supervisor, Product/Policy/Fund와 Evidence/Reflection, Final Advice, Output Guard, Renderer를 연결하고 한 번 컴파일한다. 입력 질문으로부터 최종 상담 답변과 MainState를 출력하는 **로컬 개발 실행 경로**다. 운영 HTTP API, 로그인 사용자 DB 연결, 프론트 화면 연결은 별도 서비스 통합 범위다. 기존 공용 State 및 전문 Agent Envelope, 의존성 선언·잠금 파일, Langfuse 개인정보 마스킹은 변경하지 않는다.

| 파일 | 기능 |
|---|---|
| `agent/workflow_input.py` | 사용자 질문 직접 입력, 노드 실행 진행, 최종 답변과 State JSON 출력 |
| `agent/runtime.py` | 실제 Agent Registry, 컴파일/캐싱, Langfuse 콜백 |
| `agent/workflow.py` | 전체 그래프, 동적 병렬 Send, 검수/재계획/출력 분기 |
| `agent/workflow_control.py` | 기존 계획·의존성·최신 결과 검증 및 Collector(유지) |
| `agent/nodes/`, `agent/guardrails/` | 새 일반 노드, 검증 도구, 화면 데이터 변환 |
| `agent/node_agents/reflection_agent/` | 계산 재현 및 조건부 의미 검수 |
| `agent/node_agents/final_advice_agent/` | 최종 답변 작성·내부 Comparison |
| `services/observability.py` | 기존 Langfuse 클라이언트 및 안전한 속성 마스킹(유지) |
| `services/llm_observability.py` | 신규 Reflection/Final Advice 직접 API 호출의 generation/사용량 보조 추적 |

## 2. 실제 실행 흐름

```mermaid
flowchart TD
    CLI[터미널 Entry Router] --> ENTRY[Entry / Input Guard]
    ENTRY --> CTX[Context Loader]
    CTX --> SUP[Supervisor]
    SUP -. 조회/준비 .-> PM[Profile / Memory ports]
    PM -. 결과 .-> SUP
    SUP -->|추가 질문| ASK[Ask User] --> END_NODE[END]
    SUP -->|일반 설명 또는 검증된 결과 설명| FINAL[Final Advice: 조건부 내부 Comparison]
    SUP -->|계획| VAL[Plan Validator]
    VAL --> DISP[Dispatcher]
    DISP -->|실행 가능 작업: Send| TASK[Task Runner: Product / Policy / Fund]
    DISP -->|실행 불가 작업| SKIP[Skip unavailable]
    TASK --> COL[Collector]
    SKIP --> COL
    COL -->|다음 실행 파동| DISP
    COL -->|실패/필수 정보 누락: 최대 1회| RE[Replan execution] --> SUP
    COL -->|작업 종료| EV[Evidence]
    DISP -->|실행 종료| EV
    DISP -->|실행 차단| RE
    EV --> REF[Reflection]
    REF -->|현재 run 반려: 최대 1회| RR[Replan review] --> SUP
    REF --> FINAL
    FINAL --> GUARD[Output Guard]
    GUARD -->|구조화 출력 오류: 최대 1회| FINAL
    GUARD -->|작성 실패 및 현재 원본 있음: 최대 1회| FB[Safe fallback - Python]
    FB --> GUARD
    GUARD -->|통과 또는 실패 확정| RENDER[Renderer / Dashboard Builder]
    RENDER --> END_NODE
    END_NODE -. 실제 전달 확인 이후 .-> POST[Snapshot / Memory Writer 서비스 경계]
```

- `build_workflow(..., complete=True)`는 실제 상담 그래프다. `get_workflow()`는 항상 이 모드를 사용한다. `complete=False` 기본값은 기존 연결 확인용 테스트 호환성을 위해 남겨두었다. 해당 경로의 `connection_check_completed`/`phase=failed`는 금융 상담 완료가 아니다. 실제 상담 모드에는 독립 Comparison 노드가 없다.
- `execution_plan.tasks[].depends_on`에 따라 독립 작업을 병렬 실행하고, 필요한 선행 결과만 다음 작업으로 전달한다. Agent의 실행 순서를 하드코딩하지 않는다.
- Plan Validator/Dispatcher/Collector의 후보 상한, 검색 모드, task/run/revision/scenario, 공통 facts, 병렬 outbox 규칙은 기존 구현을 재사용한다. 미등록/선행 불가 작업은 skipped, 실제 실행 실패/needs_input은 최대 한 번의 Supervisor 재계획 대상이다.
- Evidence는 원본 참조 정합성, Reflection은 같은 Fund 순수 연산 재현 및 Fund 작업만 대상으로 하는 일괄 의미 검수를 맡는다(작업별 격리, 실패 시 해당 Fund 작업만 `needs_check`). `needs_check` 검수는 통과로 처리하지 않는다. 가입 자격의 `needs_check`는 조건부 후보 표현으로 구분한다.
- 반려된 현재 run과 영향을 받는 후속 작업을 기존 Supervisor의 재계획 규칙으로 다시 실행한다. 이미 통과한 동일 run의 검수는 재사용한다. 변경된 run/revision의 검수는 폐기한다.
- Final Advice는 검수된 결과만 선별한다. 후보/전략 비교는 내부 Python Tool, 답변 작성은 실제 OpenAI API 한 번이다. 형식 오류/출력 불일치에 한해 최대 한 번의 수정 시도가 있다. v2에서는 T 참조로 근거 있는 정책/상품 원문 수치·기간·조건을 사용하며, 실패 필드·원인·허용 참조만 재작성에 전달한다. 작성 실패가 남으면 검수 원본이 있는 분석 경로에 한해 `safe_fallback`을 한 번 호출하고 동일 Output Guard로 재검증한다. 검색/금융계산을 추가 수행하지 않는다. 네트워크/API 오류에는 LLM을 반복 호출하지 않는다.
- Output Guard가 `validation=passed`를 확정하기 전에는 Renderer가 답변을 배포하지 않는다. 구조·원본 참조의 무결성 검증이며 자연어 모든 주장의 정확성 또는 원본 데이터의 최신성을 보장하지 않는다.

## 3. 설치 및 실행

기존 통합 v1이 적용된 프로젝트 최상위 폴더에 v2 변경분 ZIP을 압축 해제해 기존 상대 경로로 덮어쓴다. 로컬 수정이 있으면 먼저 `git status`와 `git diff`로 확인한다. GitHub 브랜치/PR은 생성하지 않았다. `.env`, `pyproject.toml`, `uv.lock`은 기존 것을 유지한다.

```powershell
# 저장소 루트 (Windows PowerShell)
cd backend
uv sync --locked
uv run --locked python -m agent.workflow_input
```

또는 저장소 루트에서 다음과 같이 기존 인터프리터로 직접 실행한다.

```powershell
& .\backend\.venv\Scripts\python.exe .\backend\agent\workflow_input.py
```

VSCode에서 `backend/.venv`를 선택하고 `backend/agent/workflow_input.py`를 직접 실행해도 된다. 터미널 질문 한 건당 실제 API 요청이 발생하며 별도 `invoke` 반복은 하지 않는다.

| 옵션 | 기능 |
|---|---|
| `--question "질문"` | 질문 명시 (없으면 직접 입력) |
| `--check-env` | 패키지 버전·모듈 import·환경변수 존재만 점검, API 미호출 |
| `--state-file 경로` | 신뢰된 로컬 MainState 입력, 질문을 함께 주면 새 turn |
| `--state-output 경로` | 최종 MainState JSON 저장 (민감정보 포함 가능) |
| `--summary-only` | 전체 State 출력 제외, 실행 요약 및 응답만 출력 |
| `--quiet` | stdout에 최종 JSON만 출력 (진행 로그·별도 답변 표시 생략) |
| `--no-langfuse` | 이번 프로세스 추적 끄기 |

```powershell
uv run --locked python -m agent.workflow_input --check-env
uv run --locked python -m agent.workflow_input --question "예금과 적금의 차이를 설명해줘."
uv run --locked python -m agent.workflow_input --question "매월 50만원을 12개월 모으면 원금이 얼마야?" --state-output .\local_state.json
uv run --locked python -m agent.workflow_input --question "12개월 적금 중 기본금리가 높은 상품을 찾아 비교해줘." --summary-only
```

`--state-file`의 JSON은 로컬 개발자가 신뢰하는 서버 형식만 사용한다. 인증된 사용자와 권한은 Runtime Context/서비스 계층의 책임이다. `--state-file`만 전달하면 해당 State의 질문·turn을 재실행한다. 실제 서비스의 추가 질문 답변 매핑/승인·재개는 별도 검증 서비스에서 `pending_input`을 갱신해야 한다. 이 CLI는 대화형 무한 루프가 아니라 질문 한 건 실행 및 반환 검증용이다.

## 4. 출력 계약

노드 진행은 stderr, 최종 JSON은 stdout으로 출력한다. 답변을 먼저 읽을 수 있도록 별도 텍스트 구역 및 시나리오 수치 비교를 stderr에 표시한다. 실제 실행 출력에는 다음 필드가 포함된다.

| 필드 | 내용 |
|---|---|
| `status` | `completed` / `partial` / `waiting_for_user` / `failed` |
| `phase` | 기존 MainState 단계 (`completed` / `waiting_for_user` / `failed` 등) |
| `answer` | Renderer의 검증된 상담 텍스트 또는 추가 질문 |
| `response` | `consultation.v1`: 섹션, 후보 카드, 비교, 대시보드 데이터 |
| `final_advice` | Output Guard를 통과한 상담 결과 (`validation: passed`) 또는 null |
| `state` | 원본 MainState 전체. `--summary-only`에서는 제외 |
| `review_results` | task별 최신 run의 Evidence·Reflection 판정 |
| `workflow_report` | 실제 경로, waves, 작업 상태, 재계획, 검수/작성 횟수, 오류 코드 |

`partial`은 일부 실패/검수 제외 또는 비교 불가를 알리는 답변이며 완료된 전체 금융 분석과 구분한다. `waiting_for_user`는 pending 질문 또는 확인 대기이며 최종 조언이 아니다. `failed`는 가짜 상담 텍스트를 출력하지 않는다. `state`에는 `workflow_report`와 휘발성 `advice_draft`를 저장하지 않는다. `response`는 외부 서비스에서 사용할 후보이며 아직 프론트 타입/HTTP 연동은 아니다.

실행은 기존 v2 스트림 `stream_mode=["updates", "values"]`, `subgraphs=True`, `version="v2"`를 한 번 순회한다. Supervisor 내부 이벤트는 하위 그래프 컨텍스트 전파 시 표시한다. State 저장에는 금융정보가 포함될 수 있다. `.env`, 로컬 State 및 결과를 커밋하지 않는다.

## 5. Langfuse 연결

`workflow_input` → `runtime.get_workflow()` → 기존 `services/observability.py:get_langfuse_handler()` → 컴파일 그래프 callback. 직접 Responses API를 사용하는 신규 Reflection·Final Advice는 `services/llm_observability.py`에서 마스킹된 Langfuse generation과 실제 응답 사용량을 기록하도록 연결한다. 계측 실패는 금융 결과를 대체하지 않는다.

`backend/.env` (기존 US 환경 예시):

```dotenv
OPENAI_API_KEY=...
OPENAI_MODEL=...
# 선택: 없으면 OPENAI_MODEL 재사용
# REFLECTION_OPENAI_MODEL=...
# FINAL_ADVICE_OPENAI_MODEL=...
LANGFUSE_ENABLED=true
LANGFUSE_PUBLIC_KEY=...
LANGFUSE_SECRET_KEY=...
LANGFUSE_BASE_URL=https://us.cloud.langfuse.com
LANGFUSE_TRACING_ENVIRONMENT=development
```

Neo4j 조회는 기존 Search Agent의 환경 설정을 유지한다. 일반 설명/Fund 단독 질문에 필요하지 않은 Neo4j 연결을 CLI에서 미리 강제하지 않는다.

| 추적 | 범위 |
|---|---|
| 최상위 LangGraph 및 하위 실행 | 기존 LangChain CallbackHandler, 노드 이름/시간/오류 |
| 신규 Reflection/Final Advice | 직접 API generation 및 응답 usage (지원되는 SDK에서) |
| 기존 Supervisor/Product/Policy/Fund 직접 API | 노드 추적은 유지, 개별 호출 token/cost 전량 자동 수집은 아님 |
| 개인정보 | 기존 허용 목록·마스킹 유지. generation에 질문·프로필·원문 응답을 직접 기록하지 않음 |
| 전송 | 종료 시 `get_client().flush()` 요청, 실제 Cloud 수신은 Langfuse 프로젝트에서 확인 |

Langfuse가 꺼져도 상담 그래프는 실행된다. `--no-langfuse`로 연결 문제를 구분한다. 콜백이 있다고 실제 외부 Cloud 수신/사용량 정확성을 보장하지 않으므로 팀 환경에서 확인한다.

## 6. v2 실행 진단과 회귀 테스트

- `composition.error_details`: 실패 위치/종류 및 허용 텍스트 참조 키. 원시 모델 응답은 포함하지 않는다.
- `composition_history`: 최초 작성·최대 한 번 재작성의 진단을 보존한다.
- `fallback_attempted`/`fallback`: 안전한 대체 작성의 실행 여부 및 결과. `fallback.model_calls=0`이다.
- 대체 답변이 Output Guard를 통과하면 `status=partial`, `phase=completed`, `final_advice.validation=passed`로 전달한다. 검수 결과가 없거나 추가 입력/승인이 필요하면 실패 또는 대기 상태를 유지한다. 단순 일반 설명에는 대체 원본을 만들지 않는다.
- 터미널에서 `reference_error`로 실패 위치/원인, `safe_fallback`으로 대체 여부를 확인한다. 기존 Langfuse 콜백과 신규 LLM generation 계측은 유지된다. 대체 작성에는 새로운 generation이 없다.

```powershell
cd backend
uv run --locked python -m unittest discover -s tests -p "test_advice_policy_text.py" -v
uv run --locked python -m pytest tests/test_consultation_workflow.py -v
```

## 7. 테스트와 미완료 범위

```powershell
# backend 폴더에서 실행
uv run --locked python -m unittest discover -s tests -p "test_consultation_nodes.py" -v
uv run --locked python -m unittest discover -s tests -p "test_final_advice_agent.py" -v
uv run --locked python -m unittest discover -s tests -p "test_consultation_workflow.py" -v
uv run --locked python -m unittest discover -s tests -p "test_workflow_*.py" -v
```

제작 환경에서 Final Advice 42개 + 기존 노드 33개 + 신규 정책 원문 참조/안전 대체 답변 19개, 총 94개 오프라인 단위/계약 검사를 통과했다. 실제 로그에서 반환된 State로 원본 참조 12개(C 3/T 9), Output Guard 통과 및 후보 3개 렌더링을 별도 재현했다. 실제 LangGraph 통합 테스트 9개(대체 경로 1개 추가)는 팀 저장소와 잠금 의존성이 있는 환경에서 실행해야 한다. 제작 환경에는 원본 전체 저장소와 LangGraph/Neo4j/Langfuse 실행 패키지 및 실제 API 키가 없어 외부 연결·실제 Fund 재현·실제 LLM 품질은 검증하지 못했다. 테스트의 가상 모델/계산 재현 포트는 개발 검사에서만 사용한다.

인증 기반 Profile/Memory DB, HTTP/SSE, 이전 상담 스냅샷 영속화, 사용자 실제 대시보드 저장은 미연결 범위다. `nodes/post_delivery.py`에 전달 성공 이후 명시적 저장 포트를 마련했으며, 로컬 CLI는 DB에 쓰지 않는다. 운영 서비스는 인증·승인·멱등성 검증 후 주입해야 한다.

참고: [LangGraph Streaming](https://docs.langchain.com/oss/python/langgraph/streaming), [Langfuse Python SDK](https://langfuse.com/docs/observability/sdk/upgrade-path/python-v4-to-v5).
